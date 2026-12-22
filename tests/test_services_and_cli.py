"""Tests for LocalCache, AvaService, DownloadService, ObsidianExporter, and Typer CLI commands."""

from __future__ import annotations

import json
import time
from pathlib import Path

import httpx
import pytest
from tests.conftest import (
    SAMPLE_CERT_HTML,
    SAMPLE_COURSE_STATE_JSON,
    SAMPLE_COURSES_JSON,
    SAMPLE_FORUM_HTML,
    SAMPLE_GRADES_OVERVIEW_HTML,
    SAMPLE_PAGE_HTML,
    SAMPLE_QUIZ_HTML,
    SAMPLE_THREAD_HTML,
    SAMPLE_WEIGHTED_GRADES_HTML,
)
from typer.testing import CliRunner

from univesp_cli.cli.app import app
from univesp_cli.config import Settings
from univesp_cli.exceptions import AmbiguousMatchError, NotFoundError, SecurityError, UnivespError
from univesp_cli.models import CertificateInfo
from univesp_cli.security.session_store import CachedSession, EncryptedSessionStore
from univesp_cli.services.ava import AvaService
from univesp_cli.services.cache import LocalCache
from univesp_cli.services.downloader import DownloadService
from univesp_cli.services.exporter import render_course_obsidian_markdown
from univesp_cli.transport.auth import AvaTransport
from univesp_cli.transport.http import SafeHttpClient


def _build_mock_ava_handler() -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "/lib/ajax/service.php" in url:
            body = json.loads(request.content.decode("utf-8"))
            method = body[0]["methodname"]
            if method == "core_user_get_users_by_field":
                return httpx.Response(
                    200,
                    json=[
                        {
                            "error": False,
                            "data": [
                                {
                                    "id": 10001,
                                    "username": "20000001@aluno.univesp.br",
                                    "fullname": "ESTUDANTE EXEMPLO",
                                    "email": "20000001@aluno.univesp.br",
                                }
                            ],
                        }
                    ],
                )
            if method == "core_course_get_enrolled_courses_by_timeline_classification":
                return httpx.Response(200, json=[{"error": False, "data": SAMPLE_COURSES_JSON}])
            if method == "core_courseformat_get_state":
                return httpx.Response(
                    200, json=[{"error": False, "data": SAMPLE_COURSE_STATE_JSON}]
                )
            if method == "core_calendar_get_action_events_by_timesort":
                return httpx.Response(200, json=[{"error": False, "data": {"events": []}}])
            if method == "core_calendar_get_calendar_upcoming_view":
                return httpx.Response(
                    200,
                    json=[
                        {
                            "error": False,
                            "data": {
                                "events": [
                                    {
                                        "id": 99,
                                        "name": "Live com facilitadores",
                                        "timestart": 1798754400,
                                        "course": {"id": 19105, "shortname": "COM170"},
                                    }
                                ]
                            },
                        }
                    ],
                )
            if method == "message_popup_get_popup_notifications":
                return httpx.Response(
                    200,
                    json=[
                        {
                            "error": False,
                            "data": {
                                "unreadcount": 1,
                                "notifications": [
                                    {
                                        "id": 7,
                                        "subject": "Seu certificado está disponível!",
                                        "read": False,
                                        "timecreated": 1796668140,
                                    }
                                ],
                            },
                        }
                    ],
                )
            if method == "core_message_get_conversations":
                return httpx.Response(200, json=[{"error": False, "data": {"conversations": []}}])
            return httpx.Response(200, json=[{"error": False, "data": {}}])

        if "/grade/report/overview/index.php" in url:
            return httpx.Response(200, text=SAMPLE_GRADES_OVERVIEW_HTML)
        if "/grade/report/user/index.php" in url:
            return httpx.Response(200, text=SAMPLE_WEIGHTED_GRADES_HTML)
        if "/mod/page/view.php" in url:
            return httpx.Response(200, text=SAMPLE_PAGE_HTML)
        if "/mod/forum/view.php" in url:
            return httpx.Response(200, text=SAMPLE_FORUM_HTML)
        if "/mod/forum/discuss.php" in url:
            return httpx.Response(200, text=SAMPLE_THREAD_HTML)
        if "/mod/quiz/view.php" in url:
            return httpx.Response(200, text=SAMPLE_QUIZ_HTML)
        if "/mod/coursecertificate/view.php" in url:
            return httpx.Response(200, text=SAMPLE_CERT_HTML)
        if "/admin/tool/certificate/view.php" in url:
            return httpx.Response(
                200,
                content=b"%PDF-1.7\n%mock-certificate-pdf",
                headers={"Content-Type": "application/pdf"},
            )
        return httpx.Response(404)

    return httpx.MockTransport(handler)


def _seed_service(tmp_settings: Settings) -> AvaService:
    store = EncryptedSessionStore(tmp_settings, use_keyring_for_key=False)
    store.save(
        CachedSession(
            userid=10001,
            username="20000001@aluno.univesp.br",
            sesskey="MOCK_SESSKEY",
            expires_at=time.time() + 3600,
        )
    )
    http = SafeHttpClient(tmp_settings, transport=_build_mock_ava_handler())
    transport = AvaTransport(tmp_settings, http_client=http, session_store=store)
    cache = LocalCache(tmp_settings.cache_db_file, enabled=True)
    return AvaService(transport, cache=cache)


class TestCacheAndServices:
    def test_sqlite_cache_ttl_and_clear(self, tmp_settings: Settings) -> None:
        cache = LocalCache(tmp_settings.cache_db_file, enabled=True)
        cache.set("k1", "courses", '{"a":1}', ttl_seconds=60)
        cache.set("k2", "grades", '{"b":2}', ttl_seconds=60)
        assert cache.get("k1") == '{"a":1}'
        st = cache.stats()
        assert st.active_entries == 2
        assert st.by_namespace == {"courses": 1, "grades": 1}

        assert cache.clear(namespace="courses") == 1
        assert cache.get("k1") is None
        assert cache.get("k2") == '{"b":2}'
        assert cache.clear() == 1

    def test_smart_course_resolver_and_vault_diff(
        self, tmp_settings: Settings, tmp_path: Path
    ) -> None:
        ava = _seed_service(tmp_settings)
        assert ava.resolve_course("20129").code == "DPA005"
        assert ava.resolve_course("dpa005").id == 20129
        assert ava.resolve_course("matematica").code == "MMB002"

        with pytest.raises(AmbiguousMatchError):
            ava.resolve_course("Turma")

        with pytest.raises(NotFoundError):
            ava.resolve_course("NONEXISTENT999")

        # Create a fake local Obsidian folder containing the video ID but NOT the PDF
        vault_dir = tmp_path / "dpa_vault"
        vault_dir.mkdir()
        (vault_dir / "Video10.md").write_text(
            "source: https://www.youtube.com/watch?v=Hq4e6t6fhHw\n",
            encoding="utf-8",
        )
        diff = ava.diff_vault("DPA005", vault_dir)
        by_id = {i.identifier: i.present_locally for i in diff.items}
        assert by_id["Hq4e6t6fhHw"] is True
        assert by_id["s7-cartilha-de-boas-praticas-para-inclusao-das-pessoas-com.pdf"] is False

    def test_obsidian_exporter_respects_vault_rules(self, tmp_settings: Settings) -> None:
        ava = _seed_service(tmp_settings)
        structure = ava.get_course_structure("DPA005")
        materials = ava.get_course_materials("DPA005")
        grades = ava.get_course_grades("DPA005")
        md = render_course_obsidian_markdown(structure, materials=materials, grades=grades)
        assert "unread: true" in md
        assert not any(line.startswith("# ") for line in md.splitlines())
        assert "Hq4e6t6fhHw" in md
        assert "0000000000XX" in md

    def test_downloader_verifies_pdf_magic_and_enforces_size_limit(
        self, tmp_settings: Settings, tmp_path: Path
    ) -> None:
        ava = _seed_service(tmp_settings)
        dl = DownloadService(ava.transport.http)
        cert = CertificateInfo(
            course_id=20129,
            course_name="DPA005",
            cmid=292655,
            code="0000000000XX",
            download_url="https://ava.univesp.br/admin/tool/certificate/view.php?code=0000000000XX",
            view_url="https://ava.univesp.br/mod/coursecertificate/view.php?id=292655",
        )
        res = dl.download_certificate(cert, tmp_path / "certs")
        assert res.status == "downloaded"
        assert res.destination.read_bytes().startswith(b"%PDF-1.7")

        # Second call skips existing
        res2 = dl.download_certificate(cert, tmp_path / "certs")
        assert res2.status == "skipped"

        # Invalid non-PDF response rejected
        bad_http = SafeHttpClient(
            tmp_settings,
            transport=httpx.MockTransport(
                lambda _r: httpx.Response(200, text="<html>Not PDF</html>")
            ),
        )
        with pytest.raises(UnivespError, match="not a valid PDF"):
            DownloadService(bad_http).download_certificate(cert, tmp_path / "bad_certs")

        # Oversized file blocked by SecurityError
        tiny_settings = Settings(
            state_dir=tmp_settings.state_dir,
            cache_dir=tmp_settings.cache_dir,
            config_dir=tmp_settings.config_dir,
            max_download_bytes=10,
        )
        big_http = SafeHttpClient(
            tiny_settings,
            transport=httpx.MockTransport(lambda _r: httpx.Response(200, content=b"X" * 100)),
        )
        with pytest.raises(SecurityError, match="exceeds max"):
            big_http.download_to_file(
                "https://assets.univesp.br/big.pdf",
                tmp_path / "big.pdf",
            )


class TestCliCommands:
    def test_cli_end_to_end_json_and_markdown(
        self,
        tmp_settings: Settings,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        monkeypatch.setenv("UNIVESP_STATE_DIR", str(tmp_settings.state_dir))
        monkeypatch.setenv("UNIVESP_CACHE_DIR", str(tmp_settings.cache_dir))
        monkeypatch.setenv("UNIVESP_CONFIG_DIR", str(tmp_settings.config_dir))

        store = EncryptedSessionStore(tmp_settings, use_keyring_for_key=False)
        store.save(
            CachedSession(
                userid=10001,
                username="20000001@aluno.univesp.br",
                sesskey="MOCK_SESSKEY",
                expires_at=time.time() + 3600,
            )
        )

        # Patch SafeHttpClient to use mock transport
        orig_init = SafeHttpClient.__init__

        def patched_init(self: SafeHttpClient, settings: Settings, **kwargs: object) -> None:
            kwargs["transport"] = _build_mock_ava_handler()
            orig_init(self, settings, **kwargs)  # type: ignore[arg-type]

        monkeypatch.setattr(SafeHttpClient, "__init__", patched_init)
        monkeypatch.setattr(
            EncryptedSessionStore,
            "__init__",
            lambda self, s, **_kw: (
                setattr(self, "settings", s),
                setattr(self, "_use_keyring_for_key", False),
            )[0],
        )

        runner = CliRunner()

        r_ver = runner.invoke(app, ["--version"])
        assert r_ver.exit_code == 0
        assert "univesp-cli" in r_ver.stdout

        r_status = runner.invoke(app, ["-f", "json", "auth", "status"])
        assert r_status.exit_code == 0
        assert json.loads(r_status.stdout)["has_cached_session"] is True

        r_who = runner.invoke(app, ["-f", "json", "whoami"])
        assert r_who.exit_code == 0
        assert json.loads(r_who.stdout)["id"] == 10001

        r_courses = runner.invoke(app, ["-f", "json", "courses", "list"])
        assert r_courses.exit_code == 0
        assert len(json.loads(r_courses.stdout)) == 3

        r_grades = runner.invoke(app, ["-f", "json", "grades", "DPA005"])
        assert r_grades.exit_code == 0
        assert json.loads(r_grades.stdout)["course_total_value"] == 10.0

        r_audit = runner.invoke(app, ["-f", "markdown", "audit"])
        assert r_audit.exit_code == 0
        assert "ESTUDANTE EXEMPLO" in r_audit.stdout
        assert "0000000000XX" in r_audit.stdout

        r_not_found = runner.invoke(app, ["-f", "json", "grades", "DOESNOTEXIST"])
        assert r_not_found.exit_code == 4
        assert json.loads(r_not_found.stdout)["error"] == "NotFoundError"

        r_cache = runner.invoke(app, ["-f", "json", "cache", "status"])
        assert r_cache.exit_code == 0
        assert json.loads(r_cache.stdout)["active_entries"] > 0

        # Exercise all commands across table, markdown, and json output modes
        for fmt in ("table", "markdown", "json"):
            for args in (
                ["whoami"],
                ["courses", "list"],
                ["courses", "show", "DPA005"],
                ["courses", "show", "DPA005", "--pending-only"],
                ["courses", "page", "292636", "--text"],
                ["courses", "quiz", "292653"],
                ["courses", "materials", "DPA005"],
                ["deadlines"],
                ["grades"],
                ["grades", "DPA005"],
                ["notices"],
                ["notices", "--read", "238961"],
                ["inbox", "notifications"],
                ["inbox", "messages"],
                ["audit"],
                ["cache", "status"],
            ):
                res = runner.invoke(app, ["-f", fmt, *args])
                assert res.exit_code == 0, f"Failed ({fmt} {args}): {res.output}"
                if fmt == "json":
                    json.loads(res.stdout)

        # Exercise export, diff, download cert, cache clear, and auth logout
        export_file = tmp_settings.cache_dir / "dpa_export.md"
        r_exp = runner.invoke(app, ["courses", "export", "DPA005", "--out", str(export_file)])
        assert r_exp.exit_code == 0
        assert export_file.exists() and "unread: true" in export_file.read_text(encoding="utf-8")

        vault_dir = tmp_settings.cache_dir / "vault_sample"
        vault_dir.mkdir(exist_ok=True)
        r_diff = runner.invoke(app, ["-f", "table", "courses", "diff", "DPA005", str(vault_dir)])
        assert r_diff.exit_code == 0

        certs_dir = tmp_settings.cache_dir / "certs_out"
        r_cert = runner.invoke(
            app, ["-f", "json", "download", "cert", "DPA005", "--out", str(certs_dir)]
        )
        assert r_cert.exit_code == 0
        assert json.loads(r_cert.stdout)[0]["status"] == "downloaded"

        r_clr = runner.invoke(app, ["-f", "json", "cache", "clear"])
        assert r_clr.exit_code == 0
        assert json.loads(r_clr.stdout)["cleared"] is True

        r_out = runner.invoke(app, ["-f", "json", "auth", "logout"])
        assert r_out.exit_code == 0
        assert json.loads(r_out.stdout)["logged_out"] is True

"""Opt-in live integration smoke tests hitting real ava.univesp.br (`pytest -m live`)."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from univesp_cli.config import Settings
from univesp_cli.models import CourseClassification
from univesp_cli.services.audit import AuditService
from univesp_cli.services.ava import AvaService
from univesp_cli.services.downloader import DownloadService
from univesp_cli.transport.auth import AvaTransport


@pytest.mark.live
def test_live_univesp_end_to_end(tmp_path: Path) -> None:
    if not (os.environ.get("UNIVESP_USERNAME") and os.environ.get("UNIVESP_PASSWORD")):
        pytest.skip("UNIVESP_USERNAME / UNIVESP_PASSWORD not configured")

    settings = Settings(
        state_dir=tmp_path / "state",
        cache_dir=tmp_path / "cache",
        config_dir=tmp_path / "config",
    )
    with AvaTransport(settings) as transport:
        ava = AvaService(transport)
        profile = ava.get_profile()
        assert profile.id > 0
        assert profile.fullname

        courses = ava.list_courses(classification=CourseClassification.ALL_INCLUDING_HIDDEN)
        assert len(courses) >= 1

        dpa_grades = ava.get_course_grades("DPA005")
        assert dpa_grades.course.code == "DPA005"
        assert dpa_grades.course_total_value == 10.0

        report = AuditService(ava).run()
        assert report.user.id == profile.id

        certs = ava.get_certificates("DPA005")
        if certs:
            dl = DownloadService(transport.http)
            res = dl.download_certificate(certs[0], tmp_path / "certs")
            assert res.status == "downloaded"
            assert res.bytes_written > 1000

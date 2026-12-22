"""Safe downloader for UNIVESP certificates, PDFs/slides, and YouTube VTT transcripts."""

from __future__ import annotations

import html as htmlmod
import re
import subprocess
import tempfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

from univesp_cli.config import BRT_TZ
from univesp_cli.exceptions import UnivespError
from univesp_cli.models import CertificateInfo, ResourceRef, VideoRef
from univesp_cli.security.url_guard import resolve_safe_destination, sanitize_filename
from univesp_cli.transport.http import SafeHttpClient

_VTT_TS_RE = re.compile(r"(\d{2}):(\d{2}):(\d{2})")
_HTML_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")


@dataclass(frozen=True)
class DownloadResult:
    """Structured outcome for a single downloaded artifact."""

    title: str
    url: str
    destination: Path
    status: str  # downloaded | skipped | failed
    bytes_written: int = 0
    error: str | None = None


def parse_vtt_to_blocks(vtt_text: str) -> tuple[list[tuple[str, str]], str]:
    """Deduplicate rolling YouTube VTT captions into ``(MM:SS, text)`` pairs + duration."""
    blocks = re.split(r"\n\s*\n", vtt_text)
    entries: list[tuple[str, str]] = []
    prev_text = ""
    last_ts = "00:00"

    for block in blocks:
        lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
        if not lines:
            continue
        ts_idx = next((i for i, ln in enumerate(lines) if "-->" in ln), None)
        if ts_idx is None:
            continue
        ts_m = _VTT_TS_RE.search(lines[ts_idx])
        if not ts_m:
            continue
        hh, mm, ss = int(ts_m.group(1)), int(ts_m.group(2)), int(ts_m.group(3))
        ts = f"{hh * 60 + mm:02d}:{ss:02d}"
        last_ts = ts

        cleaned: list[str] = []
        for raw_ln in lines[ts_idx + 1 :]:
            text_ln = htmlmod.unescape(_HTML_TAG_RE.sub("", raw_ln)).strip()
            if text_ln:
                cleaned.append(text_ln)
        if not cleaned:
            continue

        if len(cleaned) >= 2 and prev_text and cleaned[0] == prev_text:
            text = " ".join(cleaned[1:]).strip()
        else:
            text = " ".join(cleaned).strip()
        text = _WS_RE.sub(" ", text)

        if not text or text == prev_text:
            continue
        if prev_text and text.startswith(prev_text):
            diff = text[len(prev_text) :].strip()
            if not diff:
                continue
            text = diff
        prev_text = cleaned[-1]
        entries.append((ts, text))

    return entries, last_ts


class DownloadService:
    """Downloads UNIVESP PDFs, official certificates, and YouTube transcripts safely."""

    def __init__(self, http_client: SafeHttpClient) -> None:
        self.http = http_client

    def download_certificate(
        self,
        cert: CertificateInfo,
        dest_dir: Path,
        *,
        overwrite: bool = False,
    ) -> DownloadResult:
        """Download an official UNIVESP course certificate PDF and verify its PDF header."""
        dest_dir.mkdir(parents=True, exist_ok=True)
        raw_name = (
            f"Certificado_{cert.code}_{sanitize_filename(cert.course_name, max_length=60)}.pdf"
        )
        target = resolve_safe_destination(dest_dir, raw_name)

        if target.exists() and not overwrite:
            return DownloadResult(
                title=cert.course_name,
                url=cert.download_url,
                destination=target,
                status="skipped",
                bytes_written=target.stat().st_size,
            )

        written, _content_type = self.http.download_to_file(
            cert.download_url,
            target,
            allow_external=False,
        )

        # Verify PDF magic bytes so an HTML error page isn't silently saved as .pdf
        magic = target.read_bytes()[:5]
        if magic != b"%PDF-":
            target.unlink(missing_ok=True)
            raise UnivespError(
                f"Downloaded certificate for {cert.course_name} is not a valid PDF.",
                hint="Verify the certificate is unlocked in AVA.",
            )

        return DownloadResult(
            title=cert.course_name,
            url=cert.download_url,
            destination=target,
            status="downloaded",
            bytes_written=written,
        )

    def download_resources(
        self,
        resources: list[ResourceRef],
        dest_dir: Path,
        *,
        allow_external: bool = False,
        overwrite: bool = False,
    ) -> list[DownloadResult]:
        """Safely download PDF/slide resources into ``dest_dir`` with path confinement."""
        dest_dir.mkdir(parents=True, exist_ok=True)
        results: list[DownloadResult] = []
        for res in resources:
            url_filename = Path(urlparse(res.url).path).name
            if not url_filename or "." not in url_filename:
                ext = ".pdf" if res.kind in {"pdf", "slides"} else ".bin"
                url_filename = f"{sanitize_filename(res.title, max_length=80)}{ext}"
            target = resolve_safe_destination(dest_dir, url_filename)

            if target.exists() and not overwrite:
                results.append(
                    DownloadResult(
                        title=res.title,
                        url=res.url,
                        destination=target,
                        status="skipped",
                        bytes_written=target.stat().st_size,
                    )
                )
                continue

            try:
                written, _ = self.http.download_to_file(
                    res.url,
                    target,
                    allow_external=allow_external,
                )
                results.append(
                    DownloadResult(
                        title=res.title,
                        url=res.url,
                        destination=target,
                        status="downloaded",
                        bytes_written=written,
                    )
                )
            except Exception as exc:
                results.append(
                    DownloadResult(
                        title=res.title,
                        url=res.url,
                        destination=target,
                        status="failed",
                        error=str(exc),
                    )
                )
        return results

    def download_transcript_markdown(
        self,
        video: VideoRef,
        dest_dir: Path,
        *,
        block_prefix: str = "v",
        overwrite: bool = False,
    ) -> DownloadResult:
        """Fetch Portuguese YouTube subtitles via yt-dlp and write Obsidian-ready Transcript.md."""
        dest_dir.mkdir(parents=True, exist_ok=True)
        fname = (
            f"{sanitize_filename(video.title, max_length=90)} ({video.youtube_id}) Transcript.md"
        )
        target = resolve_safe_destination(dest_dir, fname)

        if target.exists() and not overwrite:
            return DownloadResult(
                title=video.title,
                url=video.watch_url,
                destination=target,
                status="skipped",
                bytes_written=target.stat().st_size,
            )

        with tempfile.TemporaryDirectory(prefix="univesp-yt-") as tmp_dir:
            out_tpl = str(Path(tmp_dir) / f"{video.youtube_id}.%(ext)s")
            cmd = [
                "yt-dlp",
                "--skip-download",
                "--write-sub",
                "--write-auto-sub",
                "--sub-lang",
                "pt",
                "--sub-format",
                "vtt",
                "-o",
                out_tpl,
                video.watch_url,
            ]
            try:
                proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60, check=False)  # noqa: S603
            except FileNotFoundError as exc:
                raise UnivespError(
                    "yt-dlp is required to download YouTube transcripts.",
                    hint="Install optional media extras: `pip install 'univesp-cli[media]'`",
                ) from exc

            vtt_files = sorted(Path(tmp_dir).glob("*.vtt"))
            if not vtt_files:
                err_tail = (proc.stderr or proc.stdout or "No Portuguese subtitles found").strip()[
                    -220:
                ]
                return DownloadResult(
                    title=video.title,
                    url=video.watch_url,
                    destination=target,
                    status="failed",
                    error=err_tail,
                )

            vtt_text = vtt_files[0].read_text(encoding="utf-8", errors="ignore")
            entries, duration = parse_vtt_to_blocks(vtt_text)
            today_str = datetime.now(tz=BRT_TZ).strftime("%Y-%m-%d")

            md_lines = [
                "---",
                f"date: {today_str}",
                f'duration: "{duration}"',
                f'recording: "{video.watch_url}"',
                "unread: true",
                "---",
                "",
            ]
            for idx, (ts, text) in enumerate(entries):
                ts_id = ts.replace(":", "-")
                md_lines.append(f"[{ts}] {text} ^{block_prefix}-{idx}-{ts_id}")
                md_lines.append("")

            content = "\n".join(md_lines)
            target.write_text(content, encoding="utf-8")
            return DownloadResult(
                title=video.title,
                url=video.watch_url,
                destination=target,
                status="downloaded",
                bytes_written=len(content.encode("utf-8")),
            )

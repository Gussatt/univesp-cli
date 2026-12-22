"""Download commands: official certificates, PDFs/slides, and cleaned YouTube transcripts."""

from __future__ import annotations

from pathlib import Path

import typer
from rich.table import Table

from univesp_cli.cli.context import get_state, open_ava
from univesp_cli.cli.formatting import emit_json
from univesp_cli.exceptions import NotFoundError
from univesp_cli.models import OutputFormat
from univesp_cli.services.downloader import DownloadResult, DownloadService

download_app = typer.Typer(
    name="download",
    help="Safely download official certificates, PDFs/slides, and YouTube transcripts.",
    no_args_is_help=True,
)


def _render_download_results(
    ctx: typer.Context,
    results: list[DownloadResult],
    title: str,
) -> None:
    state = get_state(ctx)
    if state.output_format == OutputFormat.JSON:
        emit_json(
            [
                {
                    "title": r.title,
                    "url": r.url,
                    "destination": str(r.destination),
                    "status": r.status,
                    "bytes_written": r.bytes_written,
                    "error": r.error,
                }
                for r in results
            ]
        )
        return

    table = Table(title=f"{title} ({len(results)})")
    table.add_column("Status", no_wrap=True)
    table.add_column("Arquivo")
    table.add_column("Tamanho", justify="right", no_wrap=True)
    table.add_column("Observação", style="dim")

    for r in results:
        if r.status == "downloaded":
            st = "[bold green]✓ OK[/bold green]"
        elif r.status == "skipped":
            st = "[dim]↷ SKIP[/dim]"
        else:
            st = "[bold red]✗ FAIL[/bold red]"
        kb = f"{r.bytes_written / 1024:.1f} KB" if r.bytes_written else "-"
        table.add_row(st, r.destination.name, kb, r.error or str(r.destination))
    state.out_console.print(table)


@download_app.command("cert")
def download_cert_cmd(
    ctx: typer.Context,
    course: str = typer.Argument(
        ..., help="Course ID, discipline code (e.g. DPA005), or partial name."
    ),
    out: Path = typer.Option(Path("./downloads"), "--out", "-o", help="Destination directory."),
    overwrite: bool = typer.Option(False, "--overwrite", help="Overwrite existing files."),
) -> None:
    """Download official UNIVESP course certificate PDF(s) with PDF-header verification."""
    state = get_state(ctx)
    with open_ava(state) as ava:
        certs = ava.get_certificates(course, use_cache=state.use_cache)
        if not certs:
            raise NotFoundError(
                f"No downloadable certificate found for course '{course}'.",
                hint="Check that the course includes a Certificado module and is completed.",
            )
        dl = DownloadService(ava.transport.http)
        results = [dl.download_certificate(c, out, overwrite=overwrite) for c in certs]
    _render_download_results(ctx, results, "Certificados Baixados")


@download_app.command("pdfs")
def download_pdfs_cmd(
    ctx: typer.Context,
    course: str = typer.Argument(..., help="Course ID, discipline code, or partial name."),
    section: str | None = typer.Option(
        None,
        "--section",
        "-s",
        help="Optional section/page filter (e.g. 'S7', 'S8').",
    ),
    out: Path = typer.Option(Path("./downloads"), "--out", "-o", help="Destination directory."),
    allow_external: bool = typer.Option(
        False,
        "--allow-external",
        help="Allow PDFs hosted outside *.univesp.br (cookies are never sent externally).",
    ),
    overwrite: bool = typer.Option(False, "--overwrite", help="Overwrite existing files."),
) -> None:
    """Download course PDFs and lecture slides safely with host-allowlist and size limits."""
    state = get_state(ctx)
    with open_ava(state) as ava:
        mat = ava.get_course_materials(course, section_filter=section, use_cache=state.use_cache)
        pdfs = [r for r in mat.resources if r.kind in {"pdf", "slides"}]
        if not pdfs:
            raise NotFoundError(f"No PDF or slide links found for '{course}' (filter={section}).")
        dl = DownloadService(ava.transport.http)
        results = dl.download_resources(
            pdfs,
            out,
            allow_external=allow_external,
            overwrite=overwrite,
        )
    _render_download_results(ctx, results, f"PDFs & Slides — {mat.course.code or mat.course.id}")


@download_app.command("transcripts")
def download_transcripts_cmd(
    ctx: typer.Context,
    course: str = typer.Argument(..., help="Course ID, discipline code, or partial name."),
    section: str | None = typer.Option(
        None,
        "--section",
        "-s",
        help="Optional section/page filter (e.g. 'S7', 'S8').",
    ),
    out: Path = typer.Option(Path("./downloads"), "--out", "-o", help="Destination directory."),
    overwrite: bool = typer.Option(False, "--overwrite", help="Overwrite existing files."),
) -> None:
    """Fetch Portuguese YouTube subtitles via yt-dlp and emit Obsidian-ready Transcript.md files."""
    state = get_state(ctx)
    with open_ava(state) as ava:
        mat = ava.get_course_materials(course, section_filter=section, use_cache=state.use_cache)
        if not mat.videos:
            raise NotFoundError(
                f"No embedded YouTube videos found for '{course}' (filter={section})."
            )
        dl = DownloadService(ava.transport.http)
        results = [
            dl.download_transcript_markdown(
                v,
                out,
                block_prefix=f"v{idx + 1}",
                overwrite=overwrite,
            )
            for idx, v in enumerate(mat.videos)
        ]
    _render_download_results(ctx, results, f"Transcrições — {mat.course.code or mat.course.id}")

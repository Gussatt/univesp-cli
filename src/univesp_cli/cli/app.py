"""Root Typer application wiring all subcommands, global flags, and exit-code handling."""

from __future__ import annotations

import typer

from univesp_cli import __version__
from univesp_cli.cli.commands.academic import (
    audit_cmd,
    deadlines_cmd,
    grades_cmd,
    notices_cmd,
    whoami_cmd,
)
from univesp_cli.cli.commands.auth import auth_app
from univesp_cli.cli.commands.cache import cache_app
from univesp_cli.cli.commands.courses import courses_app
from univesp_cli.cli.commands.download import download_app
from univesp_cli.cli.commands.inbox import inbox_app
from univesp_cli.cli.context import AppState
from univesp_cli.config import Settings
from univesp_cli.models import OutputFormat

app = typer.Typer(
    name="univesp",
    help=(
        "Secure, API-first command-line client for AVA UNIVESP (Moodle Workplace). "
        "Supports encrypted sessions, structured JSON/Markdown/Rich output, gradebooks, "
        "deadlines, course materials, vault diffing, and safe downloads."
    ),
    no_args_is_help=True,
    pretty_exceptions_enable=False,
)


def _version_callback(value: bool) -> None:
    if value:
        typer.echo(f"univesp-cli {__version__}")
        raise typer.Exit()


@app.callback()
def main_callback(
    ctx: typer.Context,
    output_format: OutputFormat = typer.Option(
        OutputFormat.TABLE,
        "--format",
        "-f",
        help="Output format: table (Rich), json (machine-readable), or markdown.",
    ),
    no_cache: bool = typer.Option(
        False,
        "--no-cache",
        help="Bypass the local SQLite TTL cache and fetch live data from AVA.",
    ),
    verbose: bool = typer.Option(
        False,
        "--verbose",
        "-v",
        help="Enable secret-redacted debug logging to stderr.",
    ),
    version: bool = typer.Option(
        False,
        "--version",
        "-V",
        callback=_version_callback,
        is_eager=True,
        help="Print version and exit.",
    ),
) -> None:
    """Global options applied across all univesp-cli commands."""
    _ = version
    settings = Settings.from_env(use_cache=not no_cache)
    state = AppState(
        output_format=output_format,
        use_cache=settings.use_cache,
        verbose=verbose,
        settings=settings,
    )
    state.configure_logging()
    ctx.obj = state


# Subcommand groups
app.add_typer(auth_app, name="auth")
app.add_typer(courses_app, name="courses")
app.add_typer(inbox_app, name="inbox")
app.add_typer(download_app, name="download")
app.add_typer(cache_app, name="cache")

# High-frequency top-level commands
app.command("whoami")(whoami_cmd)
app.command("deadlines")(deadlines_cmd)
app.command("grades")(grades_cmd)
app.command("notices")(notices_cmd)
app.command("audit")(audit_cmd)


def main() -> None:
    """Console script entry point for `univesp` and `univesp-cli`."""
    app()

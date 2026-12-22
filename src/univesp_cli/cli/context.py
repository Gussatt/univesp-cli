"""Shared CLI runtime context, logging setup, and semantic error boundary."""

from __future__ import annotations

import json
import logging
import sys
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field

import typer
from rich.console import Console

from univesp_cli.config import Settings
from univesp_cli.exceptions import ExitCode, UnivespError
from univesp_cli.models import OutputFormat
from univesp_cli.security.redaction import RedactingFilter
from univesp_cli.services.ava import AvaService
from univesp_cli.services.cache import LocalCache
from univesp_cli.transport.auth import AvaTransport


@dataclass
class AppState:
    """Global options propagated through Typer Context.obj."""

    output_format: OutputFormat = OutputFormat.TABLE
    use_cache: bool = True
    verbose: bool = False
    settings: Settings = field(default_factory=Settings.from_env)
    redacting_filter: RedactingFilter = field(default_factory=RedactingFilter)
    out_console: Console = field(default_factory=lambda: Console())
    err_console: Console = field(default_factory=lambda: Console(stderr=True))

    def configure_logging(self) -> None:
        root = logging.getLogger("univesp_cli")
        root.handlers.clear()
        handler = logging.StreamHandler(sys.stderr)
        handler.addFilter(self.redacting_filter)
        handler.setFormatter(logging.Formatter("[%(levelname)s] %(name)s: %(message)s"))
        root.addHandler(handler)
        root.setLevel(logging.DEBUG if self.verbose else logging.WARNING)


def get_state(ctx: typer.Context) -> AppState:
    """Retrieve initialized AppState from Typer context."""
    obj = ctx.obj
    if isinstance(obj, AppState):
        return obj
    state = AppState()
    ctx.obj = state
    return state


@contextmanager
def open_ava(state: AppState) -> Iterator[AvaService]:
    """Open managed AvaTransport + AvaService and map typed errors to semantic exit codes."""
    transport = AvaTransport(
        state.settings,
        redacting_filter=state.redacting_filter,
    )
    cache = LocalCache(state.settings.cache_db_file, enabled=state.use_cache)
    ava = AvaService(transport, cache=cache)
    try:
        yield ava
    except UnivespError as exc:
        emit_error(state, exc)
        raise typer.Exit(code=int(exc.exit_code)) from None
    finally:
        transport.close()


def emit_error(state: AppState, exc: UnivespError) -> None:
    """Render an error in JSON (to stdout) or Rich human format (to stderr)."""
    if state.output_format == OutputFormat.JSON:
        payload: dict[str, object] = {
            "error": type(exc).__name__,
            "code": int(exc.exit_code),
            "message": exc.message,
        }
        if exc.hint:
            payload["hint"] = exc.hint
        sys.stdout.write(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
    else:
        state.err_console.print(f"[bold red]Error ({type(exc).__name__}):[/bold red] {exc.message}")
        if exc.hint:
            state.err_console.print(f"[dim]Hint: {exc.hint}[/dim]")


def emit_unexpected_error(state: AppState, exc: Exception) -> None:
    """Render an unexpected runtime exception cleanly."""
    if state.output_format == OutputFormat.JSON:
        payload = {
            "error": type(exc).__name__,
            "code": int(ExitCode.ERROR),
            "message": str(exc),
        }
        sys.stdout.write(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
    else:
        state.err_console.print(f"[bold red]Unexpected error:[/bold red] {exc}")

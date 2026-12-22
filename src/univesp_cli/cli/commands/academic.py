"""Top-level academic commands: whoami, deadlines, grades, notices, audit."""

from __future__ import annotations

import typer

from univesp_cli.cli.context import get_state, open_ava
from univesp_cli.cli.formatting import (
    render_audit,
    render_course_grades,
    render_deadlines,
    render_forum_thread,
    render_grades_overview,
    render_notices,
    render_profile,
)
from univesp_cli.exceptions import UnivespError
from univesp_cli.services.audit import AuditService


def whoami_cmd(ctx: typer.Context) -> None:
    """Show the currently authenticated AVA UNIVESP student profile."""
    state = get_state(ctx)
    with open_ava(state) as ava:
        profile = ava.get_profile(use_cache=state.use_cache)
    render_profile(state.out_console, profile, state.output_format)


def deadlines_cmd(
    ctx: typer.Context,
    days_back: int = typer.Option(
        60, "--days-back", help="Lookback window in days for overdue items."
    ),
    days_ahead: int = typer.Option(
        120, "--days-ahead", help="Lookahead window in days for upcoming items."
    ),
    month: str | None = typer.Option(
        None,
        "--month",
        "-m",
        help="Fetch full Moodle calendar for a specific month in YYYY-MM format (e.g. 2026-12).",
    ),
) -> None:
    """List overdue and upcoming AVA deadlines and calendar events chronologically."""
    state = get_state(ctx)
    with open_ava(state) as ava:
        if month:
            parts = month.strip().split("-")
            if len(parts) != 2 or not (parts[0].isdigit() and parts[1].isdigit()):
                raise UnivespError(
                    f"Invalid --month value '{month}'.",
                    hint="Use YYYY-MM format, e.g. --month 2026-12.",
                )
            year_i, month_i = int(parts[0]), int(parts[1])
            if not (1 <= month_i <= 12):
                raise UnivespError(f"Month must be between 01 and 12, got '{month}'.")
            events = ava.get_calendar_month(year_i, month_i)
        else:
            events = ava.get_deadlines(
                days_back=days_back,
                days_ahead=days_ahead,
                include_calendar=True,
                use_cache=state.use_cache,
            )
    render_deadlines(state.out_console, events, state.output_format)


def grades_cmd(
    ctx: typer.Context,
    course: str | None = typer.Argument(
        None,
        help="Optional course ID, code (e.g. DPA005), or partial name for detailed item breakdown.",
    ),
) -> None:
    """Show overview grades for all courses, or detailed weighted breakdown for one course."""
    state = get_state(ctx)
    with open_ava(state) as ava:
        if course:
            report = ava.get_course_grades(course, use_cache=state.use_cache)
            render_course_grades(state.out_console, report, state.output_format)
        else:
            overview = ava.get_grades_overview(use_cache=state.use_cache)
            render_grades_overview(state.out_console, overview, state.output_format)


def notices_cmd(
    ctx: typer.Context,
    course: str | None = typer.Argument(
        None,
        help="Optional course ID, code, or partial name. Defaults to all active courses.",
    ),
    limit: int = typer.Option(10, "--limit", "-n", help="Maximum discussions per course."),
    read: int | None = typer.Option(
        None,
        "--read",
        "-r",
        help="Read full post body & links for a specific discussion ID.",
    ),
) -> None:
    """List recent course announcements (Avisos) or read a full announcement thread."""
    state = get_state(ctx)
    with open_ava(state) as ava:
        if read is not None:
            thread = ava.read_discussion(read, use_cache=state.use_cache)
            render_forum_thread(state.out_console, thread, state.output_format)
        else:
            notices = ava.get_notices(
                course_query=course,
                limit_per_course=limit,
                use_cache=state.use_cache,
            )
            render_notices(state.out_console, notices, state.output_format)


def audit_cmd(
    ctx: typer.Context,
    include_hidden: bool = typer.Option(
        False,
        "--include-hidden",
        help="Include archived/hidden past-bimester courses in the audit.",
    ),
    days_ahead: int = typer.Option(
        120,
        "--days-ahead",
        help="Lookahead horizon for upcoming deadlines.",
    ),
) -> None:
    """Run a unified daily AVA UNIVESP audit (courses, deadlines, pending items, notices, certs)."""
    state = get_state(ctx)
    with open_ava(state) as ava:
        report = AuditService(ava).run(
            include_hidden=include_hidden,
            days_ahead=days_ahead,
            use_cache=state.use_cache,
        )
    render_audit(state.out_console, report, state.output_format)

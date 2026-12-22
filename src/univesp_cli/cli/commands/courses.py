"""Course inspection, search, materials scanning, Obsidian export, and vault diff commands."""

from __future__ import annotations

import sys
from pathlib import Path

import typer

from univesp_cli.cli.context import get_state, open_ava
from univesp_cli.cli.formatting import (
    emit_json,
    render_course_materials,
    render_course_structure,
    render_courses,
    render_page_content,
    render_quiz_summary,
    render_vault_diff,
)
from univesp_cli.models import CourseClassification, OutputFormat
from univesp_cli.services.exporter import render_course_obsidian_markdown

courses_app = typer.Typer(
    name="courses",
    help="List, inspect, search, scan materials, export, and diff AVA UNIVESP courses.",
    no_args_is_help=True,
)


@courses_app.command("list")
def list_courses_cmd(
    ctx: typer.Context,
    classification: CourseClassification = typer.Option(
        CourseClassification.ALL,
        "--filter",
        "-c",
        help="Timeline filter: inprogress, all, allincludinghidden, past, future, hidden.",
    ),
) -> None:
    """List enrolled AVA UNIVESP courses and completion progress."""
    state = get_state(ctx)
    with open_ava(state) as ava:
        courses = ava.list_courses(classification=classification, use_cache=state.use_cache)
    render_courses(state.out_console, courses, state.output_format)


@courses_app.command("show")
def show_course_cmd(
    ctx: typer.Context,
    course: str = typer.Argument(
        ...,
        help="Course ID (e.g. 20129), code (e.g. DPA005), or partial name (e.g. acessibilidade).",
    ),
    pending_only: bool = typer.Option(
        False,
        "--pending-only",
        help="Show only activities marked as incomplete/pending.",
    ),
) -> None:
    """Show hierarchical sections, modules, CMIDs, and completion state for a course."""
    state = get_state(ctx)
    with open_ava(state) as ava:
        structure = ava.get_course_structure(course, use_cache=state.use_cache)
    render_course_structure(
        state.out_console,
        structure,
        state.output_format,
        pending_only=pending_only,
    )


@courses_app.command("search")
def search_courses_cmd(
    ctx: typer.Context,
    query: str = typer.Argument(..., help="Search keyword across AVA UNIVESP courses."),
) -> None:
    """Search AVA UNIVESP course catalog."""
    state = get_state(ctx)
    with open_ava(state) as ava:
        courses = ava.search_courses(query)
    render_courses(state.out_console, courses, state.output_format)


@courses_app.command("page")
def page_cmd(
    ctx: typer.Context,
    cmid: int = typer.Argument(..., help="Moodle Page course-module ID (from `courses show`)."),
    text: bool = typer.Option(
        False,
        "--text",
        help="Also print extracted body prose text.",
    ),
) -> None:
    """Extract embedded YouTube videoaulas, slides, PDFs, REAs, and text from an AVA Page."""
    state = get_state(ctx)
    with open_ava(state) as ava:
        page = ava.get_page(cmid, use_cache=state.use_cache)
    render_page_content(state.out_console, page, state.output_format, show_text=text)


@courses_app.command("quiz")
def quiz_cmd(
    ctx: typer.Context,
    cmid: int = typer.Argument(..., help="Moodle Quiz course-module ID (from `courses show`)."),
) -> None:
    """Inspect a quiz's open/close window, final grade, and attempt history."""
    state = get_state(ctx)
    with open_ava(state) as ava:
        quiz = ava.get_quiz(cmid, use_cache=state.use_cache)
    render_quiz_summary(state.out_console, quiz, state.output_format)


@courses_app.command("materials")
def materials_cmd(
    ctx: typer.Context,
    course: str = typer.Argument(..., help="Course ID, discipline code, or partial name."),
    section: str | None = typer.Option(
        None,
        "--section",
        "-s",
        help="Filter pages/sections by substring (e.g. 'S7', 'Semana 7', 'Quinzena 6').",
    ),
) -> None:
    """Scan all visible course pages to aggregate YouTube videos, PDFs, slides, REAs, and certs."""
    state = get_state(ctx)
    with open_ava(state) as ava:
        materials = ava.get_course_materials(
            course,
            section_filter=section,
            use_cache=state.use_cache,
        )
    render_course_materials(state.out_console, materials, state.output_format)


@courses_app.command("export")
def export_cmd(
    ctx: typer.Context,
    course: str = typer.Argument(..., help="Course ID, discipline code, or partial name."),
    out: Path | None = typer.Option(
        None,
        "--out",
        "-o",
        help="Destination file path (prints to stdout if omitted).",
    ),
    with_materials: bool = typer.Option(
        True,
        "--with-materials/--no-materials",
        help="Include scanned videos, PDFs, REAs, and certificates.",
    ),
    with_grades: bool = typer.Option(
        True,
        "--with-grades/--no-grades",
        help="Include course gradebook breakdown.",
    ),
) -> None:
    """Export a complete course snapshot to Obsidian-ready Markdown or JSON."""
    state = get_state(ctx)
    with open_ava(state) as ava:
        structure = ava.get_course_structure(course, use_cache=state.use_cache)
        materials = (
            ava.get_course_materials(str(structure.course.id), use_cache=state.use_cache)
            if with_materials
            else None
        )
        grades = (
            ava.get_course_grades(str(structure.course.id), use_cache=state.use_cache)
            if with_grades
            else None
        )

    if state.output_format == OutputFormat.JSON:
        payload = {
            "structure": structure.model_dump(mode="json"),
            "materials": materials.model_dump(mode="json") if materials else None,
            "grades": grades.model_dump(mode="json") if grades else None,
        }
        if out:
            out.parent.mkdir(parents=True, exist_ok=True)
            import json

            out.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
            state.err_console.print(f"[green]✓ Exported JSON to {out}[/green]")
        else:
            emit_json(payload)
        return

    markdown = render_course_obsidian_markdown(structure, materials=materials, grades=grades)
    if out:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(markdown, encoding="utf-8")
        state.err_console.print(f"[green]✓ Exported Obsidian Markdown to {out}[/green]")
    else:
        sys.stdout.write(markdown)


@courses_app.command("diff")
def diff_cmd(
    ctx: typer.Context,
    course: str = typer.Argument(..., help="Course ID, discipline code, or partial name."),
    local_dirs: list[Path] = typer.Argument(
        ...,
        help="One or more local study / Obsidian directories to compare against AVA materials.",
    ),
) -> None:
    """Compare AVA course videos and readings against local Obsidian/study directories."""
    state = get_state(ctx)
    with open_ava(state) as ava:
        diff_report = ava.diff_vault(course, local_dirs, use_cache=state.use_cache)
    render_vault_diff(state.out_console, diff_report, state.output_format)

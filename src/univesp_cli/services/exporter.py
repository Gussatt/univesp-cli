"""Obsidian-compatible Markdown exporter (no H1 title, YAML frontmatter with unread: true)."""

from __future__ import annotations

from datetime import datetime

from univesp_cli.config import BRT_TZ
from univesp_cli.models import CourseGradeReport, CourseMaterials, CourseStructure


def render_course_obsidian_markdown(
    structure: CourseStructure,
    *,
    materials: CourseMaterials | None = None,
    grades: CourseGradeReport | None = None,
) -> str:
    """Render a course snapshot into clean Obsidian Markdown following vault conventions."""
    now = datetime.now(tz=BRT_TZ)
    c = structure.course
    code_tag = (c.code or f"course-{c.id}").lower()

    lines = [
        "---",
        f"created: {now.isoformat(timespec='seconds')}",
        f"updated: {now.isoformat(timespec='seconds')}",
        f"date: {now.strftime('%Y-%m-%d')}",
        f"course_id: {c.id}",
        f'course_code: "{c.code or ""}"',
        "tags:",
        "  - univesp",
        f"  - {code_tag}",
        "unread: true",
        "---",
        "",
        f"> [!info] **{c.fullname}**",
        f"> **Código:** `{c.code or c.shortname}` | **Course ID:** `{c.id}`"
        f" | **Progresso AVA:** `{c.progress if c.progress is not None else 'N/A'}%`",
        f"> **Link AVA:** [Abrir disciplina no AVA]({c.view_url})",
        "",
        "## Estrutura Curricular e Status",
        "",
        "| Seção | Atividades | Concluídas | Pendentes |",
        "| :--- | ---: | ---: | ---: |",
    ]

    for sec in structure.sections:
        total = len(sec.activities)
        done = sum(1 for a in sec.activities if a.completion.value.startswith("completed"))
        pend = sum(1 for a in sec.activities if a.completion.value == "pending")
        prefix = "↳ " if sec.is_delegated else ""
        lines.append(f"| {prefix}{sec.title} | {total} | {done} | {pend} |")

    if grades and grades.items:
        lines.extend(
            [
                "",
                "## Notas no AVA",
                "",
                "| Item | Peso | Nota | Porcentagem |",
                "| :--- | :--- | :--- | :--- |",
            ]
        )
        for item in grades.items:
            name = f"**{item.name}**" if item.is_total else item.name
            w_val = item.weight_raw or "-"
            pct_val = item.percentage_raw or "-"
            lines.append(f"| {name} | {w_val} | {item.grade_raw} | {pct_val} |")

    if materials and materials.videos:
        lines.extend(["", "## Videoaulas e Entrevistas", ""])
        for v in materials.videos:
            extras: list[str] = []
            if v.audiodescricao_url:
                extras.append(f"[Audiodescrição]({v.audiodescricao_url})")
            if v.slides_url:
                extras.append(f"[Slides]({v.slides_url})")
            suffix = f" ({' · '.join(extras)})" if extras else ""
            lines.append(f"- [{v.title}]({v.watch_url}) `{v.youtube_id}`{suffix}")

    if materials and materials.resources:
        lines.extend(["", "## Materiais, Textos-Base e REAs", ""])
        for r in materials.resources:
            lines.append(f"- `[{r.kind}]` [{r.title}]({r.url})")

    if materials and materials.certificates:
        lines.extend(["", "## Certificados Disponíveis", ""])
        for cert in materials.certificates:
            lines.append(f"- Código `{cert.code}` — [Baixar PDF]({cert.download_url})")

    lines.append("")
    return "\n".join(lines)

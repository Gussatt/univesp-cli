"""Output renderers for Rich tables/trees, pure JSON, and clean Markdown."""

from __future__ import annotations

import json
import sys
from datetime import datetime, timedelta
from typing import Any

from pydantic import BaseModel
from rich.console import Console
from rich.markup import escape as rich_escape
from rich.panel import Panel
from rich.table import Table
from rich.tree import Tree

from univesp_cli.config import BRT_TZ
from univesp_cli.models import (
    AuditReport,
    CompletionStatus,
    Conversation,
    ConversationMessage,
    Course,
    CourseGradeOverview,
    CourseGradeReport,
    CourseMaterials,
    CourseStructure,
    Deadline,
    ForumDiscussion,
    ForumThread,
    Notification,
    OutputFormat,
    PageContent,
    QuizSummary,
    UserProfile,
    VaultDiffReport,
)


def fmt_dt(dt: datetime | None) -> str:
    if dt is None:
        return "-"
    return dt.astimezone(BRT_TZ).strftime("%d/%m/%Y %H:%M")


def emit_json(data: Any) -> None:
    """Write pure UTF-8 JSON to stdout for piping into jq or AI agents."""
    if isinstance(data, BaseModel):
        text = data.model_dump_json(indent=2)
    elif isinstance(data, list) and all(isinstance(x, BaseModel) for x in data):
        text = json.dumps([x.model_dump(mode="json") for x in data], ensure_ascii=False, indent=2)
    else:
        text = json.dumps(data, ensure_ascii=False, indent=2, default=str)
    sys.stdout.write(text + "\n")


def _completion_badge(status: CompletionStatus) -> str:
    if status in {CompletionStatus.COMPLETED, CompletionStatus.COMPLETED_PASS}:
        return "[green]✓[/green]"
    if status == CompletionStatus.COMPLETED_FAIL:
        return "[red]✗[/red]"
    if status == CompletionStatus.PENDING:
        return "[yellow]○[/yellow]"
    return "[dim]·[/dim]"


def render_profile(console: Console, profile: UserProfile, fmt: OutputFormat) -> None:
    if fmt == OutputFormat.JSON:
        emit_json(profile)
        return
    if fmt == OutputFormat.MARKDOWN:
        lines = [
            f"- **Nome:** {profile.fullname}",
            f"- **Usuário:** `{profile.username}`",
            f"- **User ID:** `{profile.id}`",
            f"- **E-mail:** {profile.email}",
        ]
        if profile.city:
            lines.append(f"- **Cidade:** {profile.city}")
        sys.stdout.write("\n".join(lines) + "\n")
        return

    table = Table(title="Perfil AVA UNIVESP", show_header=False, box=None)
    table.add_column("Field", style="bold cyan")
    table.add_column("Value")
    table.add_row("Nome", profile.fullname)
    table.add_row("Usuário", profile.username)
    table.add_row("User ID", str(profile.id))
    table.add_row("E-mail", profile.email)
    if profile.city:
        table.add_row("Cidade", profile.city)
    if profile.profile_url:
        table.add_row("Perfil", profile.profile_url)
    console.print(table)


def render_courses(console: Console, courses: list[Course], fmt: OutputFormat) -> None:
    if fmt == OutputFormat.JSON:
        emit_json(courses)
        return
    if fmt == OutputFormat.MARKDOWN:
        lines = [
            "| ID | Código | Disciplina | Progresso | Oculta |",
            "| :--- | :--- | :--- | ---: | :--- |",
        ]
        for c in courses:
            prog = f"{c.progress:.0f}%" if c.progress is not None else "-"
            hidden_lbl = "Sim" if c.hidden else "Não"
            lines.append(f"| `{c.id}` | `{c.code or '-'}` | {c.fullname} | {prog} | {hidden_lbl} |")
        sys.stdout.write("\n".join(lines) + "\n")
        return

    table = Table(title=f"Disciplinas AVA UNIVESP ({len(courses)})")
    table.add_column("ID", style="cyan", no_wrap=True)
    table.add_column("Código", style="bold magenta", no_wrap=True)
    table.add_column("Disciplina")
    table.add_column("Progresso", justify="right", no_wrap=True)
    table.add_column("Status", no_wrap=True)

    for c in courses:
        if c.progress is None:
            prog_str = "[dim]-[/dim]"
        elif c.progress >= 100:
            prog_str = f"[green]{c.progress:.0f}%[/green]"
        else:
            prog_str = f"[yellow]{c.progress:.0f}%[/yellow]"
        status_str = "[dim]oculta[/dim]" if c.hidden else "[green]ativa[/green]"
        table.add_row(str(c.id), c.code or "-", c.fullname, prog_str, status_str)
    console.print(table)


def render_course_structure(
    console: Console,
    structure: CourseStructure,
    fmt: OutputFormat,
    *,
    pending_only: bool = False,
) -> None:
    if fmt == OutputFormat.JSON:
        emit_json(structure)
        return
    if fmt == OutputFormat.MARKDOWN:
        c = structure.course
        prog_val = f"{c.progress:.0f}%" if c.progress is not None else "-"
        lines = [
            f"**{c.fullname}** (`{c.code or c.id}` — Progresso: {prog_val})",
            "",
        ]
        for sec in structure.sections:
            acts = (
                [a for a in sec.activities if a.completion == CompletionStatus.PENDING]
                if pending_only
                else sec.activities
            )
            if pending_only and not acts:
                continue
            prefix = "  " if sec.is_delegated else ""
            lines.append(f"{prefix}- **{sec.title}** ({len(acts)} itens)")
            for a in acts:
                mark = "x" if a.completion.value.startswith("completed") else " "
                lines.append(f"{prefix}  - [{mark}] `{a.id}` `[{a.module}]` {a.name}")
        sys.stdout.write("\n".join(lines) + "\n")
        return

    c = structure.course
    prog = f"{c.progress:.0f}%" if c.progress is not None else "N/A"
    root = Tree(f"[bold cyan]{rich_escape(c.fullname)}[/bold cyan] [dim](ID {c.id} · {prog})[/dim]")
    for sec in structure.sections:
        acts = (
            [a for a in sec.activities if a.completion == CompletionStatus.PENDING]
            if pending_only
            else sec.activities
        )
        if pending_only and not acts:
            continue
        sec_title = rich_escape(sec.title)
        sec_label = (
            f"[italic]{sec_title}[/italic]" if sec.is_delegated else f"[bold]{sec_title}[/bold]"
        )
        branch = root.add(f"{sec_label} [dim]({len(acts)})[/dim]")
        for a in acts:
            branch.add(
                f"{_completion_badge(a.completion)} [dim]{a.id}[/dim] "
                f"[magenta]\\[{rich_escape(a.module)}][/magenta] {rich_escape(a.name)}"
            )
    console.print(root)


def render_deadlines(console: Console, deadlines: list[Deadline], fmt: OutputFormat) -> None:
    if fmt == OutputFormat.JSON:
        emit_json(deadlines)
        return
    now = datetime.now(tz=BRT_TZ)
    week_out = now + timedelta(days=7)

    if fmt == OutputFormat.MARKDOWN:
        if not deadlines:
            sys.stdout.write("Nenhum prazo ou evento encontrado.\n")
            return
        lines = [
            "| Prazo (BRT) | Disciplina | Evento | Status |",
            "| :--- | :--- | :--- | :--- |",
        ]
        for d in deadlines:
            if d.overdue and d.source == "timeline":
                status = "ATRASADO"
            elif d.overdue or (d.due_at and d.due_at < now):
                status = "Passado"
            elif d.due_at and d.due_at <= week_out:
                status = "PRÓXIMOS 7 DIAS"
            else:
                status = "Agendado"
            lines.append(
                f"| {fmt_dt(d.due_at)} | `{d.course_shortname or '-'}` | {d.name} | {status} |"
            )
        sys.stdout.write("\n".join(lines) + "\n")
        return

    if not deadlines:
        console.print("[green]Nenhum prazo pendente ou evento próximo encontrado.[/green]")
        return

    table = Table(title=f"Prazos e Calendário AVA ({len(deadlines)})")
    table.add_column("Data/Hora (BRT)", no_wrap=True)
    table.add_column("Disciplina", style="magenta")
    table.add_column("Atividade / Evento")
    table.add_column("Origem", style="dim", no_wrap=True)
    table.add_column("Status", no_wrap=True)

    for d in deadlines:
        if d.overdue and d.source == "timeline":
            status = "[bold red]ATRASADO[/bold red]"
        elif d.overdue or (d.due_at and d.due_at < now):
            status = "[dim]Passado[/dim]"
        elif d.due_at and d.due_at <= week_out:
            status = "[bold yellow]≤ 7 dias[/bold yellow]"
        else:
            status = "[green]Agendado[/green]"
        table.add_row(
            fmt_dt(d.due_at),
            d.course_shortname or "-",
            d.name,
            d.source,
            status,
        )
    console.print(table)


def render_grades_overview(
    console: Console,
    rows: list[CourseGradeOverview],
    fmt: OutputFormat,
) -> None:
    if fmt == OutputFormat.JSON:
        emit_json(rows)
        return
    if fmt == OutputFormat.MARKDOWN:
        lines = ["| ID | Disciplina | Nota |", "| :--- | :--- | ---: |"]
        for r in rows:
            lines.append(f"| `{r.course_id or '-'}` | {r.course_name} | {r.grade_raw} |")
        sys.stdout.write("\n".join(lines) + "\n")
        return

    table = Table(title="Resumo Geral de Notas")
    table.add_column("ID", style="cyan", no_wrap=True)
    table.add_column("Disciplina")
    table.add_column("Nota", justify="right", style="bold")
    for r in rows:
        grade_style = "[green]" if (r.grade_value is not None and r.grade_value >= 5.0) else ""
        grade_end = "[/green]" if grade_style else ""
        table.add_row(
            str(r.course_id or "-"), r.course_name, f"{grade_style}{r.grade_raw}{grade_end}"
        )
    console.print(table)


def render_course_grades(console: Console, report: CourseGradeReport, fmt: OutputFormat) -> None:
    if fmt == OutputFormat.JSON:
        emit_json(report)
        return
    if fmt == OutputFormat.MARKDOWN:
        lines = [
            f"**Notas — {report.course.fullname}**",
            "",
            "| Item | Peso | Nota | Intervalo | % |",
            "| :--- | :--- | ---: | :--- | ---: |",
        ]
        for item in report.items:
            nm = f"**{item.name}**" if item.is_total else item.name
            w_val = item.weight_raw or "-"
            r_val = item.range_raw or "-"
            p_val = item.percentage_raw or "-"
            lines.append(f"| {nm} | {w_val} | {item.grade_raw} | {r_val} | {p_val} |")
        sys.stdout.write("\n".join(lines) + "\n")
        return

    has_weights = any(i.weight_raw for i in report.items)
    table = Table(
        title=f"Boletim — {report.course.code or report.course.id} ({report.course.fullname})"
    )
    table.add_column("Item de Nota")
    if has_weights:
        table.add_column("Peso", justify="right")
    table.add_column("Nota", justify="right", style="bold")
    if has_weights:
        table.add_column("Intervalo", justify="center")
        table.add_column("%", justify="right")

    for item in report.items:
        style = "bold cyan" if item.is_total else ""
        row = [item.name]
        if has_weights:
            row.append(item.weight_raw or "-")
        row.append(item.grade_raw)
        if has_weights:
            row.append(item.range_raw or "-")
            row.append(item.percentage_raw or "-")
        table.add_row(*row, style=style)
    console.print(table)


def render_notices(console: Console, notices: list[ForumDiscussion], fmt: OutputFormat) -> None:
    if fmt == OutputFormat.JSON:
        emit_json(notices)
        return
    if fmt == OutputFormat.MARKDOWN:
        if not notices:
            sys.stdout.write("Nenhum aviso encontrado.\n")
            return
        lines = [
            "| ID | Disciplina | Assunto | Autor | Data |",
            "| :--- | :--- | :--- | :--- | :--- |",
        ]
        for n in notices:
            dt_val = n.last_post_at_raw or n.created_at_raw or "-"
            lines.append(
                f"| `{n.id}` | `{n.course_shortname or '-'}` | {n.title} | "
                f"{n.author or '-'} | {dt_val} |"
            )
        sys.stdout.write("\n".join(lines) + "\n")
        return

    if not notices:
        console.print("[dim]Nenhum aviso encontrado.[/dim]")
        return

    table = Table(title=f"Avisos dos Cursos ({len(notices)})")
    table.add_column("ID", style="cyan", no_wrap=True)
    table.add_column("Disciplina", style="magenta", no_wrap=True)
    table.add_column("Assunto")
    table.add_column("Autor", style="dim")
    table.add_column("Último post", style="dim", no_wrap=True)
    for n in notices:
        pin = "📌 " if n.pinned else ""
        table.add_row(
            str(n.id),
            n.course_shortname or "-",
            f"{pin}{n.title}",
            n.author or "-",
            n.last_post_at_raw or n.created_at_raw or "-",
        )
    console.print(table)


def render_forum_thread(console: Console, thread: ForumThread, fmt: OutputFormat) -> None:
    if fmt == OutputFormat.JSON:
        emit_json(thread)
        return
    if fmt == OutputFormat.MARKDOWN:
        lines = [f"## {thread.title}", f"URL: {thread.url}", ""]
        for p in thread.posts:
            lines.append(f"### {p.author or 'Autor'} ({p.posted_at_raw})")
            lines.append("")
            lines.append(p.body_text)
            if p.links:
                lines.append("")
                lines.append("**Links:**")
                for lk in p.links:
                    lines.append(f"- [{lk.title}]({lk.url})")
            lines.append("")
        sys.stdout.write("\n".join(lines) + "\n")
        return

    console.print(
        Panel(
            f"[bold]{rich_escape(thread.title)}[/bold]\n[dim]{rich_escape(thread.url)}[/dim]",
            border_style="cyan",
        )
    )
    for p in thread.posts:
        header = (
            f"[bold cyan]{rich_escape(p.author or 'Autor')}[/bold cyan] "
            f"[dim]{rich_escape(p.posted_at_raw)}[/dim]"
        )
        body = rich_escape(p.body_text)
        if p.links:
            body += "\n\n[bold]Links:[/bold]\n" + "\n".join(
                f"  • [magenta]\\[{rich_escape(lk.kind)}][/magenta] "
                f"{rich_escape(lk.title)} -> {rich_escape(lk.url)}"
                for lk in p.links
            )
        console.print(Panel(body, title=header, border_style="dim"))


def render_notifications(
    console: Console,
    unread_count: int,
    notifications: list[Notification],
    fmt: OutputFormat,
) -> None:
    if fmt == OutputFormat.JSON:
        emit_json(
            {
                "unread_count": unread_count,
                "notifications": [n.model_dump(mode="json") for n in notifications],
            }
        )
        return
    if fmt == OutputFormat.MARKDOWN:
        lines = [f"**Notificações** (não lidas: {unread_count})", ""]
        for n in notifications:
            badge = "🔵" if not n.read else "⚪"
            lines.append(f"- {badge} `{fmt_dt(n.created_at)}` — {n.subject}")
        sys.stdout.write("\n".join(lines) + "\n")
        return

    table = Table(title=f"Notificações AVA (Não lidas: {unread_count})")
    table.add_column("Data (BRT)", no_wrap=True)
    table.add_column("Lida", justify="center", no_wrap=True)
    table.add_column("Assunto")
    for n in notifications:
        read_badge = "[dim]✓[/dim]" if n.read else "[bold yellow]NOVA[/bold yellow]"
        table.add_row(fmt_dt(n.created_at), read_badge, n.subject)
    console.print(table)


def render_conversations(
    console: Console,
    conversations: list[Conversation],
    fmt: OutputFormat,
) -> None:
    if fmt == OutputFormat.JSON:
        emit_json(conversations)
        return
    if fmt == OutputFormat.MARKDOWN:
        lines = ["| ID | Conversa | Não lidas | Última mensagem |", "| :--- | :--- | ---: | :--- |"]
        for c in conversations:
            last = c.last_message.text[:80] if c.last_message else "-"
            lines.append(f"| `{c.id}` | {c.name} | {c.unread_count} | {last} |")
        sys.stdout.write("\n".join(lines) + "\n")
        return

    table = Table(title=f"Mensagens AVA ({len(conversations)})")
    table.add_column("ID", style="cyan", no_wrap=True)
    table.add_column("Conversa")
    table.add_column("Não lidas", justify="right", no_wrap=True)
    table.add_column("Última atividade", style="dim", no_wrap=True)
    table.add_column("Prévia")
    for c in conversations:
        unread = (
            f"[bold yellow]{c.unread_count}[/bold yellow]" if c.unread_count > 0 else "[dim]0[/dim]"
        )
        dt_str = fmt_dt(c.last_message.created_at) if c.last_message else "-"
        preview = (
            (c.last_message.text[:75] + "…")
            if (c.last_message and len(c.last_message.text) > 75)
            else (c.last_message.text if c.last_message else "-")
        )
        table.add_row(str(c.id), c.name, unread, dt_str, preview)
    console.print(table)


def render_conversation_messages(
    console: Console,
    conv_id: int,
    messages: list[ConversationMessage],
    fmt: OutputFormat,
) -> None:
    if fmt == OutputFormat.JSON:
        emit_json(messages)
        return
    if fmt == OutputFormat.MARKDOWN:
        lines = [f"## Conversa `{conv_id}`", ""]
        for m in messages:
            lines.append(f"- **`{fmt_dt(m.created_at)}` {m.sender_name}:** {m.text}")
        sys.stdout.write("\n".join(lines) + "\n")
        return

    console.print(
        Panel(f"[bold]Conversa {conv_id}[/bold] ({len(messages)} mensagens)", border_style="cyan")
    )
    for m in messages:
        console.print(
            f"[dim]{fmt_dt(m.created_at)}[/dim] [bold cyan]{m.sender_name}:[/bold cyan] {m.text}"
        )


def render_page_content(
    console: Console,
    page: PageContent,
    fmt: OutputFormat,
    *,
    show_text: bool = False,
) -> None:
    if fmt == OutputFormat.JSON:
        emit_json(page)
        return
    if fmt == OutputFormat.MARKDOWN:
        lines = [f"## {page.title}", f"URL: {page.url}", ""]
        if page.videos:
            lines.append("### Vídeos")
            for v in page.videos:
                lines.append(f"- [{v.title}]({v.watch_url}) (`{v.youtube_id}`)")
            lines.append("")
        if page.resources:
            lines.append("### Recursos e Leituras")
            for r in page.resources:
                lines.append(f"- `[{r.kind}]` [{r.title}]({r.url})")
            lines.append("")
        if show_text and page.text:
            lines.append("### Conteúdo")
            lines.append(page.text)
        sys.stdout.write("\n".join(lines) + "\n")
        return

    console.print(
        Panel(
            f"[bold]{page.title}[/bold]\n[dim]cmid={page.cmid} · {page.url}[/dim]",
            border_style="cyan",
        )
    )
    if page.videos:
        vt = Table(title=f"Vídeos ({len(page.videos)})")
        vt.add_column("YouTube ID", style="cyan", no_wrap=True)
        vt.add_column("Título")
        vt.add_column("Extras", style="dim")
        for v in page.videos:
            extras = []
            if v.audiodescricao_url:
                extras.append("Audiodescrição")
            if v.slides_url:
                extras.append("Slides PDF")
            vt.add_row(v.youtube_id, v.title, ", ".join(extras) or "-")
        console.print(vt)
    if page.resources:
        rt = Table(title=f"Recursos & Leituras ({len(page.resources)})")
        rt.add_column("Tipo", style="magenta", no_wrap=True)
        rt.add_column("Título")
        rt.add_column("URL", style="dim")
        for r in page.resources:
            rt.add_row(r.kind, r.title[:70], r.url)
        console.print(rt)
    if show_text and page.text:
        console.print(Panel(page.text[:4000], title="Texto Extraído", border_style="dim"))


def render_quiz_summary(console: Console, quiz: QuizSummary, fmt: OutputFormat) -> None:
    if fmt == OutputFormat.JSON:
        emit_json(quiz)
        return
    if fmt == OutputFormat.MARKDOWN:
        lines = [
            f"## {quiz.title}",
            f"- **Nota final:** {quiz.final_grade_raw or '-'}",
            f"- **Abertura:** {quiz.opens_at_raw or '-'}",
            f"- **Fechamento:** {quiz.closes_at_raw or '-'}",
            f"- **Tentativas:** {len(quiz.attempts)} (permitidas: {quiz.attempts_allowed or '-'})",
        ]
        sys.stdout.write("\n".join(lines) + "\n")
        return

    info = (
        f"[bold]{quiz.title}[/bold]\n"
        f"Nota final: [bold green]{quiz.final_grade_raw or '-'}[/bold green]\n"
        f"Aberto: {quiz.opens_at_raw or '-'} | Fechado: {quiz.closes_at_raw or '-'}\n"
        f"Tentativas permitidas: {quiz.attempts_allowed or '-'} | "
        f"Método: {quiz.grading_method or '-'}"
    )
    console.print(Panel(info, border_style="cyan"))
    if quiz.attempts:
        t = Table(title="Tentativas")
        t.add_column("#", no_wrap=True)
        t.add_column("Situação")
        t.add_column("Iniciado")
        t.add_column("Concluído")
        t.add_column("Nota", justify="right", style="bold")
        for a in quiz.attempts:
            t.add_row(
                a.attempt_number,
                a.state,
                a.started_at_raw or "-",
                a.completed_at_raw or "-",
                a.grade_raw or "-",
            )
        console.print(t)


def render_course_materials(console: Console, mat: CourseMaterials, fmt: OutputFormat) -> None:
    if fmt == OutputFormat.JSON:
        emit_json(mat)
        return
    if fmt == OutputFormat.MARKDOWN:
        lines = [
            f"## Materiais — {mat.course.fullname}",
            (
                f"Páginas escaneadas: {mat.pages_scanned} · Vídeos: {len(mat.videos)} · "
                f"Recursos: {len(mat.resources)} · Certificados: {len(mat.certificates)}"
            ),
            "",
        ]
        if mat.videos:
            lines.append("### Vídeos")
            for v in mat.videos:
                lines.append(f"- `{v.youtube_id}` {v.title} — {v.watch_url}")
            lines.append("")
        if mat.resources:
            lines.append("### Recursos")
            for r in mat.resources:
                lines.append(f"- `[{r.kind}]` {r.title} — {r.url}")
        sys.stdout.write("\n".join(lines) + "\n")
        return

    console.print(
        Panel(
            f"[bold]{mat.course.fullname}[/bold]\n"
            f"Páginas escaneadas: [cyan]{mat.pages_scanned}[/cyan] · "
            f"Vídeos: [green]{len(mat.videos)}[/green] · "
            f"Recursos: [magenta]{len(mat.resources)}[/magenta] · "
            f"Certificados: [yellow]{len(mat.certificates)}[/yellow]",
            border_style="cyan",
        )
    )
    if mat.videos:
        vt = Table(title=f"Vídeos ({len(mat.videos)})")
        vt.add_column("ID", style="cyan", no_wrap=True)
        vt.add_column("Título")
        vt.add_column("Link", style="dim")
        for v in mat.videos:
            vt.add_row(v.youtube_id, v.title[:75], v.watch_url)
        console.print(vt)
    if mat.resources:
        rt = Table(title=f"Recursos & Leituras ({len(mat.resources)})")
        rt.add_column("Tipo", style="magenta", no_wrap=True)
        rt.add_column("Título")
        rt.add_column("URL", style="dim")
        for r in mat.resources:
            rt.add_row(r.kind, r.title[:65], r.url)
        console.print(rt)


def render_vault_diff(console: Console, diff: VaultDiffReport, fmt: OutputFormat) -> None:
    if fmt == OutputFormat.JSON:
        emit_json(diff)
        return
    missing = diff.missing_items
    present_count = len(diff.items) - len(missing)

    if fmt == OutputFormat.MARKDOWN:
        lines = [
            f"## Diff AVA vs. Vault — {diff.course.code or diff.course.id}",
            f"- Pasta local: `{diff.local_dir}`",
            f"- Sincronizados: **{present_count}** | Faltantes: **{len(missing)}**",
            "",
        ]
        for item in diff.items:
            mark = "✅" if item.present_locally else "❌"
            lines.append(f"- {mark} `[{item.kind}]` `{item.identifier}` — {item.title}")
        sys.stdout.write("\n".join(lines) + "\n")
        return

    console.print(
        Panel(
            f"[bold]{diff.course.fullname}[/bold]\n"
            f"Local: [dim]{diff.local_dir}[/dim]\n"
            f"Ingeridos: [green]{present_count}[/green] · "
            f"Faltantes: [yellow]{len(missing)}[/yellow]",
            border_style="cyan",
        )
    )
    table = Table(title="Comparação AVA vs. Vault Local")
    table.add_column("Status", justify="center", no_wrap=True)
    table.add_column("Tipo", style="magenta", no_wrap=True)
    table.add_column("ID / Arquivo", style="cyan", no_wrap=True)
    table.add_column("Título")
    for item in diff.items:
        st = "[green]✓ OK[/green]" if item.present_locally else "[bold yellow]✗ FALTA[/bold yellow]"
        table.add_row(st, item.kind, item.identifier[:40], item.title[:70])
    console.print(table)


def render_audit(console: Console, report: AuditReport, fmt: OutputFormat) -> None:
    if fmt == OutputFormat.JSON:
        emit_json(report)
        return
    if fmt == OutputFormat.MARKDOWN:
        lines = [
            f"## Auditoria AVA UNIVESP — {fmt_dt(report.audited_at)} BRT",
            f"**Estudante:** {report.user.fullname} (`{report.user.username}`)",
            "",
            "### Disciplinas Ativas",
            "",
            "| Código | Disciplina | Progresso | Pendentes |",
            "| :--- | :--- | ---: | ---: |",
        ]
        for c in report.courses:
            code = c.code or str(c.id)
            pend = len(report.pending_by_course.get(code, []))
            prog = f"{c.progress:.0f}%" if c.progress is not None else "-"
            lines.append(f"| `{code}` | {c.fullname} | {prog} | {pend} |")

        lines.extend(["", "### Prazos e Calendário", ""])
        if report.deadlines:
            for d in report.deadlines:
                tag = "🔴 ATRASADO" if d.overdue else "📅"
                lines.append(
                    f"- {tag} `{fmt_dt(d.due_at)}` — **{d.course_shortname or '-'}**: {d.name}"
                )
        else:
            lines.append("- Nenhum prazo pendente.")

        lines.extend(
            [
                "",
                (
                    f"### Inbox & Avisos (Notificações não lidas: "
                    f"{report.unread_notifications_count} · "
                    f"Conversas não lidas: {report.unread_conversations_count})"
                ),
                "",
            ]
        )
        for n in report.recent_notices[:10]:
            lines.append(f"- **[{n.course_shortname}]** {n.title} *(ID `{n.id}`)*")

        if report.certificates:
            lines.extend(["", "### Certificados Disponíveis", ""])
            for cert in report.certificates:
                lines.append(
                    f"- 🎓 **{cert.course_name}** — código `{cert.code}` "
                    f"([PDF]({cert.download_url}))"
                )

        sys.stdout.write("\n".join(lines) + "\n")
        return

    console.print(
        Panel(
            f"[bold cyan]Auditoria Acadêmica AVA UNIVESP[/bold cyan]\n"
            f"Estudante: [bold]{report.user.fullname}[/bold] ({report.user.username})\n"
            f"Data: {fmt_dt(report.audited_at)} BRT · "
            f"Notificações não lidas: [yellow]{report.unread_notifications_count}[/yellow] · "
            f"Conversas não lidas: [yellow]{report.unread_conversations_count}[/yellow]",
            border_style="cyan",
        )
    )
    render_courses(console, report.courses, OutputFormat.TABLE)
    render_deadlines(console, report.deadlines, OutputFormat.TABLE)
    if report.pending_by_course:
        pt = Table(title="Atividades Pendentes (Incompletas)")
        pt.add_column("Disciplina", style="magenta", no_wrap=True)
        pt.add_column("CMID", style="cyan", no_wrap=True)
        pt.add_column("Tipo", style="dim", no_wrap=True)
        pt.add_column("Atividade")
        for code, acts in report.pending_by_course.items():
            for a in acts:
                pt.add_row(code, str(a.id), a.module, a.name)
        console.print(pt)
    if report.certificates:
        ct = Table(title="Certificados Disponíveis")
        ct.add_column("Disciplina")
        ct.add_column("Código", style="green", no_wrap=True)
        ct.add_column("Download URL", style="dim")
        for cert in report.certificates:
            ct.add_row(cert.course_name, cert.code, cert.download_url)
        console.print(ct)
    render_notices(console, report.recent_notices[:10], OutputFormat.TABLE)

"""Local SQLite TTL cache management commands."""

from __future__ import annotations

import typer
from rich.table import Table

from univesp_cli.cli.context import get_state
from univesp_cli.cli.formatting import emit_json
from univesp_cli.models import OutputFormat
from univesp_cli.services.cache import LocalCache

cache_app = typer.Typer(
    name="cache",
    help="Inspect or clear the local SQLite TTL cache.",
    no_args_is_help=True,
)


@cache_app.command("status")
def cache_status_cmd(ctx: typer.Context) -> None:
    """Show cache path, size, active/expired entry counts, and namespace breakdown."""
    state = get_state(ctx)
    cache = LocalCache(state.settings.cache_db_file, enabled=True)
    st = cache.stats()

    if state.output_format == OutputFormat.JSON:
        emit_json(
            {
                "path": str(st.path),
                "exists": st.exists,
                "size_bytes": st.size_bytes,
                "total_entries": st.total_entries,
                "active_entries": st.active_entries,
                "expired_entries": st.expired_entries,
                "by_namespace": st.by_namespace,
            }
        )
        return

    table = Table(title="UNIVESP Local Cache", show_header=False, box=None)
    table.add_column("Metric", style="bold cyan")
    table.add_column("Value")
    table.add_row("Database", str(st.path))
    table.add_row("Size", f"{st.size_bytes / 1024:.1f} KB")
    table.add_row("Active Entries", str(st.active_entries))
    table.add_row("Expired Entries", str(st.expired_entries))
    if st.by_namespace:
        ns_str = ", ".join(f"{k}={v}" for k, v in sorted(st.by_namespace.items()))
        table.add_row("Namespaces", ns_str)
    state.out_console.print(table)


@cache_app.command("clear")
def cache_clear_cmd(
    ctx: typer.Context,
    namespace: str | None = typer.Option(
        None,
        "--namespace",
        "-n",
        help="Optional namespace to clear (e.g. courses, course_state, grades_overview).",
    ),
) -> None:
    """Clear all cached entries or a specific namespace."""
    state = get_state(ctx)
    cache = LocalCache(state.settings.cache_db_file, enabled=True)
    deleted = cache.clear(namespace=namespace)

    if state.output_format == OutputFormat.JSON:
        emit_json({"cleared": True, "namespace": namespace, "deleted_entries": deleted})
        return

    scope = f"namespace '{namespace}'" if namespace else "all namespaces"
    state.out_console.print(f"[green]✓ Cleared {deleted} cached entries ({scope}).[/green]")

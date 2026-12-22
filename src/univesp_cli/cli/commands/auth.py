"""Authentication commands: login, status, logout."""

from __future__ import annotations

import time

import typer
from rich.table import Table

from univesp_cli.cli.context import emit_error, get_state
from univesp_cli.cli.formatting import emit_json
from univesp_cli.exceptions import UnivespError
from univesp_cli.models import OutputFormat
from univesp_cli.security.credentials import CredentialStore
from univesp_cli.transport.auth import AvaTransport, detect_auth_route

auth_app = typer.Typer(
    name="auth",
    help="Manage encrypted AVA UNIVESP authentication sessions and keyring credentials.",
    no_args_is_help=True,
)


@auth_app.command("login")
def login_cmd(
    ctx: typer.Context,
    username: str | None = typer.Option(
        None,
        "--username",
        "-u",
        help="UNIVESP email (@aluno.univesp.br or external) or CPF. Defaults to $UNIVESP_USERNAME.",
    ),
    password_stdin: bool = typer.Option(
        False,
        "--password-stdin",
        help="Read password securely from stdin (never pass passwords as CLI flags).",
    ),
    save_keyring: bool = typer.Option(
        False,
        "--save-keyring",
        help="Store credentials in the OS Keyring (Keychain / Secret Service) if available.",
    ),
) -> None:
    """Authenticate against AVA UNIVESP and persist an encrypted session cache."""
    state = get_state(ctx)
    cred_store = CredentialStore()
    transport = AvaTransport(
        state.settings,
        credential_store=cred_store,
        redacting_filter=state.redacting_filter,
    )
    try:
        creds = cred_store.resolve(
            username=username,
            password_stdin=password_stdin,
            interactive=True,
        )
        route = detect_auth_route(creds.username)
        session = transport.login(credentials=creds, persist=True)
        saved_kr = False
        if save_keyring:
            saved_kr = cred_store.save_to_keyring(creds.username, creds.password.get_secret_value())
    except UnivespError as exc:
        emit_error(state, exc)
        raise typer.Exit(code=int(exc.exit_code)) from None
    finally:
        transport.close()

    payload = {
        "authenticated": True,
        "userid": session.userid,
        "username": session.username,
        "route": route.value,
        "credential_source": creds.source,
        "session_file": str(state.settings.session_file),
        "expires_in_seconds": max(0, int(session.expires_at - time.time())),
        "saved_to_keyring": saved_kr,
    }
    if state.output_format == OutputFormat.JSON:
        emit_json(payload)
        return

    state.out_console.print(
        f"[bold green]✓ Logged in to AVA UNIVESP[/bold green] as [cyan]{session.username}[/cyan] "
        f"(userid={session.userid}, route={route.value})."
    )
    state.out_console.print(f"[dim]Encrypted session cached at {state.settings.session_file}[/dim]")
    if save_keyring and not saved_kr:
        state.err_console.print(
            "[yellow]Note:[/yellow] OS Keyring backend not available here; "
            "session remains encrypted on disk."
        )


@auth_app.command("status")
def status_cmd(
    ctx: typer.Context,
    check: bool = typer.Option(
        False,
        "--check",
        help="Probe ava.univesp.br live to confirm the cached session is still accepted.",
    ),
) -> None:
    """Inspect cached session state, expiration, and keyring availability."""
    state = get_state(ctx)
    cred_store = CredentialStore()
    transport = AvaTransport(
        state.settings,
        credential_store=cred_store,
        redacting_filter=state.redacting_filter,
    )
    try:
        cached = transport.load_cached_session()
        live_ok: bool | None = None
        if check:
            live_ok = transport.check_session_live() if cached is not None else False
    finally:
        transport.close()

    ttl_remaining = max(0, int(cached.expires_at - time.time())) if cached else 0
    payload = {
        "has_cached_session": cached is not None,
        "userid": cached.userid if cached else None,
        "username": cached.username if cached else None,
        "ttl_remaining_seconds": ttl_remaining,
        "live_valid": live_ok,
        "keyring_available": cred_store.keyring_available(),
        "session_file": str(state.settings.session_file),
    }

    if state.output_format == OutputFormat.JSON:
        emit_json(payload)
        return

    table = Table(title="UNIVESP Auth Status", show_header=False, box=None)
    table.add_column("Key", style="bold cyan")
    table.add_column("Value")
    table.add_row("Cached Session", "[green]Active[/green]" if cached else "[yellow]None[/yellow]")
    if cached:
        table.add_row("Username", cached.username)
        table.add_row("User ID", str(cached.userid))
        table.add_row("TTL Remaining", f"{ttl_remaining // 3600}h {(ttl_remaining % 3600) // 60}m")
    if live_ok is not None:
        table.add_row(
            "Live AVA Check", "[green]Valid[/green]" if live_ok else "[red]Expired/Invalid[/red]"
        )
    table.add_row(
        "OS Keyring",
        "Available" if cred_store.keyring_available() else "Unavailable (using 0600 keyfile)",
    )
    table.add_row("Session File", str(state.settings.session_file))
    state.out_console.print(table)


@auth_app.command("logout")
def logout_cmd(
    ctx: typer.Context,
    clear_keyring: bool = typer.Option(
        False,
        "--clear-keyring",
        help="Also delete stored UNIVESP credentials from the OS Keyring.",
    ),
) -> None:
    """Log out of AVA UNIVESP and securely delete cached session & encryption key."""
    state = get_state(ctx)
    transport = AvaTransport(state.settings, redacting_filter=state.redacting_filter)
    try:
        transport.load_cached_session()
        transport.logout(clear_keyring=clear_keyring)
    finally:
        transport.close()

    if state.output_format == OutputFormat.JSON:
        emit_json({"logged_out": True, "cleared_keyring": clear_keyring})
        return

    state.out_console.print("[green]✓ Logged out and wiped encrypted session state.[/green]")

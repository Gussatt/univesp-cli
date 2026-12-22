"""Inbox commands: notifications and direct/group messages."""

from __future__ import annotations

import typer

from univesp_cli.cli.context import get_state, open_ava
from univesp_cli.cli.formatting import (
    render_conversation_messages,
    render_conversations,
    render_notifications,
)

inbox_app = typer.Typer(
    name="inbox",
    help="Inspect AVA UNIVESP notifications and Moodle conversations.",
    no_args_is_help=True,
)


@inbox_app.command("notifications")
def notifications_cmd(
    ctx: typer.Context,
    limit: int = typer.Option(30, "--limit", "-n", help="Maximum notifications to fetch."),
    unread: bool = typer.Option(False, "--unread", help="Show only unread notifications."),
) -> None:
    """List AVA popup notifications."""
    state = get_state(ctx)
    with open_ava(state) as ava:
        unread_count, items = ava.get_notifications(
            limit=limit,
            unread_only=unread,
            use_cache=state.use_cache,
        )
    render_notifications(state.out_console, unread_count, items, state.output_format)


@inbox_app.command("messages")
def messages_cmd(
    ctx: typer.Context,
    limit: int = typer.Option(20, "--limit", "-n", help="Maximum conversations or messages."),
    unread: bool = typer.Option(False, "--unread", help="Show only unread conversations."),
    read: int | None = typer.Option(
        None,
        "--read",
        "-r",
        help="Read full message history for a specific conversation ID.",
    ),
) -> None:
    """List AVA conversations or read messages inside a conversation thread."""
    state = get_state(ctx)
    with open_ava(state) as ava:
        if read is not None:
            msgs = ava.get_conversation_messages(read, limit=limit)
            render_conversation_messages(state.out_console, read, msgs, state.output_format)
        else:
            convs = ava.get_conversations(
                limit=limit,
                unread_only=unread,
                use_cache=state.use_cache,
            )
            render_conversations(state.out_console, convs, state.output_format)

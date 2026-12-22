"""Parsers for Moodle AJAX timeline, calendar, notifications, messages, and user profiles."""

from __future__ import annotations

from typing import Any

from univesp_cli.models import (
    Conversation,
    ConversationMember,
    ConversationMessage,
    Deadline,
    Notification,
    UserProfile,
)
from univesp_cli.parsers.html_utils import normalize_ws, strip_html_to_text, ts_to_datetime


def parse_user_profile(raw_users: list[dict[str, Any]]) -> UserProfile | None:
    """Parse `core_user_get_users_by_field` payload into a UserProfile."""
    if not raw_users:
        return None
    u = raw_users[0]
    uid = int(u["id"])
    return UserProfile(
        id=uid,
        username=str(u.get("username") or ""),
        fullname=normalize_ws(str(u.get("fullname") or "")),
        firstname=normalize_ws(str(u.get("firstname") or "")),
        lastname=normalize_ws(str(u.get("lastname") or "")),
        email=str(u.get("email") or ""),
        city=str(u.get("city") or "") or None,
        country=str(u.get("country") or "") or None,
        profile_url=f"https://ava.univesp.br/user/profile.php?id={uid}",
    )


def parse_timeline_events(data: dict[str, Any]) -> list[Deadline]:
    """Parse `core_calendar_get_action_events_by_timesort` payload."""
    deadlines: list[Deadline] = []
    for ev in data.get("events") or []:
        course_info = ev.get("course") or {}
        action = ev.get("action") or {}
        deadlines.append(
            Deadline(
                id=int(ev.get("id") or 0),
                name=normalize_ws(str(ev.get("name") or "")),
                course_id=int(course_info["id"]) if course_info.get("id") else None,
                course_shortname=str(course_info.get("shortname") or "") or None,
                course_fullname=normalize_ws(str(course_info.get("fullname") or "")) or None,
                module_name=str(ev.get("modulename") or "") or None,
                event_type=str(ev.get("eventtype") or ""),
                due_at=ts_to_datetime(ev.get("timesort") or ev.get("timestart")),
                overdue=bool(ev.get("overdue", False)),
                actionable=bool(action.get("actionable", True)),
                url=str(ev.get("url") or action.get("url") or "") or None,
                source="timeline",
            )
        )
    return deadlines


def parse_calendar_events(data: dict[str, Any]) -> list[Deadline]:
    """Parse `core_calendar_get_calendar_upcoming_view` or monthly view events."""
    raw_events: list[dict[str, Any]] = []
    if isinstance(data.get("events"), list):
        raw_events.extend(data["events"])
    elif isinstance(data.get("weeks"), list):
        for week in data["weeks"]:
            for day in week.get("days") or []:
                for ev in day.get("events") or []:
                    raw_events.append(ev)

    deadlines: list[Deadline] = []
    seen: set[int] = set()
    for ev in raw_events:
        eid = int(ev.get("id") or 0)
        if eid and eid in seen:
            continue
        seen.add(eid)
        course_info = ev.get("course") or {}
        deadlines.append(
            Deadline(
                id=eid,
                name=normalize_ws(str(ev.get("name") or "")),
                course_id=int(course_info["id"]) if course_info.get("id") else None,
                course_shortname=str(course_info.get("shortname") or "") or None,
                course_fullname=normalize_ws(str(course_info.get("fullname") or "")) or None,
                module_name=str(ev.get("modulename") or "") or None,
                event_type=str(ev.get("eventtype") or ""),
                due_at=ts_to_datetime(ev.get("timestart") or ev.get("timesort")),
                overdue=bool(ev.get("overdue", False)),
                actionable=True,
                url=str(ev.get("url") or "") or None,
                source="calendar",
            )
        )
    return deadlines


def parse_notifications(data: dict[str, Any]) -> tuple[int, list[Notification]]:
    """Parse `message_popup_get_popup_notifications` into (unread_count, notifications)."""
    unread_count = int(data.get("unreadcount") or 0)
    items: list[Notification] = []
    for n in data.get("notifications") or []:
        raw_text = str(n.get("text") or n.get("smallmessage") or "")
        items.append(
            Notification(
                id=int(n.get("id") or 0),
                subject=normalize_ws(str(n.get("subject") or "")),
                text=strip_html_to_text(raw_text),
                component=str(n.get("component") or ""),
                event_type=str(n.get("eventtype") or ""),
                read=bool(n.get("read", False)),
                created_at=ts_to_datetime(n.get("timecreated")),
                context_url=str(n.get("contexturl") or "") or None,
            )
        )
    return unread_count, items


def parse_conversations(data: dict[str, Any]) -> list[Conversation]:
    """Parse `core_message_get_conversations` into Conversation models."""
    convs: list[Conversation] = []
    for c in data.get("conversations") or []:
        members = [
            ConversationMember(
                id=int(m.get("id") or 0),
                fullname=normalize_ws(str(m.get("fullname") or "")),
            )
            for m in (c.get("members") or [])
        ]
        member_names = {m.id: m.fullname for m in members}
        name = normalize_ws(str(c.get("name") or "")) or ", ".join(m.fullname for m in members)

        last_msg: ConversationMessage | None = None
        raw_msgs = c.get("messages") or []
        if raw_msgs:
            m0 = raw_msgs[0]
            sid = int(m0.get("useridfrom") or 0)
            last_msg = ConversationMessage(
                id=int(m0.get("id") or 0),
                sender_id=sid,
                sender_name=member_names.get(sid, ""),
                text=strip_html_to_text(str(m0.get("text") or "")),
                created_at=ts_to_datetime(m0.get("timecreated")),
            )

        unread_val = c.get("unreadcount")
        unread_count = int(unread_val) if unread_val is not None else 0
        convs.append(
            Conversation(
                id=int(c.get("id") or 0),
                name=name,
                is_group=int(c.get("type") or 1) == 2,
                unread_count=unread_count,
                is_read=bool(c.get("isread", unread_count == 0)),
                members=members,
                last_message=last_msg,
            )
        )
    return convs


def parse_conversation_messages(data: dict[str, Any]) -> list[ConversationMessage]:
    """Parse `core_message_get_conversation_messages` into ordered ConversationMessage list."""
    members = {
        int(m.get("id") or 0): normalize_ws(str(m.get("fullname") or ""))
        for m in (data.get("members") or [])
    }
    messages: list[ConversationMessage] = []
    for m in data.get("messages") or []:
        sid = int(m.get("useridfrom") or 0)
        messages.append(
            ConversationMessage(
                id=int(m.get("id") or 0),
                sender_id=sid,
                sender_name=members.get(sid, str(sid)),
                text=strip_html_to_text(str(m.get("text") or "")),
                created_at=ts_to_datetime(m.get("timecreated")),
            )
        )
    messages.sort(key=lambda msg: msg.created_at.timestamp() if msg.created_at else 0.0)
    return messages

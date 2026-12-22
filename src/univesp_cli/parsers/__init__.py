"""Moodle AJAX JSON and HTML DOM parsers."""

from __future__ import annotations

from univesp_cli.parsers.course_state import parse_course_list, parse_course_state
from univesp_cli.parsers.events_and_inbox import (
    parse_calendar_events,
    parse_conversation_messages,
    parse_conversations,
    parse_notifications,
    parse_timeline_events,
    parse_user_profile,
)
from univesp_cli.parsers.forums import parse_forum_discussions, parse_forum_thread
from univesp_cli.parsers.grades import parse_course_grades, parse_grades_overview
from univesp_cli.parsers.page_content import (
    parse_certificate_info,
    parse_page_content,
    parse_quiz_summary,
)

__all__ = [
    "parse_calendar_events",
    "parse_certificate_info",
    "parse_conversation_messages",
    "parse_conversations",
    "parse_course_grades",
    "parse_course_list",
    "parse_course_state",
    "parse_forum_discussions",
    "parse_forum_thread",
    "parse_grades_overview",
    "parse_notifications",
    "parse_page_content",
    "parse_quiz_summary",
    "parse_timeline_events",
    "parse_user_profile",
]

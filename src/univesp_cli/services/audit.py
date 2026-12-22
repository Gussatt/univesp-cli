"""Unified daily academic audit engine aggregating AVA UNIVESP state."""

from __future__ import annotations

from datetime import datetime

from univesp_cli.config import BRT_TZ
from univesp_cli.models import (
    Activity,
    AuditReport,
    CertificateInfo,
    CourseClassification,
)
from univesp_cli.services.ava import AvaService


class AuditService:
    """Aggregates enrolled courses, deadlines, pending items, notices, inbox, grades, and certs."""

    def __init__(self, ava: AvaService) -> None:
        self.ava = ava

    def run(
        self,
        *,
        include_hidden: bool = False,
        days_back: int = 60,
        days_ahead: int = 120,
        use_cache: bool = True,
    ) -> AuditReport:
        """Execute a complete read-only academic audit across AVA UNIVESP."""
        user = self.ava.get_profile(use_cache=use_cache)
        classification = (
            CourseClassification.ALL_INCLUDING_HIDDEN
            if include_hidden
            else CourseClassification.ALL
        )
        courses = self.ava.list_courses(classification=classification, use_cache=use_cache)
        deadlines = self.ava.get_deadlines(
            days_back=days_back,
            days_ahead=days_ahead,
            include_calendar=True,
            use_cache=use_cache,
        )
        unread_notifs, recent_notifs = self.ava.get_notifications(limit=15, use_cache=use_cache)
        conversations = self.ava.get_conversations(limit=10, use_cache=use_cache)
        unread_convs = sum(1 for c in conversations if c.unread_count > 0 or not c.is_read)
        grade_overview = self.ava.get_grades_overview(use_cache=use_cache)

        pending_by_course: dict[str, list[Activity]] = {}
        certificates: list[CertificateInfo] = []
        for course in courses:
            key = course.code or str(course.id)
            structure = self.ava.get_course_structure(str(course.id), use_cache=use_cache)
            pending = structure.pending_activities
            if pending:
                pending_by_course[key] = pending
            certs = self.ava.get_certificates(str(course.id), use_cache=use_cache)
            certificates.extend(certs)

        recent_notices = self.ava.get_notices(limit_per_course=5, use_cache=use_cache)

        return AuditReport(
            audited_at=datetime.now(tz=BRT_TZ),
            user=user,
            courses=courses,
            deadlines=deadlines,
            pending_by_course=pending_by_course,
            unread_notifications_count=unread_notifs,
            recent_notifications=recent_notifs,
            unread_conversations_count=unread_convs,
            conversations=conversations,
            recent_notices=recent_notices,
            grade_overview=grade_overview,
            certificates=certificates,
        )

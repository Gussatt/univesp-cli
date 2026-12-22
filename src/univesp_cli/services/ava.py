"""High-level typed AVA UNIVESP service facade with smart course resolution and vault diffing."""

from __future__ import annotations

import json
import re
import time
from pathlib import Path

from pydantic import TypeAdapter

from univesp_cli.config import Settings
from univesp_cli.exceptions import AmbiguousMatchError, MoodleApiError, NotFoundError
from univesp_cli.models import (
    CertificateInfo,
    Conversation,
    ConversationMessage,
    Course,
    CourseClassification,
    CourseGradeOverview,
    CourseGradeReport,
    CourseMaterials,
    CourseStructure,
    Deadline,
    ForumDiscussion,
    ForumThread,
    Notification,
    PageContent,
    QuizSummary,
    ResourceRef,
    UserProfile,
    VaultDiffItem,
    VaultDiffReport,
    VideoRef,
)
from univesp_cli.parsers import (
    parse_calendar_events,
    parse_certificate_info,
    parse_conversation_messages,
    parse_conversations,
    parse_course_grades,
    parse_course_list,
    parse_course_state,
    parse_forum_discussions,
    parse_forum_thread,
    parse_grades_overview,
    parse_notifications,
    parse_page_content,
    parse_quiz_summary,
    parse_timeline_events,
    parse_user_profile,
)
from univesp_cli.parsers.html_utils import fold_accents
from univesp_cli.services.cache import LocalCache
from univesp_cli.transport.auth import AvaTransport

_NOTICE_FORUM_RE = re.compile(r"aviso|not[ií]cia|comunicado|news", re.IGNORECASE)
_COURSE_LIST_ADAPTER = TypeAdapter(list[Course])
_DEADLINE_LIST_ADAPTER = TypeAdapter(list[Deadline])
_GRADE_OVERVIEW_ADAPTER = TypeAdapter(list[CourseGradeOverview])
_DISCUSSION_LIST_ADAPTER = TypeAdapter(list[ForumDiscussion])
_CONVERSATION_LIST_ADAPTER = TypeAdapter(list[Conversation])


class AvaService:
    """Orchestrates AVA Moodle AJAX API calls, HTML parsing, and read-through caching."""

    def __init__(
        self,
        transport: AvaTransport,
        *,
        cache: LocalCache | None = None,
    ) -> None:
        self.transport = transport
        self.settings: Settings = transport.settings
        self.cache = cache or LocalCache(
            self.settings.cache_db_file,
            enabled=self.settings.use_cache,
        )

    def _ttl(self, namespace: str) -> int:
        return self.settings.cache_ttls.get(namespace, 300)

    # ── Profile ──────────────────────────────────────────────────────────

    def get_profile(self, *, use_cache: bool = True) -> UserProfile:
        session = self.transport.ensure_authenticated()
        cache_key = f"user:{session.userid}"
        if use_cache:
            cached = self.cache.get(cache_key)
            if cached:
                return UserProfile.model_validate_json(cached)

        raw = self.transport.ajax(
            "core_user_get_users_by_field",
            {"field": "id", "values": [str(session.userid)]},
        )
        profile = parse_user_profile(raw if isinstance(raw, list) else [])
        if profile is None:
            raise NotFoundError(f"User profile not found for userid={session.userid}")
        self.cache.set(cache_key, "user", profile.model_dump_json(), self._ttl("user"))
        return profile

    # ── Courses ──────────────────────────────────────────────────────────

    def list_courses(
        self,
        classification: CourseClassification = CourseClassification.ALL,
        *,
        use_cache: bool = True,
    ) -> list[Course]:
        session = self.transport.ensure_authenticated()
        cache_key = f"courses:{session.userid}:{classification.value}"
        if use_cache:
            cached = self.cache.get(cache_key)
            if cached:
                return _COURSE_LIST_ADAPTER.validate_json(cached)

        data = self.transport.ajax(
            "core_course_get_enrolled_courses_by_timeline_classification",
            {
                "offset": 0,
                "limit": 100,
                "classification": classification.value,
                "sort": "fullname",
            },
        )
        raw_courses = data.get("courses", []) if isinstance(data, dict) else []
        courses = parse_course_list(raw_courses)
        self.cache.set(
            cache_key,
            "courses",
            _COURSE_LIST_ADAPTER.dump_json(courses).decode("utf-8"),
            self._ttl("courses"),
        )
        return courses

    def search_courses(self, query: str) -> list[Course]:
        """Search AVA courses globally using Moodle's search endpoint."""
        data = self.transport.ajax(
            "core_course_search_courses",
            {"criterianame": "search", "criteriavalue": query.strip()},
        )
        raw_courses = data.get("courses", []) if isinstance(data, dict) else []
        return parse_course_list(raw_courses)

    def resolve_course(
        self,
        query: str,
        *,
        include_hidden: bool = True,
        use_cache: bool = True,
    ) -> Course:
        """Resolve a course by numeric ID, discipline code (e.g. DPA005), or fuzzy name."""
        classification = (
            CourseClassification.ALL_INCLUDING_HIDDEN
            if include_hidden
            else CourseClassification.ALL
        )
        courses = self.list_courses(classification=classification, use_cache=use_cache)
        q = query.strip()
        if not q:
            raise NotFoundError("Course identifier cannot be empty.")

        # 1. Exact numeric ID
        if q.isdigit():
            qid = int(q)
            for c in courses:
                if c.id == qid:
                    return c

        # 2. Exact course code (case-insensitive)
        q_upper = q.upper()
        code_matches = [c for c in courses if c.code and c.code.upper() == q_upper]
        if len(code_matches) == 1:
            return code_matches[0]
        if len(code_matches) > 1:
            raise AmbiguousMatchError(
                f"Course code '{query}' matched multiple courses.",
                candidates=[f"[{c.id}] {c.shortname} — {c.fullname}" for c in code_matches],
                hint="Specify the numeric course ID to disambiguate.",
            )

        # 3. Exact shortname match
        q_fold = fold_accents(q)
        for c in courses:
            if fold_accents(c.shortname) == q_fold:
                return c

        # 4. Accent-insensitive substring match
        sub_matches = [
            c
            for c in courses
            if q_fold in fold_accents(c.fullname) or q_fold in fold_accents(c.shortname)
        ]
        if len(sub_matches) == 1:
            return sub_matches[0]
        if len(sub_matches) > 1:
            raise AmbiguousMatchError(
                f"Course query '{query}' matched {len(sub_matches)} courses.",
                candidates=[
                    f"[{c.id}] {c.code or c.shortname} — {c.fullname}" for c in sub_matches
                ],
                hint="Use a more specific course code (e.g. DPA005) or numeric course ID.",
            )

        available = ", ".join(f"{c.code or c.id} ({c.id})" for c in courses)
        raise NotFoundError(
            f"No enrolled course matched '{query}'.",
            hint=f"Enrolled courses: {available}"
            if available
            else "Run `univesp courses list --all`.",
        )

    def get_course_structure(
        self,
        course_query: str,
        *,
        use_cache: bool = True,
    ) -> CourseStructure:
        """Fetch full hierarchical sections + activities + completion state for a course."""
        course = self.resolve_course(course_query, use_cache=use_cache)
        cache_key = f"course_state:{course.id}"
        if use_cache:
            cached = self.cache.get(cache_key)
            if cached:
                return CourseStructure.model_validate_json(cached)

        raw_state = self.transport.ajax("core_courseformat_get_state", {"courseid": course.id})
        structure = parse_course_state(course, raw_state)
        self.cache.set(
            cache_key,
            "course_state",
            structure.model_dump_json(),
            self._ttl("course_state"),
        )
        return structure

    # ── Pages, Quizzes, Certificates, Materials ──────────────────────────

    def get_page(
        self,
        cmid: int,
        *,
        course_id: int | None = None,
        use_cache: bool = True,
    ) -> PageContent:
        """Fetch and extract videos, PDFs, slides, REAs, and prose from a Moodle Page."""
        cache_key = f"page:{cmid}"
        if use_cache:
            cached = self.cache.get(cache_key)
            if cached:
                return PageContent.model_validate_json(cached)

        url = f"{self.settings.base_url}/mod/page/view.php?id={cmid}"
        final_url, html_text = self.transport.get_html(url)
        page = parse_page_content(cmid, final_url, html_text, course_id=course_id)
        self.cache.set(cache_key, "page_content", page.model_dump_json(), self._ttl("page_content"))
        return page

    def get_quiz(self, cmid: int, *, use_cache: bool = True) -> QuizSummary:
        """Fetch quiz metadata, open/close dates, final grade, and attempt history."""
        cache_key = f"quiz:{cmid}"
        if use_cache:
            cached = self.cache.get(cache_key)
            if cached:
                return QuizSummary.model_validate_json(cached)

        url = f"{self.settings.base_url}/mod/quiz/view.php?id={cmid}"
        final_url, html_text = self.transport.get_html(url)
        summary = parse_quiz_summary(cmid, final_url, html_text)
        self.cache.set(cache_key, "quiz", summary.model_dump_json(), self._ttl("quiz"))
        return summary

    def get_certificates(
        self,
        course_query: str,
        *,
        use_cache: bool = True,
    ) -> list[CertificateInfo]:
        """Discover downloadable certificates for a course."""
        structure = self.get_course_structure(course_query, use_cache=use_cache)
        certs: list[CertificateInfo] = []
        for sec in structure.sections:
            for act in sec.activities:
                if act.module != "coursecertificate" or not act.url:
                    continue
                cache_key = f"cert:{act.id}"
                if use_cache:
                    cached = self.cache.get(cache_key)
                    if cached:
                        certs.append(CertificateInfo.model_validate_json(cached))
                        continue
                final_url, html_text = self.transport.get_html(act.url)
                cert = parse_certificate_info(structure.course, act.id, final_url, html_text)
                if cert is not None:
                    self.cache.set(
                        cache_key,
                        "certificate",
                        cert.model_dump_json(),
                        self._ttl("certificate"),
                    )
                    certs.append(cert)
        return certs

    def get_course_materials(
        self,
        course_query: str,
        *,
        section_filter: str | None = None,
        use_cache: bool = True,
    ) -> CourseMaterials:
        """Scan visible Page modules to aggregate YouTube videos, slides, PDFs, REAs, and certs."""
        import logging

        logger = logging.getLogger(__name__)
        structure = self.get_course_structure(course_query, use_cache=use_cache)
        videos: list[VideoRef] = []
        resources: list[ResourceRef] = []
        seen_yt: set[str] = set()
        seen_res: set[str] = set()
        pages_scanned = 0
        sec_fold = fold_accents(section_filter) if section_filter else None

        for sec in structure.sections:
            if sec_fold and sec_fold not in fold_accents(sec.title):
                # Also match activity name (e.g. DPA005 nests S1..S8 under "Semanas")
                matching_acts = [a for a in sec.activities if sec_fold in fold_accents(a.name)]
            else:
                matching_acts = sec.activities

            for act in matching_acts:
                if not act.user_visible or act.module != "page":
                    continue
                try:
                    page = self.get_page(act.id, course_id=structure.course.id, use_cache=use_cache)
                except Exception as exc:
                    logger.debug("Skipping unreadable page cmid=%d: %s", act.id, exc)
                    continue
                pages_scanned += 1
                for v in page.videos:
                    if v.youtube_id not in seen_yt:
                        seen_yt.add(v.youtube_id)
                        videos.append(v)
                for r in page.resources:
                    if r.url not in seen_res:
                        seen_res.add(r.url)
                        resources.append(r)

        certs = self.get_certificates(str(structure.course.id), use_cache=use_cache)
        return CourseMaterials(
            course=structure.course,
            pages_scanned=pages_scanned,
            videos=videos,
            resources=resources,
            certificates=certs,
        )

    # ── Deadlines & Calendar ─────────────────────────────────────────────

    def get_deadlines(
        self,
        *,
        days_back: int = 60,
        days_ahead: int = 120,
        include_calendar: bool = True,
        use_cache: bool = True,
    ) -> list[Deadline]:
        """Fetch overdue & upcoming timeline action events merged with upcoming calendar events."""
        session = self.transport.ensure_authenticated()
        cache_key = f"deadlines:{session.userid}:{days_back}:{days_ahead}:{int(include_calendar)}"
        if use_cache:
            cached = self.cache.get(cache_key)
            if cached:
                return _DEADLINE_LIST_ADAPTER.validate_json(cached)

        now_ts = int(time.time())
        tl_data = self.transport.ajax(
            "core_calendar_get_action_events_by_timesort",
            {
                "limitnum": 50,
                "timesortfrom": now_ts - days_back * 86400,
                "timesortto": now_ts + days_ahead * 86400,
                "limittononsuspendedevents": True,
            },
        )
        events = parse_timeline_events(tl_data if isinstance(tl_data, dict) else {})
        seen_ids = {e.id for e in events if e.id}

        if include_calendar:
            cal_data = self.transport.ajax("core_calendar_get_calendar_upcoming_view", {})
            for ev in parse_calendar_events(cal_data if isinstance(cal_data, dict) else {}):
                if not ev.id or ev.id not in seen_ids:
                    events.append(ev)
                    if ev.id:
                        seen_ids.add(ev.id)

        events.sort(key=lambda d: d.due_at.timestamp() if d.due_at else float("inf"))
        self.cache.set(
            cache_key,
            "deadlines",
            _DEADLINE_LIST_ADAPTER.dump_json(events).decode("utf-8"),
            self._ttl("deadlines"),
        )
        return events

    def get_calendar_month(self, year: int, month: int) -> list[Deadline]:
        """Fetch all Moodle calendar events for a specific year/month."""
        data = self.transport.ajax(
            "core_calendar_get_calendar_monthly_view",
            {"year": year, "month": month},
        )
        events = parse_calendar_events(data if isinstance(data, dict) else {})
        events.sort(key=lambda d: d.due_at.timestamp() if d.due_at else float("inf"))
        return events

    # ── Grades ───────────────────────────────────────────────────────────

    def get_grades_overview(self, *, use_cache: bool = True) -> list[CourseGradeOverview]:
        """Fetch overview grades across all courses."""
        session = self.transport.ensure_authenticated()
        cache_key = f"grades_overview:{session.userid}"
        if use_cache:
            cached = self.cache.get(cache_key)
            if cached:
                return _GRADE_OVERVIEW_ADAPTER.validate_json(cached)

        _, html_text = self.transport.get_html("/grade/report/overview/index.php")
        overview = parse_grades_overview(html_text)
        self.cache.set(
            cache_key,
            "grades_overview",
            _GRADE_OVERVIEW_ADAPTER.dump_json(overview).decode("utf-8"),
            self._ttl("grades_overview"),
        )
        return overview

    def get_course_grades(
        self,
        course_query: str,
        *,
        use_cache: bool = True,
    ) -> CourseGradeReport:
        """Fetch detailed per-item grade report for a specific course."""
        course = self.resolve_course(course_query, use_cache=use_cache)
        cache_key = f"course_grades:{course.id}"
        if use_cache:
            cached = self.cache.get(cache_key)
            if cached:
                return CourseGradeReport.model_validate_json(cached)

        _, html_text = self.transport.get_html(f"/grade/report/user/index.php?id={course.id}")
        report = parse_course_grades(course, html_text)
        self.cache.set(
            cache_key,
            "course_grades",
            report.model_dump_json(),
            self._ttl("course_grades"),
        )
        return report

    # ── Forums & Notices (Avisos) ────────────────────────────────────────

    def get_notices(
        self,
        course_query: str | None = None,
        *,
        limit_per_course: int = 10,
        use_cache: bool = True,
    ) -> list[ForumDiscussion]:
        """Fetch announcements (Avisos) from one course or all active enrolled courses."""
        if course_query:
            courses = [self.resolve_course(course_query, use_cache=use_cache)]
        else:
            courses = self.list_courses(
                classification=CourseClassification.ALL,
                use_cache=use_cache,
            )

        all_notices: list[ForumDiscussion] = []
        for course in courses:
            structure = self.get_course_structure(str(course.id), use_cache=use_cache)
            notice_forums = [
                act
                for sec in structure.sections
                for act in sec.activities
                if act.module == "forum" and act.url and _NOTICE_FORUM_RE.search(act.name)
            ]
            for forum_act in notice_forums:
                cache_key = f"forum:{forum_act.id}"
                discussions: list[ForumDiscussion]
                cached = self.cache.get(cache_key) if use_cache else None
                if cached:
                    discussions = _DISCUSSION_LIST_ADAPTER.validate_json(cached)
                else:
                    _, f_html = self.transport.get_html(forum_act.url or "")
                    discussions = parse_forum_discussions(
                        f_html,
                        forum_id=forum_act.id,
                        forum_name=forum_act.name,
                        course_id=course.id,
                        course_shortname=course.code or course.shortname,
                    )
                    self.cache.set(
                        cache_key,
                        "forum_discussions",
                        _DISCUSSION_LIST_ADAPTER.dump_json(discussions).decode("utf-8"),
                        self._ttl("forum_discussions"),
                    )
                all_notices.extend(discussions[:limit_per_course])

        return all_notices

    def read_discussion(self, discussion_id: int, *, use_cache: bool = True) -> ForumThread:
        """Fetch full posts & links for a Moodle forum discussion thread."""
        cache_key = f"discussion:{discussion_id}"
        if use_cache:
            cached = self.cache.get(cache_key)
            if cached:
                return ForumThread.model_validate_json(cached)

        url = f"{self.settings.base_url}/mod/forum/discuss.php?d={discussion_id}"
        final_url, html_text = self.transport.get_html(url)
        thread = parse_forum_thread(discussion_id, final_url, html_text)
        self.cache.set(
            cache_key,
            "discussion_posts",
            thread.model_dump_json(),
            self._ttl("discussion_posts"),
        )
        return thread

    # ── Notifications & Messages ─────────────────────────────────────────

    def get_notifications(
        self,
        *,
        limit: int = 30,
        unread_only: bool = False,
        use_cache: bool = True,
    ) -> tuple[int, list[Notification]]:
        """Fetch AVA popup notifications and unread badge count."""
        session = self.transport.ensure_authenticated()
        cache_key = f"notifications:{session.userid}:{limit}"
        if use_cache:
            cached = self.cache.get(cache_key)
            if cached:
                obj = json.loads(cached)
                unread_count = int(obj["unread_count"])
                notifs = [Notification.model_validate(n) for n in obj["notifications"]]
                if unread_only:
                    notifs = [n for n in notifs if not n.read]
                return unread_count, notifs

        data = self.transport.ajax(
            "message_popup_get_popup_notifications",
            {
                "useridto": session.userid,
                "newestfirst": True,
                "limit": limit,
                "offset": 0,
            },
        )
        unread_count, notifs = parse_notifications(data if isinstance(data, dict) else {})
        self.cache.set(
            cache_key,
            "notifications",
            json.dumps(
                {
                    "unread_count": unread_count,
                    "notifications": [n.model_dump(mode="json") for n in notifs],
                }
            ),
            self._ttl("notifications"),
        )
        if unread_only:
            notifs = [n for n in notifs if not n.read]
        return unread_count, notifs

    def get_conversations(
        self,
        *,
        limit: int = 20,
        unread_only: bool = False,
        use_cache: bool = True,
    ) -> list[Conversation]:
        """Fetch AVA message conversations."""
        session = self.transport.ensure_authenticated()
        cache_key = f"conversations:{session.userid}:{limit}"
        if use_cache:
            cached = self.cache.get(cache_key)
            if cached:
                convs = _CONVERSATION_LIST_ADAPTER.validate_json(cached)
                return (
                    [c for c in convs if c.unread_count > 0 or not c.is_read]
                    if unread_only
                    else convs
                )

        data = self.transport.ajax(
            "core_message_get_conversations",
            {
                "userid": session.userid,
                "limitnum": limit,
                "limitfrom": 0,
                "type": None,
                "favourites": None,
            },
        )
        convs = parse_conversations(data if isinstance(data, dict) else {})
        self.cache.set(
            cache_key,
            "messages",
            _CONVERSATION_LIST_ADAPTER.dump_json(convs).decode("utf-8"),
            self._ttl("messages"),
        )
        if unread_only:
            return [c for c in convs if c.unread_count > 0 or not c.is_read]
        return convs

    def get_conversation_messages(
        self,
        conversation_id: int,
        *,
        limit: int = 30,
    ) -> list[ConversationMessage]:
        """Fetch chronological messages inside a specific Moodle conversation."""
        session = self.transport.ensure_authenticated()
        try:
            data = self.transport.ajax(
                "core_message_get_conversation_messages",
                {
                    "currentuserid": session.userid,
                    "convid": conversation_id,
                    "limitnum": limit,
                    "limitfrom": 0,
                },
            )
        except MoodleApiError as exc:
            raise NotFoundError(
                f"Could not read conversation {conversation_id}: {exc.message}",
                hint="Run `univesp inbox messages` to see your valid conversation IDs.",
            ) from exc
        return parse_conversation_messages(data if isinstance(data, dict) else {})

    # ── Local Vault / Folder Diffing ─────────────────────────────────────

    def diff_vault(
        self,
        course_query: str,
        local_dir: Path | list[Path],
        *,
        use_cache: bool = True,
    ) -> VaultDiffReport:
        """Compare AVA course videos & resources against one or more local vault directories."""
        dirs = [local_dir] if isinstance(local_dir, Path) else list(local_dir)
        if not dirs:
            raise NotFoundError("At least one local directory must be provided.")
        for d in dirs:
            if not d.exists() or not d.is_dir():
                raise NotFoundError(f"Local directory does not exist: {d}")

        materials = self.get_course_materials(course_query, use_cache=use_cache)

        corpus_parts: list[str] = []
        for d in dirs:
            for md_path in d.rglob("*.md"):
                corpus_parts.append(md_path.name)
                try:
                    if md_path.stat().st_size <= 2 * 1024 * 1024:
                        corpus_parts.append(md_path.read_text(encoding="utf-8", errors="ignore"))
                except OSError:
                    continue
        corpus = "\n".join(corpus_parts)

        items: list[VaultDiffItem] = []
        for video in materials.videos:
            present = video.youtube_id in corpus
            items.append(
                VaultDiffItem(
                    kind="video",
                    title=video.title,
                    identifier=video.youtube_id,
                    present_locally=present,
                    url=video.watch_url,
                )
            )
        for res in materials.resources:
            if res.kind not in {"pdf", "slides", "rea"}:
                continue
            url_clean = res.url.split("?")[0].rstrip("/")
            fname = Path(url_clean).name
            present = res.url in corpus or (bool(fname) and fname in corpus)
            items.append(
                VaultDiffItem(
                    kind=res.kind,
                    title=res.title,
                    identifier=fname or res.url,
                    present_locally=present,
                    url=res.url,
                )
            )

        return VaultDiffReport(
            course=materials.course,
            local_dir=", ".join(str(d.resolve()) for d in dirs),
            items=items,
        )

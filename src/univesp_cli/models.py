"""Strict Pydantic v2 domain models for AVA UNIVESP entities."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field


class OutputFormat(StrEnum):
    """Supported CLI output renderers."""

    TABLE = "table"
    JSON = "json"
    MARKDOWN = "markdown"


class CourseClassification(StrEnum):
    """Moodle timeline course classifications."""

    INPROGRESS = "inprogress"
    ALL = "all"
    ALL_INCLUDING_HIDDEN = "allincludinghidden"
    PAST = "past"
    FUTURE = "future"
    HIDDEN = "hidden"


class CompletionStatus(StrEnum):
    """Normalized activity completion state."""

    COMPLETED = "completed"
    COMPLETED_PASS = "completed_pass"  # noqa: S105
    COMPLETED_FAIL = "completed_fail"
    PENDING = "pending"
    UNTRACKED = "untracked"


class AuthRoute(StrEnum):
    """UNIVESP login routing modes mirroring /custom/univesp_login.php."""

    ALUNO_SAML = "aluno_saml"
    LOCAL = "local"
    MICROSOFT_SSO_ADMIN = "microsoft_sso_admin"
    MICROSOFT_SSO_ACADEMIC = "microsoft_sso_academic"


class DomainModel(BaseModel):
    """Base model with strict serialization helpers."""

    model_config = ConfigDict(extra="ignore", populate_by_name=True)


class UserProfile(DomainModel):
    """Authenticated UNIVESP student profile."""

    id: int
    username: str
    fullname: str
    firstname: str = ""
    lastname: str = ""
    email: str = ""
    city: str | None = None
    country: str | None = None
    profile_url: str | None = None


class Course(DomainModel):
    """Enrolled AVA UNIVESP course."""

    id: int
    fullname: str
    shortname: str
    code: str | None = None
    idnumber: str = ""
    progress: float | None = None
    has_progress: bool = False
    hidden: bool = False
    is_favourite: bool = False
    start_date: datetime | None = None
    end_date: datetime | None = None
    view_url: str
    category: str | None = None


class Activity(DomainModel):
    """Single Moodle course module (cm) inside a section."""

    id: int
    name: str
    module: str  # page, quiz, forum, lti, scorm, resource, url, coursecertificate, ...
    modname: str = ""  # Localized label e.g. Questionário, Página
    section_id: int
    section_number: int
    url: str | None = None
    visible: bool = True
    user_visible: bool = True
    completion: CompletionStatus = CompletionStatus.UNTRACKED
    is_overall_complete: bool | None = None
    has_delegated_section: bool = False


class Section(DomainModel):
    """Course section (semana, quinzena, módulo, or delegated subsection)."""

    id: int
    number: int
    title: str
    visible: bool = True
    is_delegated: bool = False
    component: str | None = None
    section_url: str | None = None
    activities: list[Activity] = Field(default_factory=list)


class CourseStructure(DomainModel):
    """Complete hierarchical structure of an AVA course."""

    course: Course
    sections: list[Section] = Field(default_factory=list)

    @property
    def total_activities(self) -> int:
        return sum(len(s.activities) for s in self.sections)

    @property
    def completed_activities(self) -> int:
        return sum(
            1
            for s in self.sections
            for a in s.activities
            if a.completion in {CompletionStatus.COMPLETED, CompletionStatus.COMPLETED_PASS}
        )

    @property
    def pending_activities(self) -> list[Activity]:
        return [
            a
            for s in self.sections
            for a in s.activities
            if a.completion == CompletionStatus.PENDING
        ]


class Deadline(DomainModel):
    """Upcoming or overdue deadline / calendar event."""

    id: int
    name: str
    course_id: int | None = None
    course_shortname: str | None = None
    course_fullname: str | None = None
    module_name: str | None = None
    event_type: str = ""
    due_at: datetime | None = None
    overdue: bool = False
    actionable: bool = True
    url: str | None = None
    source: str = "timeline"  # timeline | calendar


class CourseGradeOverview(DomainModel):
    """Row from /grade/report/overview/index.php."""

    course_id: int | None = None
    course_name: str
    grade_raw: str
    grade_value: float | None = None


class GradeItem(DomainModel):
    """Row from /grade/report/user/index.php?id=<course_id>."""

    name: str
    item_type: str = ""
    weight_raw: str | None = None
    grade_raw: str = "-"
    grade_value: float | None = None
    range_raw: str | None = None
    percentage_raw: str | None = None
    contribution_raw: str | None = None
    feedback: str = ""
    is_total: bool = False
    url: str | None = None


class CourseGradeReport(DomainModel):
    """Full grade breakdown for a course."""

    course: Course
    items: list[GradeItem] = Field(default_factory=list)
    course_total_raw: str | None = None
    course_total_value: float | None = None


class ForumDiscussion(DomainModel):
    """Thread summary inside a Moodle forum."""

    id: int
    forum_id: int | None = None
    course_id: int | None = None
    course_shortname: str | None = None
    forum_name: str = ""
    title: str
    author: str = ""
    created_at_raw: str = ""
    last_post_at_raw: str = ""
    replies: int = 0
    pinned: bool = False
    url: str


class ForumPost(DomainModel):
    """Single post within a forum discussion thread."""

    id: int
    subject: str
    author: str
    posted_at_raw: str = ""
    body_text: str
    links: list[ResourceRef] = Field(default_factory=list)


class ForumThread(DomainModel):
    """Complete discussion with its posts."""

    discussion_id: int
    title: str
    url: str
    posts: list[ForumPost] = Field(default_factory=list)


class Notification(DomainModel):
    """Moodle popup notification."""

    id: int
    subject: str
    text: str = ""
    component: str = ""
    event_type: str = ""
    read: bool = False
    created_at: datetime | None = None
    context_url: str | None = None


class ConversationMember(DomainModel):
    """Participant in a Moodle message conversation."""

    id: int
    fullname: str


class ConversationMessage(DomainModel):
    """Single message in a Moodle conversation."""

    id: int
    sender_id: int
    sender_name: str = ""
    text: str
    created_at: datetime | None = None


class Conversation(DomainModel):
    """Moodle messaging conversation summary."""

    id: int
    name: str
    is_group: bool = False
    unread_count: int = 0
    is_read: bool = True
    members: list[ConversationMember] = Field(default_factory=list)
    last_message: ConversationMessage | None = None


class VideoRef(DomainModel):
    """Embedded YouTube video discovered in a course page."""

    youtube_id: str
    title: str = ""
    watch_url: str
    embed_url: str
    audiodescricao_url: str | None = None
    slides_url: str | None = None
    description: str = ""


class ResourceRef(DomainModel):
    """External or Moodle-hosted reading, PDF, slide, or REA link."""

    title: str
    url: str
    kind: str = "link"  # pdf | slides | rea | youtube | link | certificate


class PageContent(DomainModel):
    """Rich parsed content of a Moodle Page (/mod/page/view.php)."""

    cmid: int
    title: str
    url: str
    course_id: int | None = None
    videos: list[VideoRef] = Field(default_factory=list)
    resources: list[ResourceRef] = Field(default_factory=list)
    text: str = ""


class QuizAttempt(DomainModel):
    """Single attempt row parsed from /mod/quiz/view.php."""

    attempt_number: str
    state: str
    started_at_raw: str = ""
    completed_at_raw: str = ""
    duration_raw: str = ""
    grade_raw: str = ""


class QuizSummary(DomainModel):
    """Parsed metadata and attempts for a Moodle Quiz."""

    cmid: int
    title: str
    url: str
    opens_at_raw: str | None = None
    closes_at_raw: str | None = None
    attempts_allowed: str | None = None
    grading_method: str | None = None
    final_grade_raw: str | None = None
    final_grade_value: float | None = None
    attempts: list[QuizAttempt] = Field(default_factory=list)


class CertificateInfo(DomainModel):
    """Downloadable course certificate metadata."""

    course_id: int
    course_name: str
    cmid: int
    code: str
    download_url: str
    view_url: str


class CourseMaterials(DomainModel):
    """Aggregated extractable videos, PDFs, slides, REAs, and certificates for a course."""

    course: Course
    pages_scanned: int = 0
    videos: list[VideoRef] = Field(default_factory=list)
    resources: list[ResourceRef] = Field(default_factory=list)
    certificates: list[CertificateInfo] = Field(default_factory=list)


class VaultDiffItem(DomainModel):
    """Detected missing or synced item when comparing an AVA course against a local vault folder."""

    kind: str  # section | video | resource
    title: str
    identifier: str
    present_locally: bool
    url: str | None = None


class VaultDiffReport(DomainModel):
    """Comparison between AVA course materials and a local Obsidian/study folder."""

    course: Course
    local_dir: str
    items: list[VaultDiffItem] = Field(default_factory=list)

    @property
    def missing_items(self) -> list[VaultDiffItem]:
        return [i for i in self.items if not i.present_locally]


class AuditReport(DomainModel):
    """Unified daily academic audit report."""

    audited_at: datetime
    user: UserProfile
    courses: list[Course] = Field(default_factory=list)
    deadlines: list[Deadline] = Field(default_factory=list)
    pending_by_course: dict[str, list[Activity]] = Field(default_factory=dict)
    unread_notifications_count: int = 0
    recent_notifications: list[Notification] = Field(default_factory=list)
    unread_conversations_count: int = 0
    conversations: list[Conversation] = Field(default_factory=list)
    recent_notices: list[ForumDiscussion] = Field(default_factory=list)
    grade_overview: list[CourseGradeOverview] = Field(default_factory=list)
    certificates: list[CertificateInfo] = Field(default_factory=list)

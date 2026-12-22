"""Parser unit tests covering Moodle AJAX JSON and HTML DOM views."""

from __future__ import annotations

from tests.conftest import (
    SAMPLE_CERT_HTML,
    SAMPLE_COMPACT_GRADES_HTML,
    SAMPLE_COURSE_STATE_JSON,
    SAMPLE_COURSES_JSON,
    SAMPLE_FORUM_HTML,
    SAMPLE_GRADES_OVERVIEW_HTML,
    SAMPLE_PAGE_HTML,
    SAMPLE_QUIZ_HTML,
    SAMPLE_THREAD_HTML,
    SAMPLE_WEIGHTED_GRADES_HTML,
)

from univesp_cli.models import CompletionStatus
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
from univesp_cli.parsers.html_utils import extract_course_code, extract_youtube_id, parse_pt_number
from univesp_cli.services.downloader import parse_vtt_to_blocks


def test_brazilian_number_and_code_helpers() -> None:
    assert parse_pt_number("10,00") == 10.0
    assert parse_pt_number("61,20") == 61.2
    assert parse_pt_number("1.234,50") == 1234.5
    assert parse_pt_number("-") is None
    assert extract_course_code("DPA005-2026S2B1-T001") == "DPA005"
    assert extract_course_code("COM170-BIA-DRP14-2026S2-T005") == "COM170"
    assert extract_youtube_id("https://www.youtube.com/embed/Hq4e6t6fhHw") == "Hq4e6t6fhHw"
    assert extract_youtube_id("https://youtu.be/E54aFmKBKVY") == "E54aFmKBKVY"
    assert extract_youtube_id("https://youtube.com/live/kwnxRAUl9IY?feature=share") == "kwnxRAUl9IY"


def test_parse_courses_and_course_state() -> None:
    courses = parse_course_list(SAMPLE_COURSES_JSON["courses"])
    assert len(courses) == 3
    dpa = courses[0]
    assert dpa.code == "DPA005"
    assert dpa.progress == 100.0

    structure = parse_course_state(dpa, SAMPLE_COURSE_STATE_JSON)
    assert len(structure.sections) == 3
    assert structure.sections[2].is_delegated is True
    assert structure.total_activities == 4
    assert structure.completed_activities == 1
    assert len(structure.pending_activities) == 1
    assert structure.pending_activities[0].completion == CompletionStatus.PENDING
    assert structure.pending_activities[0].id == 292653


def test_parse_grades_overview_weighted_and_compact() -> None:
    overview = parse_grades_overview(SAMPLE_GRADES_OVERVIEW_HTML)
    assert len(overview) == 3
    assert overview[0].course_id == 20129
    assert overview[0].grade_value == 10.0
    assert overview[1].grade_value == 61.2
    assert overview[2].grade_value is None

    courses = parse_course_list(SAMPLE_COURSES_JSON["courses"])
    weighted = parse_course_grades(courses[0], SAMPLE_WEIGHTED_GRADES_HTML)
    assert len(weighted.items) == 2
    assert weighted.items[0].name == "1 - Atividade Avaliativa"
    assert weighted.items[0].grade_raw == "10,00"
    assert weighted.items[0].weight_raw == "11,11 %"
    assert weighted.items[1].is_total is True
    assert weighted.course_total_value == 10.0

    compact = parse_course_grades(courses[2], SAMPLE_COMPACT_GRADES_HTML)
    assert len(compact.items) == 2
    assert compact.items[0].grade_raw == "10,00"
    assert compact.course_total_value == 10.0


def test_parse_page_content_pairs_videos_and_filters_chrome() -> None:
    page = parse_page_content(
        292636,
        "https://ava.univesp.br/mod/page/view.php?id=292636",
        SAMPLE_PAGE_HTML,
        course_id=20129,
    )
    assert page.title == "S7 - Ampliando conhecimento sobre acessibilidade"
    assert len(page.videos) == 1
    v = page.videos[0]
    assert v.youtube_id == "Hq4e6t6fhHw"
    assert v.audiodescricao_url == "https://youtu.be/E54aFmKBKVY"
    assert (
        v.slides_url
        == "https://assets.univesp.br/disciplinas/dpa/pdf/s7-videoaula-ampliando-conhecimentos.pdf"
    )
    # Navigation link /my/ filtered out; Plano de Ensino, slides, PDF, REA retained
    urls = [r.url for r in page.resources]
    assert not any("ava.univesp.br/my/" in u for u in urls)
    kinds = {r.kind for r in page.resources}
    assert {"pdf", "slides", "rea", "syllabus"}.issubset(kinds)


def test_parse_forums_and_thread() -> None:
    discs = parse_forum_discussions(
        SAMPLE_FORUM_HTML,
        forum_id=292625,
        forum_name="Avisos",
        course_id=20129,
        course_shortname="DPA005",
    )
    assert len(discs) == 1
    assert discs[0].id == 238961
    assert discs[0].pinned is True
    assert discs[0].author == "Cristina Bressaglia Lucon"
    assert discs[0].replies == 2

    thread = parse_forum_thread(
        238961,
        "https://ava.univesp.br/mod/forum/discuss.php?d=238961",
        SAMPLE_THREAD_HTML,
    )
    assert thread.title == "IV Evento de Acessibilidade"
    assert len(thread.posts) == 1
    assert thread.posts[0].author == "Cristina Bressaglia Lucon"
    assert len(thread.posts[0].links) == 2


def test_parse_quiz_and_certificate() -> None:
    quiz = parse_quiz_summary(
        292653,
        "https://ava.univesp.br/mod/quiz/view.php?id=292653",
        SAMPLE_QUIZ_HTML,
    )
    assert quiz.final_grade_raw == "10,00/10,00"
    assert quiz.final_grade_value == 10.0
    assert quiz.attempts_allowed == "2"
    assert len(quiz.attempts) == 1
    assert quiz.attempts[0].state == "Finalizada"

    course = parse_course_list(SAMPLE_COURSES_JSON["courses"])[0]
    cert = parse_certificate_info(
        course,
        292655,
        "https://ava.univesp.br/mod/coursecertificate/view.php?id=292655",
        SAMPLE_CERT_HTML,
    )
    assert cert is not None
    assert cert.code == "0000000000XX"
    assert cert.download_url.endswith("code=0000000000XX")


def test_parse_events_inbox_and_vtt() -> None:
    profile = parse_user_profile(
        [
            {
                "id": 10001,
                "username": "20000001@aluno.univesp.br",
                "fullname": "ESTUDANTE EXEMPLO",
                "email": "20000001@aluno.univesp.br",
            }
        ]
    )
    assert profile is not None and profile.id == 10001

    tl = parse_timeline_events(
        {
            "events": [
                {
                    "id": 10,
                    "name": "Q7 M6 - Revisão",
                    "timesort": 1792897140,
                    "overdue": True,
                    "course": {"id": 19105, "shortname": "COM170", "fullname": "IA"},
                }
            ]
        }
    )
    assert len(tl) == 1 and tl[0].overdue is True

    cal = parse_calendar_events(
        {
            "events": [
                {
                    "id": 20,
                    "name": "Live",
                    "timestart": 1798754400,
                    "course": {"id": 19105, "shortname": "COM170"},
                }
            ]
        }
    )
    assert len(cal) == 1 and cal[0].source == "calendar"

    unread, notifs = parse_notifications(
        {
            "unreadcount": 3,
            "notifications": [
                {"id": 1, "subject": "Certificado", "read": False, "timecreated": 1796668140}
            ],
        }
    )
    assert unread == 3 and len(notifs) == 1

    convs = parse_conversations(
        {
            "conversations": [
                {
                    "id": 272723,
                    "name": "Grupo 17",
                    "type": 2,
                    "unreadcount": 2,
                    "isread": False,
                    "members": [{"id": 9, "fullname": "Colega"}],
                    "messages": [
                        {"id": 5, "useridfrom": 9, "text": "<p>Oi!</p>", "timecreated": 1792714800}
                    ],
                }
            ]
        }
    )
    assert len(convs) == 1 and convs[0].is_group is True and convs[0].last_message is not None
    assert convs[0].last_message.text == "Oi!"

    msgs = parse_conversation_messages(
        {
            "members": [{"id": 9, "fullname": "Colega"}],
            "messages": [
                {"id": 5, "useridfrom": 9, "text": "<p>Oi!</p>", "timecreated": 1792714800}
            ],
        }
    )
    assert len(msgs) == 1 and msgs[0].sender_name == "Colega"

    vtt = (
        "WEBVTT\n\n"
        "00:00:05.000 --> 00:00:08.000\nOlá estudantes\n\n"
        "00:00:08.000 --> 00:00:11.000\nOlá estudantes\nda disciplina Paulista\n\n"
        "00:00:11.000 --> 00:00:14.000\nda disciplina Paulista\nde acessibilidade\n"
    )
    blocks, dur = parse_vtt_to_blocks(vtt)
    assert dur == "00:11"
    assert [t for _, t in blocks] == [
        "Olá estudantes",
        "da disciplina Paulista",
        "de acessibilidade",
    ]

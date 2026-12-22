"""Parsers for Moodle course listing and core_courseformat_get_state JSON payloads."""

from __future__ import annotations

import json
from typing import Any

from univesp_cli.exceptions import ParseError
from univesp_cli.models import Activity, CompletionStatus, Course, CourseStructure, Section
from univesp_cli.parsers.html_utils import extract_course_code, normalize_ws, ts_to_datetime


def _map_completion(raw_state: Any, is_overall: Any) -> CompletionStatus:
    if raw_state is None:
        if is_overall is True:
            return CompletionStatus.COMPLETED
        if is_overall is False:
            return CompletionStatus.PENDING
        return CompletionStatus.UNTRACKED
    try:
        code = int(raw_state)
    except (TypeError, ValueError):
        return CompletionStatus.UNTRACKED
    if code == 0:
        return CompletionStatus.PENDING
    if code == 1:
        return CompletionStatus.COMPLETED
    if code == 2:
        return CompletionStatus.COMPLETED_PASS
    if code == 3:
        return CompletionStatus.COMPLETED_FAIL
    return CompletionStatus.UNTRACKED


def parse_course_list(raw_courses: list[dict[str, Any]]) -> list[Course]:
    """Parse Moodle's enrolled courses JSON array into typed Course models."""
    courses: list[Course] = []
    for item in raw_courses:
        cid = int(item["id"])
        fullname = normalize_ws(str(item.get("fullname") or item.get("displayname") or ""))
        shortname = normalize_ws(str(item.get("shortname") or ""))
        progress_raw = item.get("progress")
        progress = float(progress_raw) if progress_raw is not None else None
        view_url = str(item.get("viewurl") or f"https://ava.univesp.br/course/view.php?id={cid}")
        courses.append(
            Course(
                id=cid,
                fullname=fullname,
                shortname=shortname,
                code=extract_course_code(shortname, fullname),
                idnumber=str(item.get("idnumber") or ""),
                progress=progress,
                has_progress=bool(item.get("hasprogress", progress is not None)),
                hidden=bool(item.get("hidden", False)),
                is_favourite=bool(item.get("isfavourite", False)),
                start_date=ts_to_datetime(item.get("startdate")),
                end_date=ts_to_datetime(item.get("enddate")),
                view_url=view_url,
                category=str(item.get("coursecategory") or "") or None,
            )
        )
    return courses


def parse_course_state(course: Course, raw_state: str | dict[str, Any]) -> CourseStructure:
    """Parse Moodle 4.x `core_courseformat_get_state` JSON into a CourseStructure tree."""
    if isinstance(raw_state, str):
        try:
            state = json.loads(raw_state)
        except json.JSONDecodeError as exc:
            raise ParseError(
                f"Invalid JSON returned by core_courseformat_get_state: {exc}"
            ) from exc
    elif isinstance(raw_state, dict):
        state = raw_state
    else:
        raise ParseError("Unexpected payload type for core_courseformat_get_state.")

    raw_sections: list[dict[str, Any]] = state.get("section") or []
    raw_cms: list[dict[str, Any]] = state.get("cm") or []
    course_meta: dict[str, Any] = state.get("course") or {}

    cm_by_id: dict[str, Activity] = {}
    for cm in raw_cms:
        cm_id_str = str(cm["id"])
        url_val = cm.get("url")
        cm_by_id[cm_id_str] = Activity(
            id=int(cm_id_str),
            name=normalize_ws(str(cm.get("name") or "")),
            module=str(cm.get("module") or "unknown"),
            modname=normalize_ws(str(cm.get("modname") or "")),
            section_id=int(cm.get("sectionid") or 0),
            section_number=int(cm.get("sectionnumber") or 0),
            url=str(url_val) if url_val else None,
            visible=bool(cm.get("visible", True)),
            user_visible=bool(cm.get("uservisible", True)),
            completion=_map_completion(cm.get("completionstate"), cm.get("isoverallcomplete")),
            is_overall_complete=(
                bool(cm["isoverallcomplete"]) if cm.get("isoverallcomplete") is not None else None
            ),
            has_delegated_section=bool(cm.get("hasdelegatedsection", False)),
        )

    sec_by_id: dict[str, dict[str, Any]] = {str(s["id"]): s for s in raw_sections}
    ordered_ids: list[str] = [str(sid) for sid in (course_meta.get("sectionlist") or [])]
    # Append any delegated or extra sections not listed in top-level sectionlist
    seen_ids = set(ordered_ids)
    for s in raw_sections:
        sid = str(s["id"])
        if sid not in seen_ids:
            ordered_ids.append(sid)
            seen_ids.add(sid)

    sections: list[Section] = []
    for sid in ordered_ids:
        raw_sec = sec_by_id.get(sid)
        if raw_sec is None:
            continue
        cmlist: list[str] = [str(c) for c in (raw_sec.get("cmlist") or [])]
        activities = [cm_by_id[cid] for cid in cmlist if cid in cm_by_id]
        component = raw_sec.get("component")
        is_delegated = bool(component or raw_sec.get("itemid"))
        sec_num_raw = raw_sec.get("number")
        if sec_num_raw is None:
            sec_num_raw = raw_sec.get("section", 0)
        sections.append(
            Section(
                id=int(sid),
                number=int(sec_num_raw) if sec_num_raw is not None else 0,
                title=normalize_ws(
                    str(raw_sec.get("title") or raw_sec.get("rawtitle") or f"Section {sid}")
                ),
                visible=bool(raw_sec.get("visible", True)),
                is_delegated=is_delegated,
                component=str(component) if component else None,
                section_url=str(raw_sec.get("sectionurl") or "") or None,
                activities=activities,
            )
        )

    return CourseStructure(course=course, sections=sections)

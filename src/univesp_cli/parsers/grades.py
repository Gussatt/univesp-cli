"""Parsers for Moodle overview and per-course user gradebook HTML tables."""

from __future__ import annotations

import re

from bs4 import BeautifulSoup, Tag

from univesp_cli.models import Course, CourseGradeOverview, CourseGradeReport, GradeItem
from univesp_cli.parsers.html_utils import fold_accents, normalize_ws, parse_pt_number

_COURSE_ID_RE = re.compile(r"[?&]id=(\d+)")
_UI_NOISE_RE = re.compile(r"\bA[çc][õo]es\s+An[áa]lise de nota\b", re.IGNORECASE)
_ITEM_TYPE_PREFIXES: tuple[str, ...] = (
    "Questionário ",
    "Tarefa ",
    "Fórum ",
    "Laboratório de Avaliação ",
    "Pacote SCORM ",
    "Nota calculada ",
    "Forma de agregação das notas ",
    "Ferramenta externa ",
)


def parse_grades_overview(html_text: str) -> list[CourseGradeOverview]:
    """Parse `/grade/report/overview/index.php` into CourseGradeOverview rows."""
    soup = BeautifulSoup(html_text, "lxml")
    table = soup.find("table", id="overview-grade") or soup.find("table", class_="generaltable")
    if not isinstance(table, Tag):
        return []

    rows: list[CourseGradeOverview] = []
    tbody_el = table.find("tbody")
    container: Tag = tbody_el if isinstance(tbody_el, Tag) else table
    for tr in container.find_all("tr"):
        cells = tr.find_all(["td", "th"])
        if len(cells) < 2:
            continue
        first_cell, grade_cell = cells[0], cells[1]
        course_name = normalize_ws(first_cell.get_text(" ", strip=True))
        if not course_name or fold_accents(course_name) == "nome do curso":
            continue

        course_id: int | None = None
        link = first_cell.find("a", href=True)
        if isinstance(link, Tag):
            m = _COURSE_ID_RE.search(str(link["href"]))
            if m:
                course_id = int(m.group(1))

        grade_raw = normalize_ws(grade_cell.get_text(" ", strip=True)) or "-"
        rows.append(
            CourseGradeOverview(
                course_id=course_id,
                course_name=course_name,
                grade_raw=grade_raw,
                grade_value=parse_pt_number(grade_raw),
            )
        )
    return rows


def _clean_grade_text(raw: str) -> str:
    cleaned = _UI_NOISE_RE.sub("", raw)
    return normalize_ws(cleaned)


def _split_item_type_and_name(raw_name: str) -> tuple[str, str]:
    for prefix in _ITEM_TYPE_PREFIXES:
        if raw_name.startswith(prefix):
            return prefix.strip(), raw_name[len(prefix) :].strip()
    return "", raw_name


def _cell_by_class_or_idx(
    row: Tag,
    cells: list[Tag],
    col_map: dict[str, int],
    cls_re: str,
    role: str,
) -> str | None:
    td = row.find("td", class_=re.compile(cls_re))
    if not isinstance(td, Tag) and role in col_map and col_map[role] < len(cells):
        td = cells[col_map[role]]
    if not isinstance(td, Tag):
        return None
    txt = normalize_ws(td.get_text(" ", strip=True))
    return txt if txt else None


def parse_course_grades(course: Course, html_text: str) -> CourseGradeReport:
    """Parse `/grade/report/user/index.php?id=<cid>` dynamically from table headers."""
    soup = BeautifulSoup(html_text, "lxml")
    table = soup.find("table", class_=re.compile(r"user-grade", re.IGNORECASE))
    if not isinstance(table, Tag):
        return CourseGradeReport(course=course)

    # Map semantic column roles by header label (handles 3-col and 7-col Moodle tables)
    col_map: dict[str, int] = {}
    thead = table.find("thead")
    if isinstance(thead, Tag):
        header_cells = thead.find_all("th")
        for idx, th in enumerate(header_cells):
            label = fold_accents(th.get_text(" ", strip=True))
            if "item de nota" in label or "grade item" in label:
                col_map["item"] = idx
            elif "peso" in label or "weight" in label:
                col_map["weight"] = idx
            elif label == "nota" or label == "grade":
                col_map["grade"] = idx
            elif "intervalo" in label or "range" in label:
                col_map["range"] = idx
            elif "porcentagem" in label or "percentage" in label:
                col_map["percentage"] = idx
            elif "feedback" in label:
                col_map["feedback"] = idx
            elif "contribuicao" in label or "contribution" in label:
                col_map["contribution"] = idx

    items: list[GradeItem] = []
    course_total_raw: str | None = None
    course_total_value: float | None = None

    tbody_el = table.find("tbody")
    tbody: Tag = tbody_el if isinstance(tbody_el, Tag) else table
    for tr in tbody.find_all("tr"):
        tr_classes = " ".join(tr.get("class") or []).lower()
        if "spacer" in tr_classes:
            continue

        cells = [c for c in tr.find_all(["th", "td"], recursive=False) if isinstance(c, Tag)]
        if not cells:
            continue

        grade_td = tr.find("td", class_=re.compile(r"column-grade\b"))
        item_th = tr.find(["th", "td"], class_=re.compile(r"column-itemname\b"))

        if not isinstance(item_th, Tag) and "item" in col_map and col_map["item"] < len(cells):
            item_th = cells[col_map["item"]]
        if not isinstance(grade_td, Tag) and "grade" in col_map and col_map["grade"] < len(cells):
            grade_td = cells[col_map["grade"]]

        if not isinstance(item_th, Tag) or not isinstance(grade_td, Tag):
            continue

        raw_item_name = normalize_ws(item_th.get_text(" ", strip=True))
        if not raw_item_name:
            continue

        item_type, item_name = _split_item_type_and_name(raw_item_name)
        link = item_th.find("a", href=True)
        item_url = str(link["href"]) if isinstance(link, Tag) else None

        grade_raw = _clean_grade_text(grade_td.get_text(" ", strip=True)) or "-"
        grade_value = parse_pt_number(grade_raw)

        weight_raw = _cell_by_class_or_idx(tr, cells, col_map, r"column-weight\b", "weight")
        range_raw = _cell_by_class_or_idx(tr, cells, col_map, r"column-range\b", "range")
        percentage_raw = _cell_by_class_or_idx(
            tr, cells, col_map, r"column-percentage\b", "percentage"
        )
        contribution_raw = _cell_by_class_or_idx(
            tr, cells, col_map, r"column-contributiontocoursetotal\b", "contribution"
        )
        feedback_raw = (
            _cell_by_class_or_idx(tr, cells, col_map, r"column-feedback\b", "feedback") or ""
        )

        is_total = (
            "baggt" in tr_classes
            or "total do curso" in fold_accents(raw_item_name)
            or "media ava" in fold_accents(raw_item_name)
            or "course total" in fold_accents(raw_item_name)
        )

        grade_item = GradeItem(
            name=item_name,
            item_type=item_type,
            weight_raw=weight_raw,
            grade_raw=grade_raw,
            grade_value=grade_value,
            range_raw=range_raw,
            percentage_raw=percentage_raw,
            contribution_raw=contribution_raw,
            feedback=feedback_raw,
            is_total=is_total,
            url=item_url,
        )
        items.append(grade_item)

        if is_total and (course_total_value is None or grade_value is not None):
            course_total_raw = grade_raw
            course_total_value = grade_value

    return CourseGradeReport(
        course=course,
        items=items,
        course_total_raw=course_total_raw,
        course_total_value=course_total_value,
    )

"""Parsers for Moodle Pages (videos/PDFs/REAs), Quizzes (attempts/grades), and Certificates."""

from __future__ import annotations

import re
from urllib.parse import urljoin

from bs4 import BeautifulSoup, Tag

from univesp_cli.models import (
    CertificateInfo,
    Course,
    PageContent,
    QuizAttempt,
    QuizSummary,
    ResourceRef,
    VideoRef,
)
from univesp_cli.parsers.html_utils import (
    classify_resource_url,
    extract_main_region,
    extract_youtube_id,
    fold_accents,
    is_ignored_chrome_url,
    normalize_ws,
    parse_pt_number,
)

_CERT_CODE_RE = re.compile(r"admin/tool/certificate/view\.php\?[^\"'\s]*code=([A-Za-z0-9_-]+)")
_FINAL_GRADE_RE = re.compile(
    r"(?:nota final neste question[áa]rio [ée]|your final grade for this quiz is)"
    r"\s*(\d+(?:[.,]\d+)?\s*/\s*\d+(?:[.,]\d+)?)",
    re.IGNORECASE,
)
_OPEN_RE = re.compile(r"Aberto:\s*([^|\n]+?)(?=\s+Fechado:|\s+Ol[áa]|$)", re.IGNORECASE)
_CLOSE_RE = re.compile(r"Fechado:\s*([^|\n]+?)(?=\s+Ol[áa]|\s+Tentativas|$)", re.IGNORECASE)
_ATTEMPTS_ALLOWED_RE = re.compile(r"Tentativas permitidas:\s*(\d+|Ilimitadas)", re.IGNORECASE)
_GRADING_METHOD_RE = re.compile(
    r"M[ée]todo de avalia[çc][ãa]o:\s*([^\n.]+?)(?=\s+A sua nota|\s+Suas tentativas|$)",
    re.IGNORECASE,
)


_GENERIC_IFRAME_TITLES = frozenset(
    {
        "",
        "youtube video player",
        "video player",
        "player de vídeo do youtube",
    }
)


def _find_video_context(iframe: Tag) -> tuple[str, str | None, str | None, str]:
    """Inspect surrounding card/container of a YouTube iframe to pair title, audio, and slides."""
    raw_iframe_title = normalize_ws(str(iframe.get("title") or ""))
    title = "" if raw_iframe_title.lower() in _GENERIC_IFRAME_TITLES else raw_iframe_title
    audiodescricao_url: str | None = None
    slides_url: str | None = None
    description = ""

    # Check immediate previous sibling of iframe or its figure wrapper first
    wrapper: Tag = (
        iframe.parent
        if isinstance(iframe.parent, Tag) and iframe.parent.name in {"figure", "div"}
        else iframe
    )
    if not title:
        prev = wrapper.find_previous_sibling(["h2", "h3", "h4", "h5", "p", "div"])
        if isinstance(prev, Tag):
            cand = normalize_ws(prev.get_text(" ", strip=True))
            if cand and len(cand) <= 180 and "audiodescricao" not in fold_accents(cand):
                title = cand

    # Walk up at most 4 parent containers to locate card-header, audiodescricao, slides, description
    container: Tag | None = iframe.parent if isinstance(iframe.parent, Tag) else None
    for _ in range(4):
        if container is None:
            break
        if len(container.find_all("iframe")) > 1:
            break
        if not title:
            heading = container.select_one(".card-header, h2, h3, h4, h5, .video-title, strong")
            if isinstance(heading, Tag):
                # If a <strong> is just a label prefix inside <p> (e.g. "Vídeo-base 6:"),
                # take the full containing <p> text instead of truncating at the colon.
                source_el = heading
                if (
                    heading.name == "strong"
                    and isinstance(heading.parent, Tag)
                    and heading.parent.name in {"p", "li", "div", "span"}
                ):
                    parent_txt = normalize_ws(heading.parent.get_text(" ", strip=True))
                    if parent_txt and len(parent_txt) <= 220:
                        source_el = heading.parent
                candidate = normalize_ws(source_el.get_text(" ", strip=True))
                if candidate and len(candidate) <= 220:
                    title = candidate
            if not title:
                prev_hdr = container.find_previous_sibling(["header", "h2", "h3", "h4", "div"])
                if isinstance(prev_hdr, Tag) and not prev_hdr.find("iframe"):
                    cand = normalize_ws(prev_hdr.get_text(" ", strip=True))
                    if cand and len(cand) <= 180:
                        title = cand

        for a in container.find_all("a", href=True):
            href = str(a["href"]).strip()
            ltext = fold_accents(a.get_text(" ", strip=True))
            if "audiodescricao" in ltext and audiodescricao_url is None:
                audiodescricao_url = href
            elif ("slide" in ltext or href.lower().endswith(".pdf")) and slides_url is None:
                slides_url = href

        if not description:
            for p in container.find_all("p"):
                ptxt = normalize_ws(p.get_text(" ", strip=True))
                if len(ptxt) > 35 and ptxt != title and "audiodescricao" not in fold_accents(ptxt):
                    description = ptxt
                    break

        if isinstance(container.parent, Tag):
            container = container.parent
        else:
            break

    return title, audiodescricao_url, slides_url, description


def parse_page_content(
    cmid: int,
    url: str,
    html_text: str,
    *,
    course_id: int | None = None,
) -> PageContent:
    """Extract clean prose, paired YouTube videos, slides, PDFs, and REAs from a Moodle Page."""
    soup = BeautifulSoup(html_text, "lxml")

    page_title_el = (
        soup.select_one(".page-header-headings h1")
        or soup.select_one("h1.h2")
        or soup.find("title")
    )
    raw_title = (
        normalize_ws(page_title_el.get_text(" ", strip=True))
        if isinstance(page_title_el, Tag)
        else f"Page {cmid}"
    )
    # Strip trailing "| UNIVESP" from <title> fallback
    title = re.sub(r"\s*\|\s*UNIVESP\s*$", "", raw_title).strip()

    main = extract_main_region(soup)

    videos: list[VideoRef] = []
    seen_yt_ids: set[str] = set()
    paired_urls: set[str] = set()

    for iframe in main.find_all("iframe", src=True):
        src = str(iframe["src"]).strip()
        yt_id = extract_youtube_id(src)
        if not yt_id or yt_id in seen_yt_ids:
            continue
        seen_yt_ids.add(yt_id)
        v_title, audio_url, slides_url, desc = _find_video_context(iframe)
        if audio_url:
            paired_urls.add(audio_url)
        videos.append(
            VideoRef(
                youtube_id=yt_id,
                title=v_title or f"Video {yt_id}",
                watch_url=f"https://www.youtube.com/watch?v={yt_id}",
                embed_url=f"https://www.youtube.com/embed/{yt_id}",
                audiodescricao_url=audio_url,
                slides_url=slides_url,
                description=desc,
            )
        )

    resources: list[ResourceRef] = []
    seen_res_urls: set[str] = set()
    for a in main.find_all("a", href=True):
        href = urljoin(url, str(a["href"]).strip())
        if is_ignored_chrome_url(href) or href in seen_res_urls:
            continue
        ltext = normalize_ws(a.get_text(" ", strip=True))
        yt_id = extract_youtube_id(href)
        if yt_id:
            if href in paired_urls or yt_id in seen_yt_ids:
                continue
            seen_yt_ids.add(yt_id)
            videos.append(
                VideoRef(
                    youtube_id=yt_id,
                    title=ltext or f"Video {yt_id}",
                    watch_url=f"https://www.youtube.com/watch?v={yt_id}",
                    embed_url=f"https://www.youtube.com/embed/{yt_id}",
                )
            )
            continue

        seen_res_urls.add(href)
        kind = classify_resource_url(href, ltext)
        resources.append(
            ResourceRef(
                title=ltext or href,
                url=href,
                kind=kind,
            )
        )

    # Extract readable paragraphs/headings/list items
    blocks: list[str] = []
    for elem in main.find_all(["h1", "h2", "h3", "h4", "p", "li"]):
        txt = normalize_ws(elem.get_text(" ", strip=True))
        if txt and (not blocks or blocks[-1] != txt):
            blocks.append(txt)
    body_text = "\n".join(blocks)

    return PageContent(
        cmid=cmid,
        title=title,
        url=url,
        course_id=course_id,
        videos=videos,
        resources=resources,
        text=body_text,
    )


def parse_quiz_summary(cmid: int, url: str, html_text: str) -> QuizSummary:
    """Parse `/mod/quiz/view.php?id=<cmid>` metadata, final grade, and attempt history."""
    soup = BeautifulSoup(html_text, "lxml")
    title_el = (
        soup.select_one(".page-header-headings h1")
        or soup.select_one("h1.h2")
        or soup.find("title")
    )
    raw_title = (
        normalize_ws(title_el.get_text(" ", strip=True))
        if isinstance(title_el, Tag)
        else f"Quiz {cmid}"
    )
    title = re.sub(r"\s*\|\s*UNIVESP\s*$", "", raw_title).strip()

    main = extract_main_region(soup, prefer_ava_scope=False)
    flat_text = normalize_ws(main.get_text(" ", strip=True))

    opens_m = _OPEN_RE.search(flat_text)
    closes_m = _CLOSE_RE.search(flat_text)
    attempts_m = _ATTEMPTS_ALLOWED_RE.search(flat_text)
    method_m = _GRADING_METHOD_RE.search(flat_text)
    grade_m = _FINAL_GRADE_RE.search(flat_text)

    final_grade_raw = normalize_ws(grade_m.group(1)) if grade_m else None
    final_grade_value = parse_pt_number(final_grade_raw) if final_grade_raw else None

    attempts: list[QuizAttempt] = []
    # Moodle 4.x renders attempts either as summary cards or in table.quizattemptsummary
    for table in main.select("table.quizattemptsummary, table.generaltable"):
        headers = [fold_accents(th.get_text(" ", strip=True)) for th in table.select("thead th")]
        for tr in table.select("tbody tr"):
            tds = [normalize_ws(td.get_text(" ", strip=True)) for td in tr.find_all(["th", "td"])]
            if not tds or len(tds) < 2:
                continue
            # Identify columns heuristically
            if any("situacao" in h or "state" in h for h in headers):
                attempts.append(
                    QuizAttempt(
                        attempt_number=tds[0],
                        state=tds[1],
                        grade_raw=tds[-2] if len(tds) >= 4 else tds[-1],
                    )
                )

    # Also support Moodle 4.x vertical key-value attempt tables (Situação/Iniciado/Nota)
    if not attempts:
        for table in main.find_all("table"):
            kv: dict[str, str] = {}
            for tr in table.find_all("tr"):
                th = tr.find("th")
                td = tr.find("td")
                if isinstance(th, Tag) and isinstance(td, Tag):
                    k = fold_accents(th.get_text(" ", strip=True))
                    v = normalize_ws(td.get_text(" ", strip=True))
                    kv[k] = v
            if "situacao" in kv or "state" in kv:
                attempts.append(
                    QuizAttempt(
                        attempt_number=str(len(attempts) + 1),
                        state=kv.get("situacao", kv.get("state", "")),
                        started_at_raw=kv.get("iniciado", kv.get("started", "")),
                        completed_at_raw=kv.get("concluido", kv.get("completed", "")),
                        duration_raw=kv.get("duracao", kv.get("duration", "")),
                        grade_raw=kv.get("nota", kv.get("grade", "")),
                    )
                )

    return QuizSummary(
        cmid=cmid,
        title=title,
        url=url,
        opens_at_raw=normalize_ws(opens_m.group(1)) if opens_m else None,
        closes_at_raw=normalize_ws(closes_m.group(1)) if closes_m else None,
        attempts_allowed=attempts_m.group(1) if attempts_m else None,
        grading_method=normalize_ws(method_m.group(1)) if method_m else None,
        final_grade_raw=final_grade_raw,
        final_grade_value=final_grade_value,
        attempts=attempts,
    )


def parse_certificate_info(
    course: Course,
    cmid: int,
    view_url: str,
    html_text: str,
) -> CertificateInfo | None:
    """Extract downloadable certificate PDF URL & verification code from certificate page."""
    match = _CERT_CODE_RE.search(html_text)
    if not match:
        return None
    code = match.group(1)
    download_url = f"https://ava.univesp.br/admin/tool/certificate/view.php?code={code}"
    return CertificateInfo(
        course_id=course.id,
        course_name=course.fullname,
        cmid=cmid,
        code=code,
        download_url=download_url,
        view_url=view_url,
    )

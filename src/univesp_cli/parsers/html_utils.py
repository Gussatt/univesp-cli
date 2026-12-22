"""Shared HTML, text, URL, and Brazilian number/date parsing helpers."""

from __future__ import annotations

import re
import unicodedata
from datetime import datetime
from urllib.parse import urlparse

from bs4 import BeautifulSoup, Tag

from univesp_cli.config import BRT_TZ

_WS_RE = re.compile(r"\s+")
_COURSE_CODE_RE = re.compile(r"\b([A-Z]{2,4}\d{3})\b")
_YOUTUBE_RE = re.compile(
    r"(?:youtube\.com/(?:watch\?(?:[^#]*&)?v=|embed/|live/|shorts/)|youtu\.be/)([A-Za-z0-9_-]{11})"
)
_PT_NUM_RE = re.compile(r"(-?\d+(?:[.,]\d+)?)")

# AVA navigation / chrome links to ignore when extracting study resources
_IGNORE_HREF_SUBSTRINGS: tuple[str, ...] = (
    "ava.univesp.br/my",
    "ava.univesp.br/user/",
    "ava.univesp.br/course/",
    "ava.univesp.br/message/",
    "ava.univesp.br/grade/",
    "ava.univesp.br/calendar/",
    "ava.univesp.br/reportbuilder/",
    "ava.univesp.br/login/",
    "ava.univesp.br/admin/tool/custompage",
    "ava.univesp.br/admin/tool/dataprivacy",
    "ava.univesp.br/local/accessibility/",
    "ava.univesp.br/mod/forum/settracking.php",
    "atendimento.univesp.br/sae/",
    "apps.univesp.br/manual-do-aluno",
    "moodle.com/workplace",
)


def normalize_ws(text: str) -> str:
    """Collapse internal whitespace and strip surrounding space."""
    return _WS_RE.sub(" ", text).strip()


def fold_accents(text: str) -> str:
    """Lowercase and strip accents for accent-insensitive search matching."""
    nfkd = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in nfkd if not unicodedata.combining(ch)).lower().strip()


def strip_html_to_text(html_str: str) -> str:
    """Convert an HTML fragment into clean plain text."""
    if not html_str:
        return ""
    soup = BeautifulSoup(html_str, "lxml")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    return normalize_ws(soup.get_text(" ", strip=True))


def parse_pt_number(raw: str | None) -> float | None:
    """Parse a Brazilian-formatted decimal like '10,00' or '61,20' into a float."""
    if not raw:
        return None
    cleaned = raw.strip()
    if not cleaned or cleaned in {"-", "\u2013", "\u2014", "N/A"}:
        return None
    # Remove thousands separator dots when followed by 3 digits + comma (e.g. 1.000,50)
    cleaned = re.sub(r"(?<=\d)\.(?=\d{3},)", "", cleaned)
    match = _PT_NUM_RE.search(cleaned)
    if not match:
        return None
    try:
        return float(match.group(1).replace(",", "."))
    except ValueError:
        return None


def ts_to_datetime(ts: int | float | None) -> datetime | None:
    """Convert a Moodle Unix timestamp (seconds) into a BRT timezone-aware datetime."""
    if not ts or ts <= 0:
        return None
    return datetime.fromtimestamp(float(ts), tz=BRT_TZ)


def extract_course_code(shortname: str, fullname: str = "") -> str | None:
    """Extract canonical UNIVESP discipline code (e.g. DPA005, COM170, MMB002)."""
    for text in (shortname, fullname):
        match = _COURSE_CODE_RE.search(text.upper())
        if match:
            return match.group(1)
    return None


def extract_youtube_id(url: str) -> str | None:
    """Extract an 11-character YouTube video ID from standard watch/embed/live/short URLs."""
    match = _YOUTUBE_RE.search(url)
    return match.group(1) if match else None


def is_ignored_chrome_url(url: str) -> bool:
    """Return True if URL is Moodle UI navigation chrome rather than academic content."""
    low = url.lower().strip()
    if not low or low.startswith("#") or low.startswith("javascript:") or low.startswith("mailto:"):
        return True
    return any(marker in low for marker in _IGNORE_HREF_SUBSTRINGS)


def classify_resource_url(url: str, title: str = "") -> str:
    """Classify a discovered link into pdf, slides, rea, youtube, certificate, or link."""
    low_url = url.lower()
    low_title = fold_accents(title)
    if extract_youtube_id(url):
        return "youtube"
    if "tool/certificate/view.php" in low_url or "coursecertificate" in low_url:
        return "certificate"
    path = urlparse(low_url).path
    if path.endswith(".pdf") or ".pdf?" in low_url:
        if "slide" in low_title or "slide" in path or "videoaula" in path:
            return "slides"
        return "pdf"
    if "apps.univesp.br/" in low_url or "rea " in low_title or "recurso" in low_title:
        return "rea"
    if "plano-de-ensino" in low_url:
        return "syllabus"
    return "link"


def extract_main_region(soup: BeautifulSoup, *, prefer_ava_scope: bool = True) -> Tag:
    """Locate Moodle Workplace's main content container and strip scripts/icon/a11y chrome."""
    candidates: tuple[object, ...]
    if prefer_ava_scope:
        candidates = (
            soup.find("div", class_="ava-scope"),
            soup.find("div", attrs={"role": "main"}),
            soup.find("section", id="region-main"),
            soup.body,
        )
    else:
        candidates = (
            soup.find("section", id="region-main"),
            soup.find("div", attrs={"role": "main"}),
            soup.body,
        )
    target: Tag = next((c for c in candidates if isinstance(c, Tag)), soup)

    for selector in (
        "script",
        "style",
        "noscript",
        ".local-accessibility",
        "#accessibility-panel",
        ".activity-navigation",
        ".material-icons",
        ".material-symbols-outlined",
        ".material-symbols-rounded",
        ".material-symbols-sharp",
        ".sr-only",
    ):
        for elem in target.select(selector):
            elem.decompose()
    return target

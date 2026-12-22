"""Parsers for Moodle Forum discussion listings and thread posts."""

from __future__ import annotations

import re

from bs4 import BeautifulSoup, Tag

from univesp_cli.models import ForumDiscussion, ForumPost, ForumThread, ResourceRef
from univesp_cli.parsers.html_utils import (
    classify_resource_url,
    is_ignored_chrome_url,
    normalize_ws,
)

_DISCUSS_ID_RE = re.compile(r"[?&]d=(\d+)")
_INT_RE = re.compile(r"\d+")


def parse_forum_discussions(
    html_text: str,
    *,
    forum_id: int | None = None,
    forum_name: str = "Avisos",
    course_id: int | None = None,
    course_shortname: str | None = None,
) -> list[ForumDiscussion]:
    """Parse `/mod/forum/view.php?id=...` discussion table rows."""
    soup = BeautifulSoup(html_text, "lxml")
    discussions: list[ForumDiscussion] = []
    seen_ids: set[int] = set()

    rows = soup.select('tr[data-region="discussion-list-item"]')
    for tr in rows:
        disc_id_attr = tr.get("data-discussionid")
        topic_link = tr.find("a", href=_DISCUSS_ID_RE)
        if not isinstance(topic_link, Tag):
            continue

        href = str(topic_link["href"])
        m = _DISCUSS_ID_RE.search(href)
        disc_id = (
            int(disc_id_attr)
            if isinstance(disc_id_attr, str) and disc_id_attr.isdigit()
            else (int(m.group(1)) if m else 0)
        )
        if not disc_id or disc_id in seen_ids:
            continue
        seen_ids.add(disc_id)

        title = normalize_ws(str(topic_link.get("title") or topic_link.get_text(" ", strip=True)))
        pinned = "pinned" in " ".join(tr.get("class") or []).lower() or bool(
            tr.select_one('[title*="Fixad"], [aria-label*="Fixad"], .fa-map-pin')
        )

        # Author & date cells in Moodle Workplace Boost forum table
        author = ""
        created_at_raw = ""
        last_post_at_raw = ""
        replies = 0

        author_cell = tr.find("td", class_=re.compile(r"\bauthor\b"))
        if isinstance(author_cell, Tag):
            author_name_el = author_cell.find("div", class_=re.compile(r"author-info"))
            if isinstance(author_name_el, Tag):
                lines = [
                    normalize_ws(s) for s in author_name_el.stripped_strings if normalize_ws(s)
                ]
                if lines:
                    author = lines[0]
                if len(lines) >= 2:
                    created_at_raw = lines[-1]
            else:
                author = normalize_ws(author_cell.get_text(" ", strip=True))

        lastpost_cell = tr.find("td", class_=re.compile(r"\blastpost\b"))
        if isinstance(lastpost_cell, Tag):
            time_el = lastpost_cell.find("time")
            if isinstance(time_el, Tag):
                last_post_at_raw = normalize_ws(time_el.get_text(" ", strip=True))
            else:
                last_post_at_raw = normalize_ws(lastpost_cell.get_text(" ", strip=True))

        replies_cell = tr.find("td", class_=re.compile(r"\breplies\b"))
        if isinstance(replies_cell, Tag):
            rm = _INT_RE.search(replies_cell.get_text(" ", strip=True))
            if rm:
                replies = int(rm.group(0))

        discussions.append(
            ForumDiscussion(
                id=disc_id,
                forum_id=forum_id,
                course_id=course_id,
                course_shortname=course_shortname,
                forum_name=forum_name,
                title=title,
                author=author,
                created_at_raw=created_at_raw,
                last_post_at_raw=last_post_at_raw,
                replies=replies,
                pinned=pinned,
                url=f"https://ava.univesp.br/mod/forum/discuss.php?d={disc_id}",
            )
        )

    # Fallback if theme renders discussions without data-region="discussion-list-item"
    if not discussions:
        for link in soup.find_all("a", href=_DISCUSS_ID_RE):
            href = str(link["href"])
            m = _DISCUSS_ID_RE.search(href)
            if not m:
                continue
            disc_id = int(m.group(1))
            if disc_id in seen_ids:
                continue
            title = normalize_ws(str(link.get("title") or link.get_text(" ", strip=True)))
            if not title:
                continue
            seen_ids.add(disc_id)
            discussions.append(
                ForumDiscussion(
                    id=disc_id,
                    forum_id=forum_id,
                    course_id=course_id,
                    course_shortname=course_shortname,
                    forum_name=forum_name,
                    title=title,
                    url=f"https://ava.univesp.br/mod/forum/discuss.php?d={disc_id}",
                )
            )

    return discussions


def parse_forum_thread(discussion_id: int, url: str, html_text: str) -> ForumThread:
    """Parse `/mod/forum/discuss.php?d=<id>` into structured ForumThread with posts and links."""
    soup = BeautifulSoup(html_text, "lxml")

    title_el = (
        soup.select_one("h3.discussionname")
        or soup.select_one('[data-region-content="forum-post-core-subject"]')
        or soup.select_one("h2")
        or soup.select_one("h1")
    )
    thread_title = (
        normalize_ws(title_el.get_text(" ", strip=True))
        if isinstance(title_el, Tag)
        else f"Discussion {discussion_id}"
    )

    posts: list[ForumPost] = []
    for article in soup.select('article[data-region="post"]'):
        pid_raw = str(article.get("data-post-id") or "0")
        post_id = int(pid_raw) if pid_raw.isdigit() else 0

        subj_el = article.select_one('[data-region-content="forum-post-core-subject"], h3')
        subject = (
            normalize_ws(subj_el.get_text(" ", strip=True))
            if isinstance(subj_el, Tag)
            else thread_title
        )

        author = ""
        posted_at = ""
        header = article.find("header")
        if isinstance(header, Tag):
            author_link = header.find("a", href=re.compile(r"user/view\.php|user/profile\.php"))
            if isinstance(author_link, Tag):
                author = normalize_ws(author_link.get_text(" ", strip=True))
            time_el = header.find("time")
            if isinstance(time_el, Tag):
                posted_at = normalize_ws(time_el.get_text(" ", strip=True))

        content_el = article.select_one(
            '[data-region-content="forum-post-core"] .post-content-container, .posting'
        )
        if not isinstance(content_el, Tag):
            content_el = article

        # Extract meaningful links inside post content
        links: list[ResourceRef] = []
        seen_urls: set[str] = set()
        for a in content_el.find_all("a", href=True):
            href = str(a["href"]).strip()
            if is_ignored_chrome_url(href) or href in seen_urls or "mod/forum/discuss.php" in href:
                continue
            seen_urls.add(href)
            ltext = normalize_ws(a.get_text(" ", strip=True)) or href
            links.append(
                ResourceRef(
                    title=ltext,
                    url=href,
                    kind=classify_resource_url(href, ltext),
                )
            )

        body_lines = [
            normalize_ws(p.get_text(" ", strip=True))
            for p in content_el.find_all(["p", "li", "h4", "h5"])
            if normalize_ws(p.get_text(" ", strip=True))
        ]
        body_text = (
            "\n".join(body_lines)
            if body_lines
            else normalize_ws(content_el.get_text(" ", strip=True))
        )

        posts.append(
            ForumPost(
                id=post_id,
                subject=subject,
                author=author,
                posted_at_raw=posted_at,
                body_text=body_text,
                links=links,
            )
        )

    return ForumThread(
        discussion_id=discussion_id,
        title=thread_title,
        url=url,
        posts=posts,
    )

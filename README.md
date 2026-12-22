# univesp-cli

A secure, API-first, intelligently built command-line client for **AVA UNIVESP** (Moodle Workplace) written in Python 3.12.

Designed equally for **students in the terminal** (Rich tables, trees, colored deadlines, fast SQLite cache) and **automation / AI agents** (pure UTF-8 `--format json`, Obsidian-compatible `--format markdown`, semantic POSIX exit codes, strict stdout/stderr separation).

---

## Features

- **Domain-Aware Authentication (`auth login`, `status`, `logout`):**
  - Automatic route detection mirroring `ava.univesp.br/custom/univesp_login.php` (`@aluno.univesp.br` -> SimpleSAMLphp SSO via `login.univesp.br`; CPF/external emails -> local Moodle login).
  - Encrypted session cache at rest (Fernet AES+HMAC, atomic `0600` writes, OS Keyring master key when available, automatic TTL expiry and transparent single-retry re-auth).
  - Never accepts plaintext passwords on CLI flags (supports OS Keyring, `$UNIVESP_USERNAME`/`$UNIVESP_PASSWORD`, interactive `getpass`, or `--password-stdin`).
- **API-First with Resilient DOM Parsers:**
  - Uses Moodle Workplace's native JSON endpoints (`core_courseformat_get_state`, `core_course_get_enrolled_courses_by_timeline_classification`, `core_calendar_*`, `message_popup_*`, `core_message_*`, `core_user_*`) wherever enabled.
  - Parses gradebooks, announcements (*Avisos*), pages, quizzes, and certificates via BeautifulSoup4 + `lxml`.
- **Smart Course Resolver:** Pass numeric course IDs (`20129`), discipline codes (`DPA005`, `mmb002`), or accent-insensitive name substrings (`acessibilidade`, `matematica`).
- **Course Materials, Vault Diff & Obsidian Export:**
  - Scan course pages to extract YouTube videoaulas (paired with *Audiodescrição* and *Slides de Apoio*), PDFs, REAs, and certificates.
  - Compare AVA materials directly against a local Obsidian vault (`courses diff DPA005 ~/vault/05 Projects/univesp/DPA005`).
  - Export full course snapshots to Obsidian-ready Markdown (`courses export`) or JSON.
- **Safe Downloads (`download cert|pdfs|transcripts`):**
  - Download official UNIVESP course certificate PDFs (with `%PDF-` header verification), lecture PDFs/slides (host allowlist + size caps + path-traversal protection), and deduplicated Portuguese YouTube VTT transcripts with Obsidian block IDs (`yt-dlp`).
- **Unified Daily Academic Briefing (`audit`):**
  - Single command aggregating active courses, pending activities, overdue/upcoming deadlines, unread notifications & messages, recent course notices, overview grades, and available certificates.

---

## Installation

```bash
# Standard install (with media extras for YouTube transcripts & PDF tools)
pip install -e ".[media]"

# Development install (adds pytest, respx, ruff, mypy)
pip install -e ".[media,dev]"
```

Both `univesp` and `univesp-cli` console entry points are installed on `PATH`.

---

## Quickstart

```bash
# 1. Authenticate (uses $UNIVESP_USERNAME / $UNIVESP_PASSWORD or interactive prompt)
univesp auth login --save-keyring
univesp auth status --check

# 2. Daily academic briefing
univesp audit
univesp --format markdown audit
univesp --format json audit | jq '.deadlines'

# 3. Inspect courses, structure, materials, and grades
univesp courses list
univesp courses list --filter allincludinghidden
univesp courses show DPA005
univesp courses show COM170 --pending-only
univesp courses materials DPA005 --section S7
univesp grades
univesp grades DPA005

# 4. Deadlines, calendar, notices, and inbox
univesp deadlines
univesp deadlines --month 2026-12
univesp notices
univesp notices DPA005 --read 238961
univesp inbox notifications --unread
univesp inbox messages

# 5. Compare against local Obsidian vault & download official artifacts
univesp courses diff DPA005 "/path/to/vault/05 Projects/univesp/Disciplina_Paulista_Acessibilidade_Inclusao_DPA005"
univesp courses export DPA005 --out ./DPA005_snapshot.md
univesp download cert DPA005 --out ./downloads
univesp download pdfs DPA005 --section S7 --out ./downloads/s7
univesp download transcripts DPA005 --section S8 --out ./downloads/transcripts

# 6. Cache control
univesp cache status
univesp cache clear
univesp --no-cache grades DPA005
```

---

## Security Model

See [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) for the complete architecture decision records (ADRs) and threat model. Key guarantees:

| Control | Implementation |
| :--- | :--- |
| **No CLI password exposure** | Password flags are intentionally omitted; use Keyring, env vars, masked prompt, or `--password-stdin`. |
| **Encrypted sessions at rest** | `session.enc` encrypted with Fernet (AES-128-CBC + HMAC-SHA256) using atomic `0600` temp-file replacement inside a `0700` XDG state dir. |
| **Zero-leak logging** | `RedactingFilter` scrubs passwords, `sesskey`, `MoodleSession`, `SimpleSAML`, `SAMLResponse`, and `AuthState` even under `-v` debug mode. |
| **Per-hop SSRF & cookie guard** | `follow_redirects=False` with explicit per-hop host validation; session cookies are pinned strictly to `ava.univesp.br` and never sent to external/CDN hosts. |
| **Path-traversal & size guards** | Downloaded filenames are sanitized and verified with `Path.resolve().is_relative_to(dest_dir)`; streaming downloads enforce `UNIVESP_MAX_DOWNLOAD_BYTES` (default 100 MiB). |
| **Fail-closed bot/SSO detection** | CAPTCHA/Turnstile and Microsoft Entra SSO routes fail closed with explicit actionable errors (`ExitCode.AUTH_ERROR = 2`). |

---

## Exit Codes

| Code | Meaning |
| ---: | :--- |
| `0` | Success |
| `1` | Generic unexpected error |
| `2` | Authentication / session / CAPTCHA error |
| `3` | Network / timeout / HTTP 5xx error |
| `4` | Requested resource not found |
| `5` | Security boundary violation (disallowed host, non-HTTPS, path traversal, size cap) |
| `6` | Moodle AJAX API or HTML parse error |
| `7` | Ambiguous fuzzy course query |

---

## Configuration Environment Variables

- `UNIVESP_USERNAME` / `UNIVESP_PASSWORD` — non-interactive credentials fallback
- `UNIVESP_STATE_DIR` / `UNIVESP_CACHE_DIR` / `UNIVESP_CONFIG_DIR` — override XDG directories
- `UNIVESP_TIMEOUT` (default `25.0`), `UNIVESP_CONNECT_TIMEOUT` (default `12.0`), `UNIVESP_MAX_RETRIES` (default `3`)
- `UNIVESP_SESSION_TTL` (default `43200` seconds / 12h)
- `UNIVESP_MAX_DOWNLOAD_BYTES` (default `104857600` / 100 MiB)
- `UNIVESP_NO_CACHE=1` — disable SQLite read-through cache globally

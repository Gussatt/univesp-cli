# Architecture & Design Decisions (`univesp-cli`)

This document records the key architectural decisions (ADRs), component boundaries, and security threat model behind `univesp-cli`.

---

## System Overview

`univesp-cli` uses a **strict layered hexagonal architecture** separating security primitives, HTTP transport & authentication, Moodle JSON/DOM parsing, business services & caching, and CLI presentation:

```text
CLI Layer (cli/)             Typer commands, Rich tables/trees, JSON/Markdown formatters, exit codes
        │
        ▼
Service Layer (services/)    AvaService (facade + smart course resolver), AuditService, DownloadService,
        │                    ObsidianExporter, LocalCache (SQLite TTL)
        ├──────────────────────────────┐
        ▼                              ▼
Parser Layer (parsers/)      Transport Layer (transport/)
  - course_state.py (JSON)     - AvaTransport (SAML/local auth, auto-reauth, Moodle AJAX)
  - events_and_inbox.py        - SafeHttpClient (httpx, per-hop redirect guard, backoff retries)
  - grades.py (HTML DOM)               │
  - forums.py (HTML DOM)               ▼
  - page_content.py (HTML)   Security Layer (security/)
                               - EncryptedSessionStore (Fernet AES+HMAC, atomic 0600)
                               - CredentialStore (Keyring -> Env -> Prompt/stdin, SecretStr)
                               - url_guard (HTTPS-only, SSRF/host allowlist, path confinement)
                               - redaction (secret-scrubbing logging filter)
```

---

## Architecture Decision Records (ADRs)

### ADR-001: Python 3.12 with Strict Static Typing (`mypy --strict`) & Pydantic v2
- **Decision:** Build in Python 3.12 using `httpx`, `typer`, `rich`, `pydantic` v2, `beautifulsoup4`/`lxml`, `cryptography`, `keyring`, and `platformdirs`.
- **Rationale:**
  - Academic workflows around UNIVESP naturally bridge HTTP scraping, PDFs (`pypdf`), YouTube subtitle extraction (`yt-dlp`), and Obsidian Markdown synthesis.
  - Pydantic v2 validates semi-structured Moodle AJAX JSON at runtime and guarantees consistent `--format json` output schemas across every command.
  - `mypy --strict` + `ruff` (including Bandit security rules `S*`) enforce compile-time-like discipline.

### ADR-002: API-First, DOM-Fallback Data Extraction
- **Decision:** Prefer Moodle Workplace's native authenticated AJAX web services (`/lib/ajax/service.php`) wherever enabled, falling back to semantic `BeautifulSoup4` + `lxml` DOM parsers only for views where UNIVESP disables Moodle web services.
- **Discovery & Mapping:**
  - **JSON AJAX (fast, schema-stable):**
    - `core_course_get_enrolled_courses_by_timeline_classification` (supports `inprogress`, `all`, `allincludinghidden`, `past`, `future`, `hidden`)
    - `core_courseformat_get_state` — returns the entire course section tree (including Moodle 4.x delegated subsections like COM170's Quinzenas → Módulos) **and** per-activity `completionstate` (`0`/`1`/`2`/`3`) without scraping course HTML.
    - `core_calendar_get_action_events_by_timesort`, `core_calendar_get_calendar_upcoming_view`, `core_calendar_get_calendar_monthly_view`
    - `message_popup_get_popup_notifications`, `core_message_get_conversations`, `core_message_get_conversation_messages`
    - `core_user_get_users_by_field`, `core_course_search_courses`
  - **HTML DOM Parsers (where UNIVESP returns `servicenotavailable` on AJAX):**
    - Overview & per-course user gradebooks (`/grade/report/overview/index.php`, `/grade/report/user/index.php`) — parsed dynamically by column header semantics so both 7-column weighted tables (e.g. DPA005) and 3-column compact tables (e.g. MMB002/INT100/SOC100) parse identically.
    - Forum announcements and discussion threads (`/mod/forum/view.php`, `/mod/forum/discuss.php`)
    - Course pages (`/mod/page/view.php`) — pairs embedded YouTube iframes with nearby titles, *Audiodescrição*, and *Slides de Apoio* links.
    - Quizzes (`/mod/quiz/view.php`) and course certificates (`/mod/coursecertificate/view.php` → `/admin/tool/certificate/view.php?code=...`).

### ADR-003: Domain-Aware UNIVESP Authentication with Fail-Closed Controls
- **Decision:** Mirror `ava.univesp.br/custom/univesp_login.php`'s client-side domain routing table in `detect_auth_route()`.
  - `@aluno.univesp.br` → SimpleSAMLphp flow (`ava.univesp.br/custom/univesp_saml.php` → `login.univesp.br` → `SAMLResponse` POST to `ava.univesp.br/auth/mo_saml/index.php`).
  - CPF / external email → local Moodle form POST to `/login/index.php`.
  - `@univesp.br` / academic Microsoft Entra SSO domains → fail closed with clear message (interactive browser OAuth required).
- **Fail-Closed Policy:** Any CAPTCHA/Turnstile/reCAPTCHA marker aborts immediately with `BotCheckError` (`ExitCode.AUTH_ERROR`). The CLI never attempts anti-bot bypasses.
- **Session Recovery:** `AvaTransport` performs at most **one** transparent session refresh when Moodle rejects an expired `sesskey` or redirects to `/custom/univesp_login.php`, preventing infinite re-auth loops or account lockouts.

### ADR-004: Encrypted Session Persistence at Rest + Resilient Backoff Transport
- **Decision:** Persist session cookies (`ava.univesp.br`-pinned only) + `sesskey` + `userid` encrypted with `cryptography.fernet.Fernet` (AES-128-CBC + HMAC-SHA256) in `$XDG_STATE_HOME/univesp-cli/session.enc`, paired with exponential backoff + jitter retries in `SafeHttpClient`.
- **Rationale:**
  - Live testing revealed `login.univesp.br` occasionally exhibits transient `ConnectTimeout` stalls. Caching the authenticated session eliminates redundant IdP round-trips on every CLI invocation (cutting typical warm command latency from ~5s down to <100ms with SQLite cache).
  - The Fernet master key is stored in the OS Keyring when available, falling back to a `0600` keyfile inside a `0700` state directory written atomically via `tempfile.mkstemp` + `os.fchmod(0o600)` + `os.fsync` + `os.replace`.

### ADR-005: Per-Hop Redirect Validation & Cookie Isolation (`follow_redirects=False`)
- **Decision:** Disable automatic redirect following in `httpx.Client` and implement an explicit redirect loop that runs `url_validator(next_url)` before every hop, plus a separate cookie-free `httpx.Client` for non-`ava.univesp.br` asset downloads.
- **Threat Mitigated:** Prevents SSRF (blocks non-HTTPS schemes, raw IP literals including `127.0.0.1` and `169.254.169.254`, `.local`/`.internal` hosts, and embedded `user:pass@` userinfo) and prevents `MoodleSession` cookies from leaking if an AVA link redirects to an external domain or CDN (`assets.univesp.br`, third-party publishers).

### ADR-006: Read-Through SQLite TTL Cache Separated from Auth State
- **Decision:** Store non-sensitive academic metadata (courses, course structure, grades, parsed pages, notices) in `$XDG_CACHE_HOME/univesp-cli/cache.sqlite3` with per-namespace TTLs (120s–3600s), bypassable via `--no-cache` or `UNIVESP_NO_CACHE=1`.
- **Rationale:** Separates ephemeral cache (`XDG_CACHE_HOME`) from sensitive auth state (`XDG_STATE_HOME`), prevents hammering UNIVESP's Moodle servers, and makes iterative workflows (`courses show` → `courses page` → `courses diff`) instantaneous.

### ADR-007: Agent-First & Human-Friendly CLI Contract
- **Decision:**
  - Every read command supports `--format table|json|markdown`.
  - Pure data goes strictly to `stdout`; warnings, diagnostics, and redacted debug logs go to `stderr`.
  - Semantic exit codes (`0`..`7`) allow shell scripts, cron jobs, and AI agents to branch deterministically without grepping error strings.
  - Read-only by default: no command mutates Moodle state (quiz submissions, forum posts, or completion toggles), ensuring `univesp audit` is 100% safe to run unattended.

# univesp-cli

CLI for pulling courses, grades, deadlines, announcements, and course materials from [AVA UNIVESP](https://ava.univesp.br).

Built in Python 3.12. Talks directly to AVA's Moodle AJAX endpoints where available and parses HTML only for pages where Moodle web services are disabled (gradebooks, forums, course pages, quizzes, certificates). Everything is read-only.

## Install

Requires Python 3.12+.

```bash
git clone https://github.com/Gussatt/univesp-cli.git
cd univesp-cli
pip install -e .
```

Include `yt-dlp` and `pypdf` if you want YouTube transcript downloads:

```bash
pip install -e ".[media]"
```

This installs both `univesp` and `univesp-cli` on your `PATH`.

## Auth

```bash
univesp auth login
```

`@aluno.univesp.br` accounts go through UNIVESP's SimpleSAMLphp flow (`login.univesp.br`). CPF and external email accounts use Moodle's local login. Microsoft Entra SSO accounts (`@univesp.br` and staff/tutor subdomains) are not supported because they require interactive browser OAuth.

There is no `--password` flag. Pass credentials via:
- Interactive prompt (`univesp auth login`)
- OS keyring (`univesp auth login --save-keyring`)
- Environment variables (`UNIVESP_USERNAME`, `UNIVESP_PASSWORD`)
- Standard input (`univesp auth login -u 20000001@aluno.univesp.br --password-stdin`)

Check or clear the cached session:

```bash
univesp auth status --check
univesp auth logout
```

## Usage

Anywhere a command takes a `<course>`, you can pass the Moodle course ID (`20129`), the discipline code (`DPA005`), or part of the name (`matematica`).

### Courses, pages, and grades

```bash
univesp courses list
univesp courses list --filter allincludinghidden
univesp courses show DPA005
univesp courses show COM170 --pending-only
univesp courses page 292636
univesp courses quiz 292653
univesp courses materials DPA005 --section S7
univesp grades
univesp grades DPA005
```

### Deadlines, notices, and inbox

```bash
univesp deadlines
univesp deadlines --month 2026-12
univesp notices
univesp notices DPA005 --read 238961
univesp inbox notifications --unread
univesp inbox messages
univesp inbox messages --read 166016
```

### Daily summary

Pulls active courses, pending activities, deadlines, unread inbox counts, recent notices, grades, and available certificates in one shot:

```bash
univesp audit
univesp -f markdown audit
univesp -f json audit | jq '.deadlines'
```

### Downloads, export, and local diff

```bash
# Official certificate PDF (checks %PDF- header)
univesp download cert DPA005 --out ./downloads

# PDFs and slides from a course or section
univesp download pdfs DPA005 --section S7 --out ./downloads/s7

# Portuguese YouTube subtitles via yt-dlp -> timestamped Markdown
univesp download transcripts DPA005 --section S8 --out ./downloads/transcripts

# Export a course overview to Markdown (YAML frontmatter, no H1) or JSON
univesp courses export DPA005 --out ./DPA005.md

# Check which AVA videos and PDFs are missing from local Markdown folders
univesp courses diff DPA005 ./notes/DPA005 ./summaries/DPA005
```

### Output formats and cache

All read commands accept `-f table` (default), `-f json`, or `-f markdown`. Data goes to `stdout`, errors and `-v` debug logs go to `stderr`.

Responses are cached in a local SQLite database (`~/.cache/univesp-cli/cache.sqlite3`) with short per-endpoint TTLs so repeated lookups don't hit AVA every time.

```bash
univesp --no-cache grades DPA005
univesp cache status
univesp cache clear
```

## Notes on security and storage

- Session cookies and `sesskey` are encrypted at rest with Fernet (`~/.local/state/univesp-cli/session.enc`, mode `0600` inside a `0700` directory). The key is stored in the OS keyring when available, or in a `0600` keyfile on headless Linux.
- Redirects are checked hop-by-hop (`follow_redirects=False`). Auth requests only talk to `ava.univesp.br` and `login.univesp.br`. Downloads default to `*.univesp.br` (override with `--allow-external`), never send AVA cookies to other hosts, sanitize filenames against path traversal, and cap file size at 100 MiB.
- Debug logging (`-v`) redacts passwords, `sesskey`, `MoodleSession`, `SimpleSAML`, and `SAMLResponse`.
- If a login page shows a CAPTCHA or anti-bot check, the CLI stops with exit code `2`.

More design notes are in [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

## Environment variables

| Variable | Default | Purpose |
| :--- | :--- | :--- |
| `UNIVESP_USERNAME` | — | Student email or CPF |
| `UNIVESP_PASSWORD` | — | Account password |
| `UNIVESP_STATE_DIR` | XDG state dir | Where encrypted session files live |
| `UNIVESP_CACHE_DIR` | XDG cache dir | Where `cache.sqlite3` lives |
| `UNIVESP_TIMEOUT` | `25.0` | HTTP read timeout (seconds) |
| `UNIVESP_CONNECT_TIMEOUT` | `12.0` | HTTP connect timeout (seconds) |
| `UNIVESP_MAX_RETRIES` | `3` | Retry count on timeouts / 5xx |
| `UNIVESP_SESSION_TTL` | `43200` | Session cache TTL (seconds) |
| `UNIVESP_MAX_DOWNLOAD_BYTES` | `104857600` | Max single download size (100 MiB) |
| `UNIVESP_NO_CACHE` | `0` | Set to `1` to disable SQLite cache |

## Exit codes

- `0` OK
- `1` Generic error
- `2` Auth, session, or CAPTCHA error
- `3` Network or timeout error
- `4` Resource not found
- `5` Security policy violation (disallowed host, non-HTTPS, path traversal, size limit)
- `6` Moodle API or HTML parse error
- `7` Ambiguous course match

## Development

```bash
pip install -e ".[media,dev]"
ruff check src tests
mypy src
pytest            # offline unit tests
pytest -m live    # live smoke test against ava.univesp.br
```

## License

MIT

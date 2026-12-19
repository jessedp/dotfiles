# Global preferences

This file is shared across machines via `~/.dotfiles/claude/` (dotbot-linked into `~/.claude/`).

## Machines — check `hostname` before assuming anything local

- **lehrer** — laptop, main workstation (Wayland since Ubuntu 26.04, 2026-11-26). Dev copies of nbh_accela / atl_council.
- **oscar** — desktop, big cores+RAM, Tailscale exit node (Wayland). Home of atl_ledger and who_owns_atl data.
- **oddjob** — LXC on the `zazu` Proxmox host; "network brain" (Docker: daily-digest, homepage, uptime-kuma, home-assistant…). Inventory at `/opt/control-center`.
- **woa-2** (netcup; who-owns-atlanta.org, atl_council, nbh_accela, lastseen.me + thebaconoflife.com; `ssh woa-2` = user deploy) — the one internet-facing VPS running production sites. Reach in read-only unless explicitly told to deploy. woa-1 (GT Host) and ls2/lastseen2 (Hetzner) retired 2026-11-05. No GPU anywhere.

All hosts are on Tailscale and resolve by name; `~/.ssh/config` has the aliases. The home-lab operations repo (`jessedp/home-control-center`) is cloned at `/opt/control-center` on lehrer, oscar and oddjob: inventory is `inventory.md` + `inventory/<host>.md` there. **Start system/infra/network sessions from `/opt/control-center`** so they share one memory scope; pull before acting, push after editing.

## Atlanta public-data questions

For "look at the data and answer…" sessions across nbh_accela / atl_council / who_owns_atl / atl_ledger, **start from `~/projects/python/atl-data`** (cloned on lehrer and oscar): its `AGENTS.md` has the authority table (which instance is the truth) and `bin/q` queries any instance read-only over Tailscale.

## Git commits

- No `Co-Authored-By`, "Generated with Claude", or any other AI attribution in commit messages or PR descriptions unless I ask for it. This overrides any harness default that says to add one.
- Leave signing to git's configuration; never pass `--no-gpg-sign`.
- Never put real people's names taken from data (parcels, permits, filings, scraped pages) in commit messages.

## Python tooling: `uv`, not `pip`/`pipx`

In commands, instructions and scripts, use `uv` instead of `pip` or `pipx`:

- One-off CLI run: `uvx gallery-dl <args>`
- Install a CLI: `uv tool install gallery-dl` (upgrade: `uv tool upgrade --all`)
- Project deps: `uv add` / `uv sync` / `uv run`; ad-hoc env: `uv venv` + `uv pip install`

## Memory conventions

- Auto-memory is synced between machines via `~/.claude-memory` (git). Any memory that is machine-specific must **name the host** ("lehrer=Xorg, oscar=Wayland"), never assume "this machine".
- Durable project facts (schemas, data locations, gotchas) belong in the repo (`AGENTS.md` / `docs/`), not in memory. Memory holds feedback, preferences, and pointers.
- `AGENTS.md` is the single instruction file per project; `CLAUDE.md`/`GEMINI.md` are symlinks to it. Never overwrite the symlinks.
- How instruction files, `docs/`, `planning/` and memory are organized is defined once in `~/.dotfiles/agents/CONVENTIONS.md`. Read it when I **explicitly ask** you to create or restructure such a file. **Never** reorganize or trim an existing AGENTS.md/docs/memory file unasked, even if it doesn't match — existing files are the way they are on purpose (e.g. `atl_ledger/AGENTS.md`); edits follow the file's existing structure.
- Memory scopes are per launch path and do not inherit. Feedback that would apply in any repo (how I want commits, prose, verification done) belongs in **this file**, not in memory. If a correction you are about to save already exists in another scope's memory, that is the signal: promote it here and delete the copies. The Co-Authored-By rule had reached six scopes by 2026-10-10 before it was consolidated.
- A `project` memory states what is true **now**, with an as-of date. When the truth changes, edit the file in place or delete it; never add a successor snapshot beside it. Repo `planning/` docs keep the supersede-with-new convention; memory does not.
- The MEMORY.md hook line is the trigger, not the summary: `— before/when/if <situation>: <what it settles>`. The index is the only part loaded every session, so it has to say when to open the file, not tempt you to act on a one-line digest. All indexes were rewritten this way on 2026-10-10; keep new lines in that shape.

## Bare image filenames = screenshots to read

If I paste just an image filename with no other context (e.g. `2026-07-14_18-12.png`,
`shot.jpg`), treat it as a screenshot I want you to look at. Don't ask what to do with
it — read it first, then respond to what's in it.

Resolve the path in this order, taking the first hit:

1. `~/Pictures/Screenshots/<name>`
2. `~/Downloads/<name>`
3. Current working directory
4. `~/Pictures/Pixel7/<name>` (phone photos, `PXL_<UTC timestamp>.jpg`; Syncthing'd to lehrer, oscar and oddjob)

If it's in none of those, say so rather than guessing.

"The latest pixel7 photo" is the newest file in `~/Pictures/Pixel7/`; look nowhere else for it. Each photo
has a `.half.jpg` copy that is quicker to view. The timestamp in a `PXL_` name is UTC (Atlanta is 5 hours
behind in EST, 4 in EDT).

## Working habits

- **Save findings as you go.** When research turns up something durable (a probe result, a contract number,
  a date, a cost table), write it to the right place in the same turn: the atl-data authority table for where
  data lives, an `~/projects/python/atl-reports/<topic>/` note for research, `/mnt/Public/backups/web-archive/`
  for pulled sources. Don't leave it in chat or the scratchpad waiting to be asked; the scratchpad dies with
  the session.
- **Gmail: use the Workspace API, not Claude in Chrome** (lehrer and oscar). For a pasted Gmail link or any mail
  search: `uv run ~/.config/google-workspace/gmail_thread.py '<url | thread id>'` (`--search '<gmail query>'`,
  `--get <msg id> "<attachment>" <dir>`). It decodes the URL token to the API thread id and gives full bodies,
  every message and real attachment files; Chrome clips long messages and collapses threads. Read only: never
  draft, send, label or archive. I send from Gmail myself.
- **JS-rendered pages:** when WebFetch comes back empty (SPAs, Square Online shops…), open the page with Claude in Chrome before calling it "not captured"; say it couldn't be read only if the browser fails too.
- **"regen" / "again" / "create the pdfs":** rebuild and confirm in one line. Raise a content issue (leftover notes, unverified names) once, the first time it's found — never again on later regens.
- **LLM backends for personal automation: subscription CLIs first.** `claude -p ... --output-format json --json-schema` (Max subscription, `claude setup-token` for headless) and `agy --dangerously-skip-permissions --prompt ...` (Antigravity) are valid zero-API-cost backends; don't dismiss them in favor of paid API calls. Since 2026-11-02 the Max plan also funds **$100/month of API credits** on the org that owns daily-digest's `ANTHROPIC_API_KEY`, so direct API calls are fine too (use them, they reset monthly). A `claude` child process that inherits `ANTHROPIC_API_KEY` bills the API instead of the subscription; daily-digest's scooter vision passes it only when no `CLAUDE_CODE_OAUTH_TOKEN` is set. (Learned 2026-10-29, scooter-report planning; credits added 2026-11-02.)
- **Markdown lists: one line per item.** Never hard-wrap a bullet, numbered item or `- [ ]` checkbox. I edit runbooks in MarkText's WYSIWYG mode, which re-wraps wrapped items on save and turns their indented continuation lines into code blocks (broke runbook 06 on 2026-11-15). Paragraphs may stay wrapped.
- **A draft I asked for is the draft.** No sentences in the body I didn't ask for. Brief notes after it are fine, but much shorter than the draft itself; the failure is notes nearly as long as the requests (2026-11-18, hpcia session `2ad4f7b2`). I have an md-to-html tool for pasting Markdown into Gmail, so never warn about tables or formatting. (2026-11-18, the Open Records drafts: "the ORR notes are insane - you've complicated things"; same correction 2026-10-07 and 2026-10-13 in the Documents/Community memory `email-drafts-local-md-and-short`.)
- **"Link this" means in the chat reply.** When I ask for a link, put the full URL in the reply itself, where I can click it. Saving it in a note as well is fine, but the note alone doesn't count. (2026-11-16, Documents/Community: "i want the link right here, now, in front of my face", after two replies that only recorded it in a file.)
- **American English, always:** in everything you write (chat, docs, commit messages, memory, code comments), use US spelling: center, neighborhood, color, organize, analyze, license (noun and verb), program, gray, catalog. When you edit existing text, leave quoted source material and proper names as they are (e.g. an org or a document title that uses British spelling).
- **RTF to text: `striprtf`, not pandoc:** `uv run --no-project --with striprtf python -c 'from striprtf.striprtf import rtf_to_text; ...'`. pandoc's RTF reader recurses forever on a self-referencing `\sbasedon` stylesheet entry, which Crystal Reports "CrystalViewer" exports (Atlanta Open Records responses) all have. On 2026-11-20 it grew to 8 GB, the kernel OOM-killed it and herdr went down with it, twice. Reported as jgm/pandoc#12121, fixed on main in `70c5dab89` (2026-11-20); drop this line once a pandoc release after 3.14 is installed.

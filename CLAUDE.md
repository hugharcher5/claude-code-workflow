# Personal Claude Kit — repo instructions

This file governs work done *inside this repo* (maintaining the kit itself). The short always-on file loaded into every other project is `~/.claude/CLAUDE.md`, installed by `scripts/install_global.sh` — see `README.md`.

## Rules for editing this repo

- `rewire/` is deliberate and manual. Never write to it from a script or on Claude's own initiative — only when the user directly asks, and only after a correction has been seen twice (see `compiled/corrections.md`).
- `compiled/` is personal, git-ignored, and never committed; `templates/compiled/` holds the blank public versions. It holds corrections and courtroom records only; general memory is Claude Code's built-in auto memory.
- `raw/` is git-ignored and never rewritten — treat it as read-only source material.
- Never put employer data, employer API keys, work database config, company content, or company memory in this repo. This kit must work identically dropped into any unrelated project.
- Never put project-specific secrets or database credentials here. Those belong in that project's own `.env` and project-local skill/router — see `compiled/decisions/` only if a boundary decision about this needs recording.
- Vendor skills (`.claude/skills/humanizer/`, `.claude/skills/ui-ux-pro-max/`) are copied in unmodified from upstream. Personal routing rules for them live in `.claude/skills/model-router/` and `~/.claude/CLAUDE.md`, not inside the vendor files, so upstream updates never conflict with personal rules.

## The eleven features

1. ~60-word voice (85 hard cap) — `rewire/voice.md`, `.claude/skills/brevity-check/`
2. Learn from corrections — `compiled/corrections.md`, `.claude/skills/learn-from-correction/`
3. Sources on request — `rewire/sources.md`, `.claude/skills/sources-on-request/`
4. Safe secret installation — `scripts/set_secret.sh`, `.claude/skills/install-secret/`
5. UI/UX Pro Max — `.claude/skills/ui-ux-pro-max/` (vendor, unmodified)
6. Humanizer — `.claude/skills/humanizer/` (vendor, unmodified)
7. Courtroom — `.claude/skills/courtroom-mode/`, records under `compiled/courtroom/`
8. Model recommendation (smart suggest) — `.claude/skills/model-router/`
9. Coding gate — `rewire/coding-gate.md`, `.claude/skills/coding-gate/`, hard-enforced via `scripts/enforce_coding_gate.py`
10. Public APIs for data — `.claude/skills/public-apis/`
11. MarkItDown (anything to Markdown) — `.claude/skills/markitdown/`

Supabase and Hermes are intentionally omitted from this kit.

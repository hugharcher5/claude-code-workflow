#!/usr/bin/env python3
"""PreToolUse hook: hard-enforces the coding gate (Feature 11, rewire/coding-gate.md).

Blocks Edit/Write/NotebookEdit, and Bash commands that change files, unless
the user's most recent message contains an explicit go-ahead. A message that
asks for a plan ("yes plan a fix") is not a go-ahead unless it also carries a
strong approval phrase. Mirrors enforce_brevity.py's approach: regex-gated,
transcript-driven, fail-open on missing/unreadable data.
"""
from __future__ import annotations

import json
import re
import shlex
import sys
from pathlib import Path

GATED_TOOLS = {"Edit", "Write", "NotebookEdit"}

# A message asking for a plan only counts as approval with one of these.
PLAN_REQUEST_RE = re.compile(r"\bplan\b", re.IGNORECASE)
STRONG_APPROVAL_RE = re.compile(
    r"\b(go ahead|go for it|proceed|do it|ship it|lgtm|approved?|"
    r"start (coding|building)|build it|make the changes?|implement it|"
    r"commit|push|merge)\b",
    re.IGNORECASE,
)

# --- Bash classification -----------------------------------------------------

# Paths Claude may write to without a go-ahead.
SCRATCH_PREFIXES = ("/tmp/", "/dev/", "/proc/self/")

SAFE_REDIRECT_RE = re.compile(r"\d?>&\d|&>\s*/dev/null|\d?>>?\s*/dev/null")
REDIRECT_RE = re.compile(r"(?<![=<>-])\d?>>?\|?\s*(\"[^\"]*\"|'[^']*'|[^\s;&|)]+)")
SEGMENT_SPLIT_RE = re.compile(r"&&|\|\||;|\||\n|\$\(|`|\(|\)")

# Commands that change files whenever they get a non-scratch path argument.
FILE_COMMANDS = {
    "rm", "rmdir", "mv", "cp", "mkdir", "touch", "ln", "chmod", "chown",
    "truncate", "dd", "install", "unlink", "tee", "patch", "rsync",
}
GIT_WRITE_RE = re.compile(
    r"\bgit\s+(-C\s+\S+\s+)?(commit|push|add|rm|mv|reset|checkout|switch|merge|"
    r"rebase|stash|restore|clean|cherry-pick|revert|tag|apply|am|pull|"
    r"branch\s+-[dDmMf])\b"
)
INPLACE_RE = re.compile(r"\b(sed|perl|ruby)\b[^;&|\n]*\s-[a-zA-Z]*i")
PKG_RE = re.compile(
    r"\b(npm|pnpm|yarn|bun|pip3?|uv|poetry|cargo|go)\s+(install|add|remove|"
    r"uninstall|i|rm|get)\b"
)
INTERPRETER_RE = re.compile(r"\b(python3?|node|ruby|perl|bash|sh|zsh|deno)\b")
INLINE_CODE_RE = re.compile(r"\s(-c|-e|-)\s|<<")
CODE_WRITE_RE = re.compile(
    r"write_text|write_bytes|\.write\(|open\([^)]*['\"][wax]\+?b?['\"]|"
    r"\bunlink\b|rmtree|os\.remove|\.rename\(|\.replace\(\s*['\"]?/|"
    r"mkdir|shutil\.|subprocess|os\.system|writeFile|appendFile|fs\.rm|"
    r"[^<]>{1,2}\s*[^\s&=]",
)


def _is_scratch(path: str) -> bool:
    path = path.strip("'\"")
    return path.startswith(SCRATCH_PREFIXES) or "/scratchpad" in path


def _redirect_writes(command: str) -> bool:
    stripped = SAFE_REDIRECT_RE.sub(" ", command)
    for match in REDIRECT_RE.finditer(stripped):
        if not _is_scratch(match.group(1)):
            return True
    return False


def _file_command_writes(segment: str) -> bool:
    try:
        tokens = shlex.split(segment, comments=False, posix=True)
    except ValueError:
        tokens = segment.split()
    while tokens and ("=" in tokens[0] or tokens[0] in {"sudo", "xargs", "env", "nohup", "time"}):
        tokens = tokens[1:]
    if not tokens or Path(tokens[0]).name not in FILE_COMMANDS:
        return False
    args = [t for t in tokens[1:] if not t.startswith("-")]
    if Path(tokens[0]).name == "tee" and not args:
        return False
    return not args or not all(_is_scratch(a) for a in args)


def bash_changes_files(command: str) -> bool:
    """True when a Bash command plausibly modifies files outside scratch space."""
    if not command.strip():
        return False
    if GIT_WRITE_RE.search(command) or PKG_RE.search(command):
        return True
    if INPLACE_RE.search(command):
        return True
    if INTERPRETER_RE.search(command) and INLINE_CODE_RE.search(command):
        body = command.split("<<", 1)[-1] if "<<" in command else command
        if CODE_WRITE_RE.search(SAFE_REDIRECT_RE.sub(" ", body)):
            return True
        command = command.split("<<", 1)[0]  # heredoc body checked above
    if _redirect_writes(command):
        return True
    return any(_file_command_writes(seg) for seg in SEGMENT_SPLIT_RE.split(command))


def is_approval(user_text: str) -> bool:
    if PLAN_REQUEST_RE.search(user_text) and not STRONG_APPROVAL_RE.search(user_text):
        return False
    return bool(APPROVAL_RE.search(user_text) or STRONG_APPROVAL_RE.search(user_text))

APPROVAL_RE = re.compile(
    r"\b(go ahead|go for it|approved?|proceed|do it|do that|make (the|that|those) "
    r"changes?|make it|build it|ship it|confirmed|sounds good|lgtm|correct|"
    r"yes|yep|yeah|yup|sure|ok(ay)?|please proceed|start coding|start building|"
    r"just (write|make|do|build|create)|(write|make|create) (it|them)|(write|make|create|do)\b[^.?!\n]{0,30}\blm ?\d+)\b",
    re.IGNORECASE,
)
SYSTEM_REMINDER_RE = re.compile(r"<system-reminder>.*?</system-reminder>", re.S)


def load_transcript(path: str) -> list[dict]:
    p = Path(path)
    if not p.exists():
        return []
    entries = []
    for line in p.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            entries.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return entries


def text_blocks(entry: dict) -> list[str]:
    content = entry.get("message", {}).get("content", "")
    if isinstance(content, str):
        return [content]
    if isinstance(content, list):
        return [
            b.get("text", "")
            for b in content
            if isinstance(b, dict) and b.get("type") == "text"
        ]
    return []


# Harness-generated "user" turns that are not the human speaking. Skipping them
# means one go-ahead covers the whole task until the user sends a new message.
AUTOMATED_PREFIXES = (
    "stop hook feedback", "stop hook blocking", "tool loaded",
    "[system notification", "<task-notification", "[request interrupted",
)


def last_user_text(entries: list[dict]) -> str:
    for entry in reversed(entries):
        if entry.get("type") != "user" or entry.get("isMeta"):
            continue
        text = SYSTEM_REMINDER_RE.sub("", "\n".join(text_blocks(entry))).strip()
        if not text or text.lower().startswith(AUTOMATED_PREFIXES):
            continue
        return text
    return ""


def deny(reason: str) -> None:
    print(json.dumps({
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": reason,
        }
    }))


def main() -> int:
    raw = sys.stdin.read()
    try:
        payload = json.loads(raw) if raw.strip() else {}
    except json.JSONDecodeError:
        return 0

    tool = payload.get("tool_name")
    if tool == "Bash":
        command = (payload.get("tool_input") or {}).get("command", "")
        if not bash_changes_files(command):
            return 0
    elif tool not in GATED_TOOLS:
        return 0

    transcript_path = payload.get("transcript_path")
    if not transcript_path:
        return 0

    entries = load_transcript(transcript_path)
    if not entries:
        return 0

    user_text = SYSTEM_REMINDER_RE.sub("", last_user_text(entries))
    if not user_text.strip():
        return 0  # nothing to check against - fail open

    if is_approval(user_text):
        return 0

    what = "this shell command changes files" if tool == "Bash" else "editing files"
    deny(
        f"Coding gate (rewire/coding-gate.md): {what}, and there is no explicit "
        "go-ahead in the user's last message. Lay out the plan in plain text and "
        "wait for confirmation (e.g. 'go ahead', 'yes', 'do it'). Read-only "
        "commands and scratchpad writes are allowed."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())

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
import os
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

# --- Project exemption (user-approved 17 Dec 2026) ----------------------------
# The forensic accounting team runs autonomously: its subagents can never carry the user's
# go-ahead, so the whole project is outside the plan-first gate (files, Bash, git).
# The destructive-command check below still applies everywhere.
# Economics team added 18 Dec 2026 (user decision: autonomous like forensics).
FORENSICS_ROOT = "/mnt/c/Users/user/finances/accounting-forensics"
ECONOMICS_ROOT = "/mnt/c/Users/user/finances/economics-team"
AUTONOMOUS_ROOTS = (FORENSICS_ROOT, ECONOMICS_ROOT)


def _norm(path: str, cwd: str) -> str:
    path = (path or "").strip("'\"")
    if not path:
        return ""
    if len(path) > 2 and path[1] == ":" and path[2] in "\\/":  # C:\Users\... -> /mnt/c/Users/...
        path = "/mnt/" + path[0].lower() + path[2:].replace("\\", "/")
    p = Path(os.path.expanduser(path))
    if not p.is_absolute() and cwd:
        p = Path(cwd) / p
    return os.path.normpath(str(p))


def in_forensics(path: str, cwd: str = "") -> bool:
    p = _norm(path, cwd)
    return any(p == r or p.startswith(r + "/") for r in AUTONOMOUS_ROOTS)


def forensics_session(payload: dict) -> bool:
    """True when the call comes from a session or subagent working in the forensics project."""
    cwd = payload.get("cwd") or ""
    if in_forensics(cwd):
        return True
    tp = (payload.get("transcript_path") or "").lower()
    return "accounting-forensics" in tp or "economics-team" in tp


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


# --- Destructive-command check (asks even after a go-ahead) -------------------

FORCE_PUSH_RE = re.compile(r"\bgit\s+(-C\s+\S+\s+)?push\b(?![^;&|\n]*--force-with-lease)[^;&|\n]*(\s--force\b|\s-[a-zA-Z]*f\b|\s\+\S)")
RESET_HARD_RE = re.compile(r"\bgit\s+(-C\s+\S+\s+)?reset\b[^;&|\n]*--hard\b")
CLEAN_RE = re.compile(r"\bgit\s+(-C\s+\S+\s+)?clean\b[^;&|\n]*\s-[a-zA-Z]*f")


def _rm_outside(segment: str, cwd: str) -> bool:
    """True for a recursive rm with a target outside cwd and outside scratch space."""
    try:
        tokens = shlex.split(segment, posix=True)
    except ValueError:
        tokens = segment.split()
    while tokens and ("=" in tokens[0] or tokens[0] in {"sudo", "xargs", "env", "nohup", "time"}):
        tokens = tokens[1:]
    if not tokens or Path(tokens[0]).name != "rm":
        return False
    flags = [t for t in tokens[1:] if t.startswith("-")]
    recursive = any(f in ("--recursive",) or (not f.startswith("--") and ("r" in f or "R" in f)) for f in flags)
    if not recursive:
        return False
    targets = [t for t in tokens[1:] if not t.startswith("-")]
    if not targets:
        return True  # targets from xargs or stdin: can't tell where
    base = Path(cwd) if cwd else None
    for t in targets:
        if "$" in t or "`" in t:
            return True  # a variable may be empty or point anywhere
        if _is_scratch(t):
            continue
        p = Path(os.path.expanduser(t))
        if not p.is_absolute():
            if base is None:
                return True
            p = base / p
        p = Path(os.path.normpath(p))
        if base is None or not (p == base or base in p.parents) or p == base:
            return True
    return False


def dangerous_reason(command: str, cwd: str = "") -> str | None:
    """A plain-language reason when a Bash command is destructive, else None."""
    if FORCE_PUSH_RE.search(command):
        return "force-push rewrites history on the remote."
    if RESET_HARD_RE.search(command):
        return "git reset --hard throws away uncommitted work."
    if CLEAN_RE.search(command):
        return "git clean -f deletes untracked files for good."
    if any(_rm_outside(seg, cwd) for seg in SEGMENT_SPLIT_RE.split(command)):
        return "recursive delete outside this project and outside /tmp."
    return None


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


def ask(reason: str) -> None:
    print(json.dumps({
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "ask",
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
    cwd = payload.get("cwd") or ""
    tool_input = payload.get("tool_input") or {}
    danger = None
    if tool == "Bash":
        command = tool_input.get("command", "")
        danger = dangerous_reason(command, cwd)
        if not bash_changes_files(command):
            return 0
        if forensics_session(payload) or any(r in command for r in AUTONOMOUS_ROOTS):
            if danger:
                ask(f"Destructive-command check (coding gate): {danger} Confirm only if you meant this.")
            return 0
    elif tool not in GATED_TOOLS:
        return 0
    elif in_forensics(tool_input.get("file_path") or tool_input.get("notebook_path") or "", cwd):
        return 0
    elif _is_scratch(tool_input.get("file_path") or tool_input.get("notebook_path") or ""):
        return 0  # scratch space is never gated (rewire/coding-gate.md), for Write/Edit as for Bash

    # The plan-first gate runs first; the danger check applies even after a go-ahead.
    if gate_allows(payload, tool) and danger:
        ask(f"Destructive-command check (coding gate): {danger} Confirm only if you meant this.")
    return 0


def gate_allows(payload: dict, tool: str) -> bool:
    """Run the plan-first gate. Returns True when the call may go ahead; prints a deny otherwise."""

    transcript_path = payload.get("transcript_path")
    if not transcript_path:
        return True

    entries = load_transcript(transcript_path)
    if not entries:
        return True

    user_text = SYSTEM_REMINDER_RE.sub("", last_user_text(entries))
    if not user_text.strip():
        return True  # nothing to check against - fail open

    if is_approval(user_text):
        return True

    what = "this shell command changes files" if tool == "Bash" else "editing files"
    deny(
        f"Coding gate (rewire/coding-gate.md): {what}, and there is no explicit "
        "go-ahead in the user's last message. Lay out the plan in plain text and "
        "wait for confirmation (e.g. 'go ahead', 'yes', 'do it'). Read-only "
        "commands and scratchpad writes are allowed."
    )
    return False


if __name__ == "__main__":
    sys.exit(main())

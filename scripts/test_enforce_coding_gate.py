"""Tests for enforce_coding_gate.py. Run: python3 -m pytest scripts/test_enforce_coding_gate.py"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
from enforce_coding_gate import bash_changes_files, is_approval  # noqa: E402

SCRIPT = Path(__file__).parent / "enforce_coding_gate.py"


@pytest.mark.parametrize("cmd", [
    "echo hi > notes.md",
    "cat a >> README.md",
    "sed -i 's/a/b/' CLAUDE.md",
    "rm -rf scripts/old",
    "mv a.py b.py",
    "mkdir newdir",
    "touch file.txt",
    "cp x.md docs/x.md",
    "echo hi | tee out.txt",
    "git commit -m msg",
    "git push origin main",
    "git -C repo add -A",
    "git branch -D feature",
    "npm install left-pad",
    "pip install requests",
    "python3 - <<'EOF'\nfrom pathlib import Path\nPath('x').write_text('y')\nEOF",
    "python3 -c \"open('f.txt','w').write('x')\"",
    "node -e \"require('fs').writeFileSync('a','b')\"",
    "cd repo && rm file",
    "find . -name '*.pyc' | xargs rm",
    "perl -pi -e 's/a/b/' file",
])
def test_writes_are_gated(cmd):
    assert bash_changes_files(cmd)


@pytest.mark.parametrize("cmd", [
    "ls -la",
    "cat README.md",
    "grep -rn foo . 2>&1",
    "git status --short",
    "git log --oneline -5",
    "git diff",
    "sed -n 1,20p file.py",
    "python3 -m pytest scripts 2>/dev/null",
    "find . -name '*.md' > /dev/null",
    "echo hi > /tmp/claude-1000/s/1/scratchpad/out.md",
    "curl -sL https://example.com -o x 2>&1 | head; echo done >/tmp/x",
    "mkdir -p /tmp/claude-1000/s/1/scratchpad/repos",
    "rm -rf /tmp/claude-1000/s/1/scratchpad/repos",
    "python3 - <<'EOF'\nimport json\nprint(json.load(open('a.json')))\nEOF",
    "wc -l *.md",
    "test 3 -gt 2 && echo yes",
    "markitdown file.pdf -o /tmp/claude-1000/s/1/scratchpad/file.md",
])
def test_read_only_passes(cmd):
    assert not bash_changes_files(cmd)


@pytest.mark.parametrize("text,ok", [
    ("go ahead", True),
    ("yes", True),
    ("do it", True),
    ("yes plan a fix", False),
    ("plan it out", False),
    ("make a plan first", False),
    ("yes, go ahead with the plan", True),
    ("plan approved", True),
    ("what does this do?", False),
    ("commit and push that", True),
    ("merge it into main", True),
    ("edit the readme", False),
])
def test_approval(text, ok):
    assert is_approval(text) is ok


def _run(tmp_path, user_text, tool, tool_input):
    transcript = tmp_path / "t.jsonl"
    transcript.write_text(json.dumps({"type": "user", "message": {"content": user_text}}) + "\n")
    payload = {"tool_name": tool, "tool_input": tool_input, "transcript_path": str(transcript)}
    out = subprocess.run([sys.executable, str(SCRIPT)], input=json.dumps(payload),
                         capture_output=True, text=True, check=True).stdout
    return json.loads(out)["hookSpecificOutput"]["permissionDecision"] if out.strip() else "allow"


def test_hook_denies_bash_write_without_approval(tmp_path):
    assert _run(tmp_path, "yes plan a fix", "Bash", {"command": "rm notes.md"}) == "deny"


def test_hook_allows_bash_write_with_approval(tmp_path):
    assert _run(tmp_path, "go ahead", "Bash", {"command": "rm notes.md"}) == "allow"


def test_hook_allows_read_only_bash(tmp_path):
    assert _run(tmp_path, "what changed?", "Bash", {"command": "git status"}) == "allow"


def test_hook_still_gates_edit(tmp_path):
    assert _run(tmp_path, "looks interesting", "Edit", {"file_path": "x"}) == "deny"


# --- Destructive-command check ------------------------------------------------
from enforce_coding_gate import dangerous_reason  # noqa: E402

REPO = "/home/u/repo"


@pytest.mark.parametrize("cmd", [
    "rm -rf ~/.claude/skills/old",
    "rm -rf /home/u/other",
    "rm -r ../sibling",
    "rm -rf .",
    "rm -rf $TARGET",
    "find . -name x | xargs rm -rf",
    "git push --force origin main",
    "git push -f",
    "git push origin +main",
    "git reset --hard HEAD~1",
    "git clean -fd",
    "cd /tmp && rm -rf /etc/thing",
])
def test_destructive_asks(cmd):
    assert dangerous_reason(cmd, REPO)


@pytest.mark.parametrize("cmd", [
    "rm -rf build",
    "rm -rf /home/u/repo/scripts/__pycache__",
    "rm -rf /tmp/claude-1000/s/1/scratchpad/x",
    "rm notes.md",
    "rm -f ~/old.txt",
    "git push origin main",
    "git push --force-with-lease origin feature",
    "git reset --soft HEAD~1",
    "git clean -n",
    "ls -rf",
])
def test_safe_passes(cmd):
    assert dangerous_reason(cmd, REPO) is None


def _decision(tmp_path, user_text, command, cwd=REPO):
    transcript = tmp_path / "t.jsonl"
    transcript.write_text(json.dumps({"type": "user", "message": {"content": user_text}}) + "\n")
    payload = {"tool_name": "Bash", "tool_input": {"command": command},
               "transcript_path": str(transcript), "cwd": cwd}
    out = subprocess.run([sys.executable, str(SCRIPT)], input=json.dumps(payload),
                         capture_output=True, text=True, check=True).stdout
    return json.loads(out)["hookSpecificOutput"]["permissionDecision"] if out.strip() else "allow"


def test_danger_asks_even_after_go_ahead(tmp_path):
    assert _decision(tmp_path, "go ahead", "rm -rf ~/.claude/skills/x") == "ask"


def test_gate_deny_wins_over_ask(tmp_path):
    assert _decision(tmp_path, "what is this?", "rm -rf ~/.claude/skills/x") == "deny"


def test_approved_safe_command_allowed(tmp_path):
    assert _decision(tmp_path, "go ahead", "rm -rf build") == "allow"

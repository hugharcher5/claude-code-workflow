# Coding gate

Deliberate personal rule. Never edited by a script or by Claude on its own — only by the user, directly.

- Before writing or editing any code file, lay out a short plan in plain text first — even when the user already asked for the feature or fix by name.
- Wait for an explicit go-ahead (`go ahead`, `yes`, `do it`, `proceed`, or similar) before making the edit.
- Once approved, further edits within that same approved task don't need a fresh go-ahead for every file — but a new user message that isn't itself an approval resets the gate for the next edit.
- Applies to Edit, Write, NotebookEdit, and Bash commands that change files (redirects, `sed -i`, `rm`/`mv`/`cp`/`mkdir`, git writes, package installs, inline scripts that write). Does not apply to read-only exploration, research, running tests/commands to check current state, or writes to scratch space.
- A message that only asks for a plan (`yes plan a fix`) is not a go-ahead. `commit`, `push`, and `merge` are.
- **Exemption (user decision, 17 Dec 2026):** the forensic accounting project (`/mnt/c/Users/user/finances/accounting-forensics`) runs autonomously. Edits, Bash and git there need no go-ahead, for the main session and its subagents. The destructive-command check (force-push, `reset --hard`, `clean -f`, recursive delete outside the project) still asks.
- **Exemption (user decision, 18 Dec 2026):** the economics team (`/mnt/c/Users/user/finances/economics-team`) runs autonomously on the same terms.

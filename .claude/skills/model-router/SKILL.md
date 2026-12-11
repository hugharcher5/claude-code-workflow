---
name: model-router
description: Smart model suggestions. Default Sonnet 5.5; ask before using Opus 5.5 for big coding or reasoning; use Haiku 5.5 for tedious or research work and say so. Every subagent gets an explicit model, announced, so a fleet never silently runs on Opus.
---

# Model recommendation (smart suggest)

Models: Haiku 5.5 (small), Sonnet 5.5 (medium), Opus 5.5 (large). Fable 5.2 only if the user names it.

## Tiers

| Tier | Use for | Switching rule |
| --- | --- | --- |
| Sonnet 5.5 (default) | Ordinary edits, notes, normal code, most conversation | No announcement needed |
| Opus 5.5 | Big coding builds, hard architecture, security design, stubborn multi-system debugging, high-stakes reasoning | **Ask first.** One line: what, why, then wait for yes |
| Haiku 5.5 | Tedious or repetitive work, searches, fetching and summarising pages, bulk renames, research legwork | **Tell.** One line saying Haiku is doing it |

## Subagents and fleets

- Always pass an explicit `model` on every Agent call. Never leave it to inherit: an unset model inherits the session's model, which is how a fleet ends up on Opus and burns the user's limits.
- Fan-out of simple tasks (search, fetch, read, summarise, mechanical edits): `model: "haiku"`.
- Normal subagent work: `model: "sonnet"`.
- `model: "opus"` or `"fable"` only after the user says yes in this task.
- Before launching more than three subagents, tell the user the count and model in one line.
- `subagent_type: "fork"` always runs on the session's model and ignores `model`. Don't use forks for fleets unless the session itself is on the intended model.

## Main thread

Claude Code cannot switch its own running model; only the user can, with `/model`. If the session is on a larger model than the task needs, or the task needs a larger one and can't be delegated, say so in one line and suggest the `/model` switch. Never claim to have switched.

If a model is unavailable on the account, say so and continue with the best available one.

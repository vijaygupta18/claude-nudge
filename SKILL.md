---
name: nudge
description: Voice nudges for Claude Code. When Claude asks a question, wants an opinion, needs a permission or plan approval, and the user hasn't answered within a few seconds (configurable), it says something like "Excuse me! Claude needs your input" in a Sarvam AI voice, then follows up at 5 min, 30 min and 1 hour. Supports many voices (fixed, rotate or random) in English or Hinglish. Use this whenever the user wants to install, set up, configure, test, tune, pause, or remove waiting/idle voice alerts, "excuse me" sounds, audio reminders or reminder follow-ups for Claude sessions, change the nudge voice, delay, schedule, volume or language, or generate the nudge audio clips, even if they don't say "nudge".
---

# Nudge

Claude Code hooks that speak up when Claude is waiting on the user and nobody answers.

```
Claude asks (AskUserQuestion / ExitPlanMode / permission prompt / turn ends with a "?")
   └─ hook starts a background timer for that session
        10s  → "Excuse me! Claude has a question for you…"   (voice 1)
        5m   → "Hello? Claude is still waiting…"               (voice 2)
        30m  → "Quick reminder. Your session is paused…"       (voice 3)
        1h   → "It's been quite a while…"                      (voice 4)
User answers, approves, types, or Claude runs another tool → timer is cancelled
```

Everything is one script: `scripts/nudge.py` (Python 3 standard library only). Below, `NUDGE` means `python3 ~/.claude/skills/nudge/scripts/nudge.py`.

## Install (first run)

1. **Voice clips** (one-time, a few hundred characters of Sarvam credits per voice):
   `NUDGE generate --env-file PATH_TO_.env` where the file has `SARVAM_API_KEY=...`. The key can also come from the `SARVAM_API_KEY` environment variable or `~/.claude/nudge/.env`. Never print the key.
   - Default voices: priya, aditya, ishita, kabir, simran, rohan (female and male mixed). Use `--voices kabir,neha` or `--voices all` for others, and `--lang hi-IN` for the Hinglish phrases.
   - Without a Sarvam key the skill still works: it falls back to the system voice (`say` on macOS).
2. **Hooks:** `NUDGE install`. It backs up `~/.claude/settings.json`, adds the hooks (and removes old copies of its own hooks, so running it again is safe), and writes the default config to `~/.claude/nudge/config.json`. New sessions pick the hooks up; a running session needs `/hooks` opened once.
3. **Check:** `NUDGE test --all` plays every phrase; `NUDGE status` shows what's installed.

Ask the user about delay and voice only if they haven't said. The defaults are 10s, follow-ups at 5m/30m/1h, and rotate.

## Configure

`NUDGE set key=value ...` (prints the resulting config and schedule):

| setting | values | default |
|---|---|---|
| `delay` | first nudge: `5`, `10s`, `1m` | `10` |
| `followups` | comma list counted from when Claude started waiting: `5m,30m,1h`, or `none` | `300,1800,3600` |
| `voice` | `rotate` (a different voice each nudge, in order), `random` (never the same twice in a row), or one voice name | `rotate` |
| `voices` | the pool for rotate/random: `priya,kabir,...` or `all` | 6 voices |
| `language` | `en-IN` or `hi-IN` (Hinglish) | `en-IN` |
| `on_stop` | when Claude's turn ends: `question` (only if its last message asks something), `always`, `never` | `question` |
| `volume` | 0.0–2.0 | `1.0` |
| `pace` | Sarvam speaking speed, 0.5–2.0; applies to clips made after the change, so run `generate --force` | `1.25` |
| `desktop_notification` | `true`/`false`: a macOS notification alongside the voice | `true` |

`NUDGE off` / `NUDGE on` pauses everything without uninstalling. If the user picks a voice or language without clips, `set` says which `generate` command to run; run it.

List all voices with `NUDGE voices`. Sarvam samples of every voice are worth offering if the user wants to choose by ear.

## Uninstall

`NUDGE uninstall` removes only this skill's hooks and stops running timers; clips and config stay.

## How it decides

- **Start a timer:** `PreToolUse` for `AskUserQuestion` or `ExitPlanMode`; `Notification` of type `permission_prompt` or `elicitation_dialog`; `Stop` when `on_stop` says so (a `?` near the end of Claude's last message, outside code).
- **Cancel:** `PostToolUse`/`PostToolUseFailure` (answered, approved or rejected), `PreToolUse` of any other tool (Claude moved on), `UserPromptSubmit`, `SessionStart`, `SessionEnd`. Events from subagents (`agent_id` set) are ignored, so background agents don't silence a pending question.
- One timer per session (`~/.claude/nudge/run/<session>.pid`). The timer leads its own process group, so cancelling also cuts off a clip that is playing. Config changes apply to timers already running.
- Phrases never mention times, so any schedule works. To change the wording, edit `PHRASES` in the script and run `generate --force`.

## Troubleshooting

- Log: `~/.claude/nudge/nudge.log` (start / cancel / nudge lines with the voice used).
- Nothing plays: check `NUDGE status`, that the hooks appear under `/hooks`, and `NUDGE test`.
- Nudges during auto-approved work: they can't happen; without a prompt there's no permission notification.
- Linux: playback uses `paplay`, `aplay` or `ffplay`; the fallback voice is `spd-say`. Desktop notifications are macOS only.

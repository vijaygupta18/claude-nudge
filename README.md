# claude-nudge

Voice nudges for [Claude Code](https://claude.com/claude-code). When Claude asks you a question, wants plan approval, or waits on a permission prompt and you don't answer, it speaks up:

| after | says |
|---|---|
| 10s | "Excuse me! Claude has a question for you, and needs your input to continue." |
| 5m | "Hello? Claude is still waiting for your answer." |
| 30m | "Quick reminder. Your Claude session is paused until you reply." |
| 1h | "It's been quite a while. Claude is still waiting for you." |

Each nudge uses a different voice (6 Sarvam AI voices included, 37 available), or pick one voice, or random. English or Hinglish. Answering, approving, or typing anything cancels it instantly.

## Install

Needs Python 3 (standard library only). Sound plays with `afplay` on macOS, or `paplay`/`aplay`/`ffplay` on Linux.

### 1. Add the skill to Claude Code

Claude Code loads skills from `~/.claude/skills/<name>/SKILL.md`. Clone this repo there:

```bash
git clone https://github.com/vijaygupta18/claude-nudge ~/.claude/skills/nudge
```

To share it with a team through a repository instead, clone it into that repo's `.claude/skills/nudge`.

Start a new Claude Code session (or run `/skills`) and check that **nudge** appears in the list.

### 2. Turn on the hooks

Pick one:

- **Ask Claude:** in any session, say *"set up nudge"* (or type `/nudge`). Claude reads the skill, installs the hooks, and asks you about delay and voice.
- **Do it yourself:**
  ```bash
  python3 ~/.claude/skills/nudge/scripts/nudge.py install
  ```

`install` backs up `~/.claude/settings.json`, then adds the hooks. Running it again is safe. New sessions pick the hooks up; in a session that's already open, run `/hooks` once to reload.

### 3. Test

```bash
python3 ~/.claude/skills/nudge/scripts/nudge.py test --all   # plays every phrase
python3 ~/.claude/skills/nudge/scripts/nudge.py status
```

Then ask Claude something that makes it ask you a question, and wait 10 seconds.

### Update / remove

```bash
git -C ~/.claude/skills/nudge pull                              # update
python3 ~/.claude/skills/nudge/scripts/nudge.py uninstall      # remove the hooks
rm -rf ~/.claude/skills/nudge                                   # remove the skill
```

## Configure

```bash
N=~/.claude/skills/nudge/scripts/nudge.py
python3 $N set delay=5 followups=5m,30m,1h
python3 $N set voice=kabir            # or rotate (default) / random
python3 $N set voices=priya,kabir,neha
python3 $N set on_stop=always         # nudge after every turn, not only questions
python3 $N off | on | status | uninstall
```

## More voices / Hinglish

English clips for priya, aditya, ishita, kabir, simran and rohan ship in `audio/`. For others, get a [Sarvam AI](https://www.sarvam.ai) key:

```bash
SARVAM_API_KEY=... python3 $N generate --voices all
SARVAM_API_KEY=... python3 $N generate --lang hi-IN && python3 $N set language=hi-IN
python3 $N voices
```

No key? Voices without clips fall back to the system voice (`say`).

See [SKILL.md](SKILL.md) for how it decides when to nudge.

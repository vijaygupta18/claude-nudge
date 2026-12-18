#!/usr/bin/env python3
"""nudge: speak up when Claude Code is waiting on you and you haven't answered.

One script does everything:
  hook        entrypoint for Claude Code hooks (reads the hook JSON on stdin)
  generate    make the voice clips with Sarvam TTS (one-time)
  install     add the hooks to ~/.claude/settings.json   (uninstall removes them)
  config/set  show or change settings                   (delay, follow-ups, voice, ...)
  test        play the clips now                        status  show what's set up
  on / off    pause or resume nudges without uninstalling
"""
import base64
import json
import os
import random
import shutil
import signal
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent.parent
AUDIO_DIR = SKILL_DIR / "audio"
HOME = Path(os.environ.get("NUDGE_HOME", Path.home() / ".claude" / "nudge"))
CONFIG_FILE = HOME / "config.json"
STATE_FILE = HOME / "state.json"
RUN_DIR = HOME / "run"
LOG_FILE = HOME / "nudge.log"
SETTINGS = Path.home() / ".claude" / "settings.json"
HOOK_CMD = f'python3 "{Path(__file__).resolve()}" hook'
MARK = "nudge.py\" hook"  # matches our hook command wherever the skill is cloned

# Stage 0 depends on why Claude is waiting; later stages are follow-ups.
# Phrases don't mention times, so changing the schedule never makes them wrong.
PHRASES = {
    "en-IN": {
        "question": "Excuse me! Claude has a question for you, and needs your input to continue.",
        "permission": "Excuse me! Claude needs your permission to continue.",
        "followup1": "Hello? Claude is still waiting for your answer.",
        "followup2": "Quick reminder. Your Claude session is paused until you reply.",
        "followup3": "It's been quite a while. Claude is still waiting for you.",
    },
    "hi-IN": {
        "question": "एक्सक्यूज़ मी! क्लॉड का एक सवाल है, आगे बढ़ने के लिए आपका जवाब चाहिए।",
        "permission": "एक्सक्यूज़ मी! क्लॉड को आगे बढ़ने के लिए आपकी परमिशन चाहिए।",
        "followup1": "हेलो? क्लॉड अभी भी आपके जवाब का इंतज़ार कर रहा है।",
        "followup2": "छोटा सा रिमाइंडर। आपका क्लॉड सेशन रुका हुआ है, जब तक आप जवाब नहीं देते।",
        "followup3": "काफ़ी देर हो गई है। क्लॉड अब भी आपका इंतज़ार कर रहा है।",
    },
}

# Bulbul v3 speakers. Defaults mix female and male voices so a rotation sounds different each time.
ALL_VOICES = [
    "aayan", "aditya", "advait", "amit", "anand", "ashutosh", "dev", "gokul", "ishita", "kabir",
    "kavitha", "kavya", "manan", "mani", "mohit", "neha", "pooja", "priya", "rahul", "ratan",
    "rehan", "ritu", "rohan", "roopa", "rupali", "shreya", "shruti", "shubh", "simran", "soham",
    "suhani", "sumit", "sunny", "tanya", "tarun", "varun", "vijay",
]
DEFAULT_VOICES = ["priya", "aditya", "ishita", "kabir", "simran", "rohan"]

DEFAULT_CONFIG = {
    "enabled": True,
    "delay_seconds": 10,                # first nudge after this many seconds of silence
    "followups_seconds": [300, 1800, 3600],  # later nudges, counted from when Claude started waiting
    "voice": "rotate",                  # a voice name, "rotate" (a different voice each nudge) or "random"
    "voices": DEFAULT_VOICES,           # the pool used by rotate/random
    "language": "en-IN",                # en-IN (English) or hi-IN (Hinglish)
    "on_stop": "question",              # after Claude's turn ends: "question" (only if it asked something), "always", "never"
    "volume": 1.0,                      # 0.0 - 2.0 (afplay)
    "pace": 1.25,                       # Sarvam speaking speed used by generate (0.5 - 2.0)
    "desktop_notification": True,       # also show a macOS notification
}


# ---------------------------------------------------------------- config & state
def load_json(path, default):
    try:
        return json.loads(Path(path).read_text())
    except Exception:
        return default


def save_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    tmp.replace(path)


def config():
    cfg = dict(DEFAULT_CONFIG)
    cfg.update(load_json(CONFIG_FILE, {}))
    return cfg


def log(msg):
    try:
        HOME.mkdir(parents=True, exist_ok=True)
        with open(LOG_FILE, "a") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + msg + "\n")
        if LOG_FILE.stat().st_size > 512_000:
            LOG_FILE.write_text("")
    except Exception:
        pass


# ---------------------------------------------------------------- voices & playback
def available_voices(lang):
    d = AUDIO_DIR / lang
    return sorted(p.name for p in d.iterdir() if p.is_dir()) if d.is_dir() else []


def pick_voice(cfg):
    lang = cfg["language"]
    have = set(available_voices(lang))
    choice = cfg["voice"]
    if choice not in ("rotate", "random"):
        return choice  # a fixed voice; falls back to `say` if it has no clips
    pool = [v for v in cfg["voices"] if v in have] or sorted(have)
    if not pool:
        return None
    state = load_json(STATE_FILE, {})
    last = state.get("last_voice")
    if choice == "random":
        options = [v for v in pool if v != last] or pool
        voice = random.choice(options)
    else:
        i = (pool.index(last) + 1) if last in pool else 0
        voice = pool[i % len(pool)]
    state["last_voice"] = voice
    save_json(STATE_FILE, state)
    return voice


def play(cfg, key, voice=None):
    lang = cfg["language"]
    voice = voice or pick_voice(cfg)
    clip = AUDIO_DIR / lang / (voice or "") / f"{key}.wav"
    text = PHRASES.get(lang, PHRASES["en-IN"])[key]
    vol = str(cfg.get("volume", 1.0))
    if voice and clip.exists():
        for cmd in (["afplay", "-v", vol, str(clip)], ["paplay", str(clip)],
                    ["aplay", "-q", str(clip)], ["ffplay", "-nodisp", "-autoexit", "-loglevel", "quiet", str(clip)]):
            if shutil.which(cmd[0]):
                subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return voice
    # No Sarvam clip: use the system voice so the skill still works without a key.
    if shutil.which("say"):
        subprocess.run(["say", PHRASES["en-IN"][key]])
    elif shutil.which("spd-say"):
        subprocess.run(["spd-say", "-w", PHRASES["en-IN"][key]])
    else:
        sys.stderr.write("\a")
    return "system"


def notify(cfg, key, project):
    if not cfg.get("desktop_notification") or not shutil.which("osascript"):
        return
    text = PHRASES["en-IN"][key].replace('"', "'")
    title = f"Claude is waiting{(' · ' + project) if project else ''}".replace('"', "'")
    subprocess.run(["osascript", "-e", f'display notification "{text}" with title "{title}"'],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


# ---------------------------------------------------------------- timer process
def pid_file(session):
    safe = "".join(c for c in (session or "default") if c.isalnum() or c in "-_")
    return RUN_DIR / f"{safe or 'default'}.pid"


def is_our_timer(pid):
    try:
        out = subprocess.run(["ps", "-p", str(pid), "-o", "command="], capture_output=True, text=True).stdout
        return "nudge.py" in out and "_timer" in out
    except Exception:
        return False


def cancel(session):
    pf = pid_file(session)
    try:
        pid = int(pf.read_text().split()[0])
    except Exception:
        return False
    pf.unlink(missing_ok=True)
    if is_our_timer(pid):
        try:
            os.killpg(pid, signal.SIGTERM)  # the timer leads its own process group: stops afplay too
        except ProcessLookupError:
            pass
        except PermissionError:
            os.kill(pid, signal.SIGTERM)
        log(f"cancel  {session[:8]}")
        return True
    return False


def start(session, reason, project):
    cfg = config()
    if not cfg.get("enabled", True):
        return
    cancel(session)
    RUN_DIR.mkdir(parents=True, exist_ok=True)
    pid = os.fork()
    if pid:  # the hook process: record the timer and return to Claude at once
        pid_file(session).write_text(f"{pid} {reason}\n")
        log(f"start   {session[:8]} {reason}")
        return
    os.setsid()
    devnull = os.open(os.devnull, os.O_RDWR)
    for fd in (0, 1, 2):
        os.dup2(devnull, fd)
    script = str(Path(__file__).resolve())
    os.execv(sys.executable, [sys.executable, script, "_timer", session, reason, project or ""])


def run_timer(session, reason, project):
    cfg = config()
    first = max(1, int(cfg["delay_seconds"]))
    marks = [first] + sorted(int(s) for s in cfg["followups_seconds"] if int(s) > first)
    began = time.time()
    signal.signal(signal.SIGTERM, lambda *_: os._exit(0))
    for n, at in enumerate(marks):
        time.sleep(max(0, began + at - time.time()))
        cfg = config()  # pick up changes made while waiting
        if not cfg.get("enabled", True):
            break
        key = (reason if reason in ("question", "permission") else "question") if n == 0 else f"followup{min(n, 3)}"
        voice = pick_voice(cfg)
        log(f"nudge   {session[:8]} {key} voice={voice} after {at}s")
        notify(cfg, key, project)
        play(cfg, key, voice)
    pf = pid_file(session)
    try:
        if pf.read_text().split()[0] == str(os.getpid()):
            pf.unlink()
    except Exception:
        pass


# ---------------------------------------------------------------- hook entrypoint
def last_assistant_text(event):
    text = event.get("last_assistant_message")
    if isinstance(text, str) and text.strip():
        return text
    path = event.get("transcript_path")
    if not path or not os.path.exists(path):
        return ""
    with open(path, "rb") as f:
        f.seek(0, 2)
        f.seek(max(0, f.tell() - 200_000))
        lines = f.read().decode("utf-8", "ignore").splitlines()
    for line in reversed(lines):
        try:
            entry = json.loads(line)
        except Exception:
            continue
        if entry.get("type") != "assistant":
            continue
        content = (entry.get("message") or {}).get("content")
        if isinstance(content, str):
            return content
        parts = [c.get("text", "") for c in content or [] if isinstance(c, dict) and c.get("type") == "text"]
        if parts:
            return "\n".join(parts)
    return ""


def asks_something(text):
    text = text.strip()
    if not text:
        return False
    tail = text[-600:]
    # A question mark near the end, outside code, is a good signal that Claude wants an answer.
    tail = "\n".join(l for l in tail.splitlines() if not l.startswith(("    ", "\t", "```")))
    return "?" in tail.split("\n\n")[-1] or tail.rstrip().endswith("?")


def handle_hook():
    try:
        event = json.load(sys.stdin)
    except Exception:
        return
    name = event.get("hook_event_name", "")
    session = event.get("session_id") or "default"
    project = os.path.basename(event.get("cwd") or "")
    tool = event.get("tool_name", "")

    if name == "PreToolUse":
        if event.get("agent_id"):
            return  # a subagent working in the background says nothing about the user
        if tool in ("AskUserQuestion", "ExitPlanMode"):
            start(session, "question", project)
        else:
            cancel(session)
    elif name == "Notification":
        kind = event.get("notification_type", "")
        if kind in ("permission_prompt", "elicitation_dialog") or (not kind and "permission" in event.get("message", "").lower()):
            try:  # a question timer is already running for this wait: keep it
                pid, reason = pid_file(session).read_text().split()[:2]
                if reason == "question" and is_our_timer(int(pid)):
                    return
            except Exception:
                pass
            start(session, "permission", project)
    elif name == "Stop":
        mode = config().get("on_stop", "question")
        if mode == "always" or (mode == "question" and asks_something(last_assistant_text(event))):
            start(session, "question", project)
        else:
            cancel(session)
    elif name in ("PostToolUse", "PostToolUseFailure"):
        if not event.get("agent_id"):
            cancel(session)
    elif name in ("UserPromptSubmit", "SessionEnd", "SessionStart"):
        cancel(session)


# ---------------------------------------------------------------- setup commands
def read_key(env_file):
    key = os.environ.get("SARVAM_API_KEY")
    candidates = [env_file] if env_file else []
    candidates += [HOME / ".env", Path.cwd() / ".env"]
    for p in candidates:
        if key:
            break
        try:
            for line in Path(p).expanduser().read_text().splitlines():
                if line.strip().startswith("SARVAM_API_KEY="):
                    key = line.split("=", 1)[1].strip().strip('"').strip("'")
        except Exception:
            pass
    return key


def sarvam_tts(key, text, voice, lang, pace):
    body = json.dumps({"text": text, "language_code": lang, "model": "bulbul:v3",
                       "speaker": voice, "pace": pace}).encode()
    req = urllib.request.Request("https://api.sarvam.ai/text-to-speech", data=body, method="POST",
                                 headers={"api-subscription-key": key, "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return base64.b64decode(json.load(r)["audios"][0])


def cmd_generate(args):
    opts = parse_opts(args)
    lang = opts.get("lang", config()["language"])
    if lang not in PHRASES:
        sys.exit(f"language must be one of {', '.join(PHRASES)}")
    voices = opts.get("voices", ",".join(config()["voices"]))
    voices = ALL_VOICES if voices == "all" else [v.strip() for v in voices.split(",") if v.strip()]
    bad = [v for v in voices if v not in ALL_VOICES]
    if bad:
        sys.exit(f"unknown voice(s): {', '.join(bad)}. Choose from: {', '.join(ALL_VOICES)}")
    key = read_key(opts.get("env-file"))
    if not key:
        sys.exit("No Sarvam key. Set SARVAM_API_KEY, put SARVAM_API_KEY=... in ~/.claude/nudge/.env, or pass --env-file PATH.")
    pace = float(opts.get("pace", config()["pace"]))
    force = "force" in opts
    made = skipped = 0
    for v in voices:
        out = AUDIO_DIR / lang / v
        out.mkdir(parents=True, exist_ok=True)
        for k, text in PHRASES[lang].items():
            f = out / f"{k}.wav"
            if f.exists() and not force:
                skipped += 1
                continue
            try:
                f.write_bytes(sarvam_tts(key, text, v, lang, pace))
                made += 1
                print(f"  {lang}/{v}/{k}.wav")
            except Exception as e:
                print(f"  failed {v}/{k}: {e}")
    print(f"done: {made} clips made, {skipped} already there. Folder: {AUDIO_DIR / lang}")


def cmd_install():
    settings = load_json(SETTINGS, {})
    if SETTINGS.exists():
        shutil.copy(SETTINGS, SETTINGS.with_name(f"settings.json.bak-nudge-{time.strftime('%Y%m%d%H%M%S')}"))
    hooks = settings.setdefault("hooks", {})
    strip_ours(hooks)
    entry = lambda matcher=None: ({"matcher": matcher} if matcher else {}) | {
        "hooks": [{"type": "command", "command": HOOK_CMD, "timeout": 10}]}
    wanted = {
        "PreToolUse": entry("*"),
        "PostToolUse": entry("*"),
        "PostToolUseFailure": entry("*"),
        "Notification": entry("permission_prompt|elicitation_dialog"),
        "Stop": entry(),
        "UserPromptSubmit": entry(),
        "SessionStart": entry(),
        "SessionEnd": entry(),
    }
    for event, e in wanted.items():
        hooks.setdefault(event, []).append(e)
    save_json(SETTINGS, settings)
    if not CONFIG_FILE.exists():
        save_json(CONFIG_FILE, DEFAULT_CONFIG)
    print(f"Hooks added to {SETTINGS} (backup saved next to it). New Claude sessions pick them up;"
          " in a running session, open /hooks once to reload.")


def strip_ours(hooks):
    for event in list(hooks):
        kept = []
        for group in hooks[event]:
            group["hooks"] = [h for h in group.get("hooks", []) if MARK not in h.get("command", "")]
            if group["hooks"]:
                kept.append(group)
        if kept:
            hooks[event] = kept
        else:
            del hooks[event]


def cmd_uninstall():
    settings = load_json(SETTINGS, {})
    strip_ours(settings.get("hooks", {}))
    if not settings.get("hooks"):
        settings.pop("hooks", None)
    save_json(SETTINGS, settings)
    for pf in RUN_DIR.glob("*.pid") if RUN_DIR.exists() else []:
        cancel(pf.stem)
    print("Hooks removed. Clips and config are kept in", AUDIO_DIR, "and", HOME)


def parse_opts(args):
    opts, i = {}, 0
    while i < len(args):
        a = args[i]
        if a.startswith("--"):
            k = a[2:]
            if "=" in k:
                k, v = k.split("=", 1)
            elif i + 1 < len(args) and not args[i + 1].startswith("--"):
                v = args[i + 1]
                i += 1
            else:
                v = True
            opts[k] = v
        i += 1
    return opts


def parse_seconds(v):
    v = str(v).strip().lower()
    mult = {"s": 1, "m": 60, "h": 3600}.get(v[-1:], None)
    return int(float(v[:-1]) * mult) if mult else int(float(v))


def cmd_set(pairs):
    cfg = config()
    for pair in pairs:
        if "=" not in pair:
            sys.exit(f"use key=value, got {pair!r}")
        k, v = pair.split("=", 1)
        k = {"delay": "delay_seconds", "followups": "followups_seconds"}.get(k, k)
        if k not in DEFAULT_CONFIG:
            sys.exit(f"unknown setting {k!r}. Settings: {', '.join(DEFAULT_CONFIG)}")
        if k == "delay_seconds":
            cfg[k] = parse_seconds(v)
        elif k == "followups_seconds":
            cfg[k] = [] if v.strip() in ("", "none") else [parse_seconds(x) for x in v.split(",")]
        elif k == "voices":
            cfg[k] = ALL_VOICES if v == "all" else [x.strip() for x in v.split(",") if x.strip()]
        elif k in ("enabled", "desktop_notification"):
            cfg[k] = v.lower() in ("1", "true", "yes", "on")
        elif k in ("volume", "pace"):
            cfg[k] = float(v)
        elif k == "voice" and v not in ("rotate", "random") and v not in ALL_VOICES:
            sys.exit(f"voice must be rotate, random or one of: {', '.join(ALL_VOICES)}")
        elif k == "on_stop" and v not in ("question", "always", "never"):
            sys.exit("on_stop must be question, always or never")
        else:
            cfg[k] = v
    save_json(CONFIG_FILE, cfg)
    cmd_config()
    missing = [v for v in ([cfg["voice"]] if cfg["voice"] in ALL_VOICES else cfg["voices"])
               if v not in available_voices(cfg["language"])]
    if missing:
        print(f"\nNo {cfg['language']} clips yet for: {', '.join(missing)}. Run: generate --voices {','.join(missing)} --lang {cfg['language']}")


def fmt(s):
    return f"{s // 3600}h" if s % 3600 == 0 and s >= 3600 else f"{s // 60}m" if s % 60 == 0 and s >= 60 else f"{s}s"


def cmd_config():
    cfg = config()
    print(json.dumps(cfg, indent=2, ensure_ascii=False))
    sched = [cfg["delay_seconds"]] + [s for s in cfg["followups_seconds"] if s > cfg["delay_seconds"]]
    print("\nSchedule: " + " → ".join(fmt(int(s)) for s in sched) + " after Claude starts waiting")


def cmd_status():
    cfg = config()
    hooks = load_json(SETTINGS, {}).get("hooks", {})
    installed = any(MARK in h.get("command", "") for gs in hooks.values() for g in gs for h in g.get("hooks", []))
    print(f"hooks installed: {'yes' if installed else 'no'}   enabled: {cfg['enabled']}")
    for lang in PHRASES:
        vs = available_voices(lang)
        print(f"{lang} clips: {', '.join(vs) if vs else 'none'}")
    timers = list(RUN_DIR.glob("*.pid")) if RUN_DIR.exists() else []
    print(f"waiting timers: {len(timers)}")
    cmd_config()


def cmd_test(args):
    cfg = config()
    voice = args[0] if args and not args[0].startswith("--") else None
    keys = ["question"] if "--all" not in args else list(PHRASES[cfg["language"]])
    for k in keys:
        used = play(cfg, k, voice)
        print(f"played {k} with {used}")


def main():
    args = sys.argv[1:]
    cmd = args[0] if args else "status"
    rest = args[1:]
    if cmd == "hook":
        try:
            handle_hook()
        except Exception as e:  # never break Claude's flow
            log(f"error   {e!r}")
    elif cmd == "_timer":
        run_timer(rest[0], rest[1], rest[2] if len(rest) > 2 else "")
    elif cmd == "generate":
        cmd_generate(rest)
    elif cmd == "install":
        cmd_install()
    elif cmd == "uninstall":
        cmd_uninstall()
    elif cmd == "set":
        cmd_set(rest)
    elif cmd == "config":
        cmd_config()
    elif cmd in ("on", "off"):
        cmd_set([f"enabled={'true' if cmd == 'on' else 'false'}"])
    elif cmd == "test":
        cmd_test(rest)
    elif cmd == "voices":
        print("Sarvam bulbul:v3 voices:", ", ".join(ALL_VOICES))
        print("Generated:", ", ".join(available_voices(config()["language"])) or "none")
    elif cmd == "status":
        cmd_status()
    else:
        print(__doc__)


if __name__ == "__main__":
    main()

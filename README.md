# Coco — Mohammed's voice assistant (v1)

Jarvis-style, always-on PC voice assistant. Wake name: **"Coco"**.
Only Mohammed's enrolled voice can run commands; other voices are ignored.

## Where things live
- PC: `%LOCALAPPDATA%\Coco\` (source, `.venv`, `config.json`, `data\`, `logs\`, `models\`)
- Mirror for Arthur: `~/workspace/goals/arthur-voice-assistant-build/files/coco/`
- Log: `%LOCALAPPDATA%\Coco\logs\coco.log`
- Voiceprint (after enrollment): `%LOCALAPPDATA%\Coco\data\voiceprint.json`
- Requests Coco couldn't handle (for Arthur): `%LOCALAPPDATA%\Coco\data\requests_for_arthur.jsonl`

## Architecture (all local, no cloud)
Mic → energy VAD → **faster-whisper `tiny.en`** (CPU int8, offline) →
wake-name check ("Coco", fuzzy variants like koco/cocoa) →
**speaker verification** (log-mel voiceprint, numpy; threshold calibrated
at enrollment) → command execution → spoken reply via **edge-tts neural voice**
(en-GB-RyanNeural, pitch -4Hz; Windows SAPI fallback offline).

Privacy/security:
- Non-wake speech is discarded; its transcript is never logged.
- Before enrollment, Coco runs in **enrollment-pending mode**: it hears
  the wake name but executes NOTHING.
- A voice that doesn't match Mohammed's voiceprint is ignored silently.
- The voiceprint is a pragmatic v1 (same room/mic discrimination), not
  security-grade biometrics. Don't rely on it for sensitive actions;
  lock/sleep additionally need a spoken "Coco, yes" confirmation.

## Commands v1
- "Coco, open Spotify / Brave / VS Code / Arthur" (desktop apps; Arthur = Brave app window)
- "Coco, close Spotify / Brave / VS Code"
- "Coco, volume up / down / mute"
- "Coco, what is the time / date"
- "Coco, stop listening" / "Coco, resume"
- "Coco, lock the PC" / "Coco, sleep the PC" (asks for confirmation)
- Anything else: logged to `requests_for_arthur.jsonl` for Arthur and
  acknowledged out loud. Coco does NOT type into Arthur's chat (focus
  stealing was judged unreliable); Arthur reads the log file.

Bare "Coco" → replies "Yes bro?" and listens for the command (voice
still verified on the follow-up).

## Run / enroll / test
```powershell
# Enroll Mohammed's voice (10 sentences, spoken prompts):
powershell -ExecutionPolicy Bypass -File "$env:LOCALAPPDATA\Coco\enroll-coco.ps1"

# Start / stop:
powershell -ExecutionPolicy Bypass -File "$env:LOCALAPPDATA\Coco\start-coco.ps1"
powershell -ExecutionPolicy Bypass -File "$env:LOCALAPPDATA\Coco\stop-coco.ps1"

# Self-test (parser, embedding, mic; --self-test-full adds whisper on synthetic speech):
& "$env:LOCALAPPDATA\Coco\.venv\Scripts\python.exe" "$env:LOCALAPPDATA\Coco\coco.py" --self-test-full
```

## Autostart
Scheduled task **CocoVoiceAssistant** at logon (+20s), hidden,
single-instance via named mutex. ArthurSuitUp and Ctrl+Alt+A are untouched.

## Known limits (v1)
- Wake detection is STT-based (transcribe-then-match), so latency is
  ~1–2s after you finish speaking, and it uses CPU only while speech is
  detected (VAD-gated). A dedicated wake-word model would be faster.
- `tiny.en` STT is fast but imperfect with accents/noise; command words
  are simple and fuzzy-matched. Upgrade path: `base.en`.
- Voiceprint accuracy needs a real-world check with another person's
  voice after enrollment; threshold may need tuning in `voiceprint.json`.


## Access rules (Mohammed, 2026-12-17)

Coco has full desktop control: open/close any installed desktop app by
spoken name (Start Menu fuzzy match), open files/folders on any drive
**except Local Disk C**. C: is forbidden by default; Coco searches/opens
C: only after Mohammed says **"Coco, access for sure"** for that request.
Voice is verified once per hour (session trust), then commands are instant.

## Watchdog (updated 2026-12-18)
- Heartbeat every 15s from mic loop (`data\heartbeat.json`); pause auto-clears after 30 min.
- Scheduled task `CocoWatchdog` runs every **20 minutes** via `watchdog-hidden.vbs` (fully hidden, no PowerShell pop-up).
- Restarts Coco if process missing, heartbeat stale >5 min, or paused >30 min.
- Wake reply is short: "I'm here, partner." / "On command."

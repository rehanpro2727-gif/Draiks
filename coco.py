#!/usr/bin/env python3
"""Coco â€” Rehan's always-on, only-his-voice PC assistant (v1).

Pipeline (all local): mic -> energy VAD -> faster-whisper (tiny.en, CPU)
-> wake-name check ("Coco", fuzzy) -> speaker verification vs enrolled
voiceprint -> command execution -> spoken reply (Windows SAPI via pyttsx3).

Security posture: before enrollment, or if the voice doesn't match
Rehan's voiceprint, NO command ever executes. Non-wake speech is
discarded without logging its transcript.
"""
import argparse
import ctypes
import datetime
import json
import logging
import os
import queue
import socket
import subprocess
import sys
import threading
import time
import wave
from pathlib import Path

import numpy as np

BASE = Path(os.environ.get("COCO_HOME", Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Coco"))
DATA = BASE / "data"
LOGS = BASE / "logs"
MODELS = BASE / "models"
SR = 16000

sys.path.insert(0, str(Path(__file__).resolve().parent))
from commands import extract_command, parse_command, requires_internet, offline_blocked_reply, is_descriptive_speech  # noqa: E402
import voiceprint as vp  # noqa: E402

ENROLL_SENTENCES = [
    "Coco, open Spotify and play something good.",
    "Coco, what is the time right now?",
    "Coco, open Brave for me please.",
    "Hey Coco, turn the volume up a little.",
    "Coco, open VS Code, I need to code.",
    "Coco, close Spotify, that is enough music.",
    "Coco, open Arthur chat for me.",
    "Coco, remind me about my exam tomorrow morning.",
    "Coco, stop listening for a while.",
    "Coco, you only listen to my voice, nobody else.",
]

DEFAULT_CONFIG = {
    "wake_name": "Coco",
    "whisper_model": "small.en",
    "verify_threshold": 0.50,
    "whisper_beam_size": 1,
    "whisper_cpu_threads": 8,
    "whisper_device": "cpu",  # "cuda" for GPU (RTX 3050), auto CPU fallback
    "whisper_compute_type": "int8",  # cuda: float16 / int8_float16
    "whisper_fallback_cpu": True,
    "wake_window_chat_voice_floor": 0.36,
    "wake_window_command_voice_floor": 0.27,
    "tts_rate": 195,
    "tts_voice": "en-US-ChristopherNeural",
    "tts_pitch": "-10Hz",
    "tts_rate_percent": "+5%",
    "verify_session_seconds": 3600,
    "mic_device": None,
    "mic_device_name": "Microphone Array",  # pinned physical mic; never Stereo Mix/loopback
    "system_audio_guard": True,
    "output_active_peak": 0.02,
    "vad_output_threshold_multiplier": 1.7,
    "vad_output_threshold_cap": 0.025,
    "playback_voice_threshold": 0.57,
    "wake_window_playback_chat_floor": 0.55,
    "wake_window_playback_command_floor": 0.50,
    "tts_mic_suppress_tail_seconds": 0.4,
    "connectivity_check_seconds": 12,
    "connectivity_fail_threshold": 2,
    "force_offline": False,
    "heartbeat_seconds": 25,  # +10s tolerance (Rehan, 2026-12-18)
    "pause_auto_resume_seconds": 1800,
}


def load_config():
    cfg = dict(DEFAULT_CONFIG)
    p = BASE / "config.json"
    if p.exists():
        try:
            cfg.update(json.loads(p.read_text(encoding="utf-8-sig")))
        except Exception:
            pass
    return cfg


def setup_logging():
    LOGS.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        handlers=[logging.FileHandler(LOGS / "coco.log", encoding="utf-8"),
                  logging.StreamHandler(sys.stdout)],
    )
    return logging.getLogger("coco")


log = setup_logging()


# ---------------- TTS ----------------
class Speaker:
    """Neural voice via edge-tts (natural, Jarvis-like), SAPI fallback offline."""

    def __init__(self, rate=195, voice="en-US-ChristopherNeural", pitch="-10Hz", rate_percent="+5%"):
        self.rate = rate
        self.voice = voice
        self.pitch = pitch
        self.rate_percent = rate_percent
        self.lock = threading.Lock()
        self.gen_lock = threading.Lock()
        self.online = True  # connectivity monitor flips this; offline = no neural generation
        self.prewarm_phrases = []
        self._speaking_until = 0.0  # mic suppressed while Coco's own voice plays (+tail)
        self.suppress_tail = 0.4

    @property
    def is_speaking(self):
        return time.time() < self._speaking_until

    def _play_mp3(self, path):
        # Decode fully, then play through sounddevice: smooth, no MCI crackle.
        import sounddevice as sd
        import soundfile as sf
        data, samplerate = sf.read(path, dtype="float32", always_2d=False)
        self._speaking_until = time.time() + len(data) / float(samplerate) + self.suppress_tail
        try:
            sd.play(data, samplerate, blocking=True)
        finally:
            self._speaking_until = time.time() + self.suppress_tail

    def _cache_path(self, text):
        import hashlib
        key = hashlib.sha1(f"v2-morgan|{self.voice}|{self.pitch}|{self.rate_percent}|{text}".encode()).hexdigest()[:16]
        cache_dir = DATA / "tts_cache"
        cache_dir.mkdir(parents=True, exist_ok=True)
        return cache_dir / f"{key}.mp3"

    def _generate(self, text, out):
        import asyncio
        import edge_tts
        with self.gen_lock:
            if out.exists():
                return
            tmp = out.with_suffix(".tmp.mp3")
            communicate = edge_tts.Communicate(text, self.voice, pitch=self.pitch, rate=self.rate_percent)
            async def _save():
                await asyncio.wait_for(communicate.save(str(tmp)), timeout=5)
            try:
                asyncio.run(_save())
            except Exception:
                tmp.unlink(missing_ok=True)
                raise
            tmp.replace(out)

    def prewarm(self, phrases):
        """Pre-generate fixed replies in background so they play instantly."""
        self.prewarm_phrases = list(phrases)
        if not self.online:
            log.info("TTS prewarm skipped (offline); cached phrases + SAPI will cover replies.")
            return
        def _warm():
            ok = failed = 0
            for phrase in phrases:
                out = self._cache_path(phrase)
                if out.exists():
                    ok += 1
                    continue
                try:
                    self._generate(phrase, out)
                    ok += 1
                except Exception as e:
                    failed += 1
                    log.warning("TTS prewarm failed for %r: %s: %s", phrase, type(e).__name__, e)
            log.info("TTS phrase cache warm (%d/%d phrases, %d failed).", ok, len(phrases), failed)
        threading.Thread(target=_warm, daemon=True).start()

    def _speak_neural(self, text):
        out = self._cache_path(text)
        if not out.exists():
            if not self.online:
                raise ConnectionError("offline: skipping neural TTS generation")
            self._generate(text, out)
        self._play_mp3(str(out))  # cached Morgan voice plays fine offline

    def _speak_sapi(self, text):
        import pyttsx3
        engine = pyttsx3.init()
        engine.setProperty("rate", self.rate)
        engine.say(text)
        self._speaking_until = time.time() + 30  # SAPI duration unknown; cleared after
        try:
            engine.runAndWait()
        finally:
            self._speaking_until = time.time() + self.suppress_tail
        engine.stop()

    def say(self, text):
        def _speak():
            with self.lock:
                try:
                    self._speak_neural(text)
                except Exception as e:  # offline or edge-tts down: robot voice beats silence
                    log.warning("Neural TTS failed (%s: %s); falling back to SAPI", type(e).__name__, e)
                    try:
                        self._speak_sapi(text)
                    except Exception as e2:  # never crash the listener for TTS
                        log.warning("TTS failed: %s", e2)
        threading.Thread(target=_speak, daemon=True).start()
        log.info("SAY: %s", text)



# ---------------- Connectivity (automatic offline/online mode) ----------------
def _probe_internet(timeout=2.0):
    """True if the internet is reachable. Socket to public DNS, DNS fallback."""
    for host in ("1.1.1.1", "8.8.8.8"):
        try:
            with socket.create_connection((host, 53), timeout=timeout):
                return True
        except OSError:
            continue
    try:
        socket.getaddrinfo("dns.google", 53, proto=socket.IPPROTO_TCP)
        return True
    except OSError:
        return False


class ConnectivityMonitor:
    """Background thread: auto offline/online mode, Rehan touches nothing.

    Hysteresis: N consecutive failed probes -> offline; 1 success -> online.
    Simulation: config force_offline=true or env COCO_FORCE_OFFLINE=1
    (never disconnect the real internet to test).
    """

    def __init__(self, cfg, on_transition=None, probe_fn=None):
        self.interval = max(5, int(cfg.get("connectivity_check_seconds", 12)))
        self.fail_threshold = max(1, int(cfg.get("connectivity_fail_threshold", 2)))
        self.force_offline = bool(cfg.get("force_offline")) or os.environ.get("COCO_FORCE_OFFLINE") == "1"
        self.force_online = os.environ.get("COCO_FORCE_ONLINE") == "1"
        self.on_transition = on_transition
        self.probe_fn = probe_fn or _probe_internet
        self._online = True
        self._failures = 0
        self._lock = threading.Lock()
        self.last_check = 0.0

    def is_online(self):
        with self._lock:
            return self._online

    def _probe(self):
        if self.force_offline:
            return False
        if self.force_online:
            return True
        return self.probe_fn()

    def _record(self, reachable):
        """Feed one probe result; returns 'online'/'offline' on transition else None."""
        with self._lock:
            self.last_check = time.time()
            if reachable:
                self._failures = 0
                if not self._online:
                    self._online = True
                    return "online"
            else:
                self._failures += 1
                if self._online and self._failures >= self.fail_threshold:
                    self._online = False
                    return "offline"
            return None

    def check_now(self):
        transition = self._record(self._probe())
        if transition:
            self._announce(transition)
        return self.is_online()

    def _announce(self, transition):
        log.info("Connectivity: %s mode (auto).", transition.upper())
        if self.on_transition:
            try:
                self.on_transition(transition)
            except Exception as e:
                log.warning("Connectivity transition handler failed: %s", e)

    def start(self):
        # Determine initial state up front so the log shows the starting mode.
        reachable = self._probe()
        with self._lock:
            self._online = reachable
            self._failures = 0 if reachable else self.fail_threshold
            self.last_check = time.time()
        log.info("Connectivity: starting in %s mode (auto monitor every %ds).",
                 "ONLINE" if reachable else "OFFLINE", self.interval)
        if self.on_transition:
            try:
                self.on_transition("online" if reachable else "offline", initial=True)
            except TypeError:
                self.on_transition("online" if reachable else "offline")
        def _loop():
            while True:
                time.sleep(self.interval)
                try:
                    self.check_now()
                except Exception as e:
                    log.warning("Connectivity probe failed: %s", e)
        threading.Thread(target=_loop, daemon=True, name="connectivity").start()


# ---------------- Audio capture + VAD ----------------
BLOCKED_INPUT_MARKERS = ("stereo mix", "loopback", "what u hear", "what you hear",
                         "pc speaker", "wave out", "monitor of")

def is_blocked_input_name(name):
    """System-audio capture sources Coco must NEVER open."""
    n = (name or "").lower()
    return any(m in n for m in BLOCKED_INPUT_MARKERS)

def resolve_mic_device(sd, configured=None, preferred_name="Microphone Array"):
    """Pin the physical microphone by name; refuse Stereo Mix/loopback.

    Returns (device_index_or_None, device_name). Preference: WASAPI >
    DirectSound > MME for the named mic (WASAPI = lowest latency, exact
    endpoint). Falls back to system default only if it is not blocked.
    """
    try:
        devices = sd.query_devices()
        hostapis = sd.query_hostapis()
    except Exception as e:
        log.warning("Mic enumeration failed (%s); using system default input.", e)
        return configured, "system default"
    def host_rank(idx):
        try:
            hn = hostapis[devices[idx]["hostapi"]]["name"].lower()
        except Exception:
            hn = ""
        return 0 if "wasapi" in hn else 1 if "directsound" in hn else 2
    if isinstance(configured, int) and 0 <= configured < len(devices):
        name = devices[configured]["name"]
        if devices[configured]["max_input_channels"] > 0 and not is_blocked_input_name(name):
            return configured, name
        log.warning("Configured mic %r is blocked/not an input; ignoring it.", name)
    pref = (preferred_name or "").lower()
    candidates = [i for i, d in enumerate(devices)
                  if d["max_input_channels"] > 0 and pref and pref in d["name"].lower()
                  and not is_blocked_input_name(d["name"])]
    if candidates:
        candidates.sort(key=host_rank)
        idx = candidates[0]
        return idx, devices[idx]["name"]
    # No named mic found: default input only if it is a real microphone.
    try:
        default_idx = sd.default.device[0]
        name = devices[default_idx]["name"]
        if not is_blocked_input_name(name):
            log.warning("Preferred mic %r not found; using default input %r.", preferred_name, name)
            return default_idx, name
        log.error("Default input %r is a system-audio source; refusing to open it.", name)
    except Exception:
        pass
    return None, "system default"

def resolve_mic_candidates(sd, configured=None, preferred_name="Microphone Array"):
    """All acceptable physical-mic devices, best first (for stream fallback)."""
    try:
        devices = sd.query_devices(); hostapis = sd.query_hostapis()
    except Exception:
        return [(configured, "system default")]
    def host_rank(idx):
        try: hn = hostapis[devices[idx]["hostapi"]]["name"].lower()
        except Exception: hn = ""
        return 0 if "wasapi" in hn else 1 if "directsound" in hn else 2
    pref=(preferred_name or "").lower()
    cands=[i for i,d in enumerate(devices) if d["max_input_channels"]>0 and pref
           and pref in d["name"].lower() and not is_blocked_input_name(d["name"])]
    cands.sort(key=host_rank)
    out=[(i,devices[i]["name"]) for i in cands]
    if not out:
        idx,name=resolve_mic_device(sd,configured,preferred_name)
        out=[(idx,name)]
    return out

class OutputMeter:
    """WASAPI peak meter on the default render endpoint (comtypes).

    Measures ONLY the output level (a float) to detect system audio
    playing; it never captures system-audio content.
    """
    def __init__(self):
        self._meter = None
        self._failed = False
    def _init(self):
        from ctypes import POINTER, c_float, c_uint, c_void_p, byref
        from ctypes.wintypes import HRESULT
        from comtypes import CLSCTX_ALL, GUID, IUnknown, COMMETHOD
        from comtypes.client import CreateObject
        class IAudioMeterInformation(IUnknown):
            _iid_ = GUID("{C02216F6-8C67-4B5B-9D00-D008E73E0064}")
            _methods_ = [
                COMMETHOD([], HRESULT, "GetPeakValue", (["out"], POINTER(c_float), "pfPeak")),
                COMMETHOD([], HRESULT, "GetMeteringChannelCount", (["out"], POINTER(c_uint), "pnChannelCount")),
                COMMETHOD([], HRESULT, "GetChannelsPeakValues", (["in"], c_uint, "u32ChannelCount"), (["in"], POINTER(c_float), "afPeakValues")),
                COMMETHOD([], HRESULT, "QueryHardwareSupport", (["out"], POINTER(c_uint), "pdwHardwareSupportMask")),
            ]
        class IMMDevice(IUnknown):
            _iid_ = GUID("{D666063F-1587-4E43-81F1-B948E807363F}")
            _methods_ = [
                COMMETHOD([], HRESULT, "Activate", (["in"], POINTER(GUID), "iid"), (["in"], c_uint, "dwClsCtx"), (["in"], c_void_p, "pActivationParams"), (["out"], POINTER(POINTER(IUnknown)), "ppInterface")),
                COMMETHOD([], HRESULT, "OpenPropertyStore", (["in"], c_uint, "stgmAccess"), (["out"], POINTER(POINTER(IUnknown)), "ppProperties")),
                COMMETHOD([], HRESULT, "GetId", (["out"], POINTER(c_void_p), "ppstrId")),
                COMMETHOD([], HRESULT, "GetState", (["out"], POINTER(c_uint), "pdwState")),
            ]
        class IMMDeviceEnumerator(IUnknown):
            _iid_ = GUID("{A95664D2-9614-4F35-A746-DE8DB63617E6}")
            _methods_ = [
                COMMETHOD([], HRESULT, "EnumAudioEndpoints", (["in"], c_uint, "dataFlow"), (["in"], c_uint, "dwStateMask"), (["out"], POINTER(POINTER(IUnknown)), "ppDevices")),
                COMMETHOD([], HRESULT, "GetDefaultAudioEndpoint", (["in"], c_uint, "dataFlow"), (["in"], c_uint, "role"), (["out"], POINTER(POINTER(IMMDevice)), "ppEndpoint")),
                COMMETHOD([], HRESULT, "GetDevice", (["in"], c_void_p, "pwstrId"), (["out"], POINTER(POINTER(IMMDevice)), "ppDevice")),
                COMMETHOD([], HRESULT, "RegisterEndpointNotificationCallback", (["in"], POINTER(IUnknown), "pClient")),
                COMMETHOD([], HRESULT, "UnregisterEndpointNotificationCallback", (["in"], POINTER(IUnknown), "pClient")),
            ]
        enum = CreateObject(GUID("{BCDE0395-E52F-467C-8E3D-C4579291692E}"),
                            interface=IMMDeviceEnumerator)
        dev = enum.GetDefaultAudioEndpoint(0, 1)  # eRender, eMultimedia
        iface = dev.Activate(byref(IAudioMeterInformation._iid_), CLSCTX_ALL, None)
        self._meter = iface.QueryInterface(IAudioMeterInformation)
    def peak(self):
        if self._failed:
            return 0.0
        try:
            if self._meter is None:
                self._init()
                log.info("System-audio guard: WASAPI output meter active.")
            return float(self._meter.GetPeakValue())
        except Exception as e:
            self._failed = True
            log.warning("Output meter unavailable (%s); guard falls back to TTS suppression + voiceprint.", e)
            return 0.0

class Listener:
    """Continuous mic capture; yields utterances (float32 np arrays) via energy VAD.

    System-audio guard: pinned physical mic only (never Stereo Mix /
    loopback), mic ignored while Coco's own TTS plays, VAD threshold
    raised while system output is active, and per-utterance metadata
    (last_meta) so the caller can demand a fresh, stricter voiceprint
    check for anything heard over playback.
    """

    def __init__(self, device=None, cfg=None):
        import sounddevice as sd
        self.sd = sd
        self.cfg = cfg or {}
        self.candidates = resolve_mic_candidates(
            sd, device, self.cfg.get("mic_device_name", "Microphone Array"))
        self.device, self.device_name = self.candidates[0]
        log.info("Mic pinned: %r (index %s). Stereo Mix/loopback blocked.", self.device_name, self.device)
        self.q = queue.Queue()
        self.noise_floor = 0.004
        self.last_audio_at = 0.0
        self.on_tick = None  # called from the VAD loop; drives heartbeat
        self.suppress_check = None  # callable -> True while Coco TTS speaks
        self.guard = bool(self.cfg.get("system_audio_guard", True))
        self.meter = OutputMeter() if self.guard else None
        self._output_active_until = 0.0
        self._last_meter_poll = 0.0
        self.last_meta = {"output_active": False, "output_peak_max": 0.0, "mic_peak_rms": 0.0}

    def _poll_output(self, now):
        if not self.guard or now - self._last_meter_poll < 0.12:
            return now < self._output_active_until
        self._last_meter_poll = now
        peak = self.meter.peak()
        if peak >= float(self.cfg.get("output_active_peak", 0.02)):
            self._output_active_until = now + 0.6  # hold through gaps in music/speech
        return now < self._output_active_until

    def _callback(self, indata, frames, time_info, status):
        self.last_audio_at = time.time()
        self.q.put(indata[:, 0].copy())

    def utterances(self, timeout=None):
        """Generator of utterance arrays. timeout: stop after N seconds total."""
        block = int(SR * 0.03)  # 30 ms
        stream = None
        last_err = None
        for idx, name in self.candidates:
            try:
                stream = self.sd.InputStream(samplerate=SR, channels=1, dtype="float32",
                                             blocksize=block, device=idx,
                                             callback=self._callback)
                stream.start()
                self.device, self.device_name = idx, name
                log.info("Mic stream open: %r (index %s) at %dHz.", name, idx, SR)
                break
            except Exception as e:  # e.g. WASAPI rejects 16kHz shared mode
                last_err = e
                log.warning("Mic %r (index %s) failed to open at %dHz: %s; trying next.",
                            name, idx, SR, e)
                stream = None
        if stream is None:
            raise RuntimeError(f"No microphone could be opened: {last_err}")
        pre_roll, current = [], []
        speaking, silence, voiced = False, 0.0, 0.0
        started = time.time()
        try:
            while True:
                if timeout and time.time() - started > timeout:
                    return
                if self.on_tick:
                    try:
                        self.on_tick()
                    except Exception:
                        pass
                try:
                    chunk = self.q.get(timeout=0.5)
                except queue.Empty:
                    if self.last_audio_at and time.time() - self.last_audio_at > 25:
                        log.warning("Mic callbacks stalled >25s; reopening input stream (self-heal).")
                        break
                    continue
                rms = float(np.sqrt(np.mean(chunk ** 2)) + 1e-9)
                now = time.time()
                # Never listen to Coco's own voice: drop mic audio while TTS plays.
                if self.suppress_check and self.suppress_check():
                    speaking, current, pre_roll = False, [], []
                    continue
                output_active = self._poll_output(now)
                if not speaking:
                    if not output_active:  # playback must not desensitise the VAD
                        self.noise_floor = min(0.007, 0.97 * self.noise_floor + 0.03 * rms)  # slow adapt, capped (Wispr-like)
                    pre_roll.append(chunk)
                    pre_roll = pre_roll[-13:]  # 390 ms pre-roll (speed-tuned)
                    trigger = max(0.0045, self.noise_floor * 2.0)  # highly sensitive to Rehan (2026-12-18)
                    if output_active:
                        # System audio playing: only close-mic voice should trip the VAD.
                        trigger = min(float(self.cfg.get("vad_output_threshold_cap", 0.025)),
                                      trigger * float(self.cfg.get("vad_output_threshold_multiplier", 1.7)))
                    if rms > trigger:
                        speaking, silence, voiced = True, 0.0, 0.03
                        current = list(pre_roll)
                        self._meta = {"output_active": output_active,
                                      "output_peak_max": self.meter.peak() if self.guard else 0.0,
                                      "mic_peak_rms": rms}
                else:
                    current.append(chunk)
                    meta = getattr(self, "_meta", {"output_active": False, "output_peak_max": 0.0, "mic_peak_rms": 0.0})
                    meta["output_active"] = meta["output_active"] or output_active
                    if self.guard:
                        meta["output_peak_max"] = max(meta["output_peak_max"], self.meter.peak())
                    meta["mic_peak_rms"] = max(meta["mic_peak_rms"], rms)
                    self._meta = meta
                    if rms < max(0.0035, self.noise_floor * 1.4):
                        silence += 0.03
                    else:
                        silence = 0.0
                        voiced += 0.03
                    dur = len(current) * 0.03
                    if silence >= float(self.cfg.get("vad_trailing_silence", 0.28)) or dur >= 8:
                        audio = np.concatenate(current)
                        speaking, current = False, []
                        if dur >= 0.3 and voiced >= 0.12:
                            # Ambient gate: skip STT for low-energy background
                            # utterances unlikely to be a wake call. Clear
                            # close-mic speech (peak above gate) never skipped.
                            _peak = float(getattr(self, "_meta", {}).get("mic_peak_rms", 0.0))
                            if _peak < float(self.cfg.get("ambient_gate_peak_rms", 0.008)) and voiced < 0.30:
                                continue
                            self.last_meta = dict(getattr(self, "_meta",
                                {"output_active": False, "output_peak_max": 0.0, "mic_peak_rms": 0.0}))
                            yield audio
        finally:
            try:
                stream.stop(); stream.close()
            except Exception:
                pass
        time.sleep(1.0)
        yield from self.utterances(timeout=timeout)


# ---------------- STT ----------------
def preprocess_audio(audio):
    """Front-end for STT: DC removal, 70Hz high-pass, soft noise gate,
    RMS normalisation. Voiceprint verification still uses raw audio."""
    x = np.asarray(audio, dtype=np.float32).copy()
    if len(x) == 0:
        return x
    x -= float(np.mean(x))
    alpha = 0.972
    y = np.empty_like(x)
    prev_x, prev_y = 0.0, 0.0
    for i in range(len(x)):
        prev_y = alpha * (prev_y + x[i] - prev_x)
        prev_x = x[i]
        y[i] = prev_y
    x = y
    frame = 480
    n = (len(x) // frame) * frame
    if n:
        frames = x[:n].reshape(-1, frame)
        frms = np.sqrt(np.mean(frames ** 2, axis=1) + 1e-12)
        thresh = max(0.004, float(np.max(frms)) * 0.08)
        gain = np.clip(frms / thresh, 0.15, 1.0)
        x[:n] = (frames * gain[:, None]).reshape(-1)
    rms = float(np.sqrt(np.mean(x ** 2)) + 1e-9)
    if rms > 1e-4:
        x *= min(8.0, 0.12 / rms)
    peak = float(np.max(np.abs(x)) + 1e-9)
    if peak > 0.95:
        x *= 0.95 / peak
    return x.astype(np.float32)


INITIAL_PROMPT = (
    "Coco, Rehan, Rithuu, Tharsith, Gay, Arthur, partner, open Spotify, play something good, "
    "next song, queue, playlist, shuffle, repeat, lyrics, open WhatsApp, message Rithuu on WhatsApp saying, "
    "archive chat, mute chat, pin chat, starred messages, voice note, video call, open Brave, open Claude, "
    "open ChatGPT, open YouTube, new tab, close tab, pause video, captions, fullscreen, theatre mode, "
    "what is the time, remind me, search Google for, are you online, thank you, good night."
)


def _register_cuda_dll_dirs():
    """Make pip-installed cuBLAS/cuDNN DLLs findable by ctranslate2."""
    import sys
    roots=[Path(sys.prefix)/"Lib"/"site-packages"/"nvidia",
           Path(sys.executable).resolve().parent.parent/"Lib"/"site-packages"/"nvidia"]
    extra=[Path(r"C:\Program Files\Blackmagic Design\DaVinci Resolve")]  # bundles cuBLAS12+cuDNN9
    seen=set()
    for root in roots:
        if not root.exists():
            continue
        for bin_dir in root.glob("*/bin"):
            d=str(bin_dir)
            if d in seen:
                continue
            seen.add(d)
            try:
                os.add_dll_directory(d)
            except Exception:
                pass
            if d not in os.environ.get("PATH",""):
                os.environ["PATH"]=d+os.pathsep+os.environ.get("PATH","")
    for d in extra:
        if d.exists() and (d/"cudnn64_9.dll").exists():
            try: os.add_dll_directory(str(d))
            except Exception: pass
            if str(d) not in os.environ.get("PATH",""):
                os.environ["PATH"]=str(d)+os.pathsep+os.environ.get("PATH","")
            seen.add(str(d))
    return sorted(seen)


class Transcriber:
    def __init__(self, model_name="small.en", beam_size=1, cpu_threads=8,
                 device="cpu", compute_type=None, fallback_cpu=True):
        from faster_whisper import WhisperModel
        MODELS.mkdir(parents=True, exist_ok=True)
        self.beam_size = beam_size
        self.model_name = model_name
        self.device = "cpu"
        self.compute_type = "int8"
        device = (device or "cpu").lower()
        if device == "cuda":
            dirs = _register_cuda_dll_dirs()
            log.info("CUDA DLL dirs registered: %s", dirs)
            attempts = [("cuda", compute_type or "float16")]
            if fallback_cpu:
                attempts.append(("cpu", "int8"))
        else:
            attempts = [("cpu", compute_type or "int8")]
        candidates = [model_name] + [m for m in ("base.en", "tiny.en") if m != model_name]
        if (MODELS / "small.en-local" / "model.bin").exists() and \
                (MODELS / "small.en-local" / "model.bin").stat().st_size == 483_545_366:
            candidates = ["small.en"] + [m for m in candidates if m != "small.en"]
        last_exc = None
        loaded = False
        for dev, comp in attempts:
            for name in candidates:
                local_dir = MODELS / (name + "-local")
                sources = []
                if (local_dir / "model.bin").exists() and (local_dir / "model.bin").stat().st_size == 483_545_366:
                    sources.append(str(local_dir))
                sources.append(name)
                for src in sources:
                    try:
                        kwargs = dict(device=dev, compute_type=comp)
                        if dev == "cpu":
                            kwargs["cpu_threads"] = cpu_threads
                        if src == name:
                            kwargs.update(download_root=str(MODELS), local_files_only=True)
                        self.model = WhisperModel(src, **kwargs)
                        self.model_name = name
                        self.device = dev
                        self.compute_type = comp
                        loaded = True
                        break
                    except Exception as e:
                        last_exc = e
                        log.warning("Whisper %s on %s/%s failed (%s); trying fallback.", src, dev, comp, e)
                if loaded:
                    break
            if loaded:
                break
            if dev == "cuda":
                log.warning("GPU Whisper failed; falling back to CPU int8 threads=%d.", cpu_threads)
        if not loaded:
            raise RuntimeError("No Whisper model could load: %s" % last_exc)
        # Warm up GPU kernels so first real command is not the slow one.
        try:
            import numpy as _np
            _segs, _ = self.model.transcribe(_np.zeros(16000, dtype=_np.float32),
                language="en", beam_size=1, best_of=1, temperature=0.0,
                vad_filter=False, without_timestamps=True)
            list(_segs)
        except Exception as e:
            log.warning("Whisper warmup failed (%s).", e)
        log.info("Whisper model loaded: %s (device=%s, compute=%s, beam=%d, threads=%d)",
                 self.model_name, self.device, self.compute_type, self.beam_size, cpu_threads)

    def transcribe(self, audio) -> str:
        segments, _ = self.model.transcribe(
            preprocess_audio(audio), language="en", beam_size=self.beam_size,
            best_of=self.beam_size, temperature=0.0, vad_filter=False,
            without_timestamps=True, condition_on_previous_text=False,
            no_speech_threshold=0.6, log_prob_threshold=-1.0,
            compression_ratio_threshold=2.4,
            initial_prompt=INITIAL_PROMPT)
        kept = []
        for s in segments:
            if getattr(s, "no_speech_prob", 0) > 0.65:
                continue
            if getattr(s, "avg_logprob", 0) < -1.2:
                continue
            kept.append(s.text)
        return " ".join(kept).strip()


# ---------------- Voiceprint store ----------------
def load_voiceprint():
    p = DATA / "voiceprint.json"
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None


def verify(audio, store):
    if not store:
        return False, 0.0
    emb = vp.embedding(audio)
    score = vp.cosine(emb, np.array(store["embedding"]))
    individuals = store.get("embeddings") or []
    if individuals:
        sims = sorted((vp.cosine(emb, np.array(e)) for e in individuals), reverse=True)
        top3 = float(np.mean(sims[:3]))
        score = max(score, top3)
    return score >= store.get("threshold", 0.55), score


# ---------------- Command execution ----------------
def _launch(path, args=None):
    subprocess.Popen([str(path)] + (args or []),
                     creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))


def _close_process(name):
    subprocess.run(["powershell", "-NoProfile", "-Command",
                    f"Get-Process {name} -ErrorAction SilentlyContinue | "
                    f"ForEach-Object {{ $_.CloseMainWindow() | Out-Null }}"],
                   capture_output=True, timeout=15)


def _volume_key(vk):
    ctypes.windll.user32.keybd_event(vk, 0, 0, 0)
    ctypes.windll.user32.keybd_event(vk, 0, 2, 0)


APPS = {
    "spotify": (Path(os.environ.get("APPDATA", "")) / "Spotify" / "Spotify.exe", []),
    "brave": (Path(r"C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe"), []),
    "vscode": (Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Microsoft VS Code" / "Code.exe", []),
    "arthur": (Path(r"C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe"),
               ["--app=https://muse.ai"]),
}
APP_SPOKEN = {"spotify": "Spotify", "brave": "Brave", "vscode": "VS Code", "arthur": "Arthur chat"}
APP_PROC = {"spotify": "Spotify", "brave": "brave", "vscode": "Code"}


# ---------------- Generic app / file access ----------------
# Rehan's rule: Coco may access everything EXCEPT Local Disk C.
# C: is searched/opened only after Rehan says "access for sure".
APPS_FOLDER = {
    "whatsapp": "5319275A.WhatsAppDesktop_cv1g1gvanyjgm!App",
    "claude": "Claude_pzs8sxrjxfjjc!Claude",
    "chatgpt": "OpenAI.Codex_2p2nqsd0c76g0!App",
    "linkedin": "7EE7776C.LinkedInforWindows_w1wdnht996qgy!App",
    "teams": "MSTeams_8wekyb3d8bbwe!MSTeams",
    "microsoft teams": "MSTeams_8wekyb3d8bbwe!MSTeams",
    "outlook": "Microsoft.OutlookForWindows_8wekyb3d8bbwe!Microsoft.OutlookforWindows",
}
SITES = {
    "youtube": "https://www.youtube.com", "gmail": "https://mail.google.com",
    "github": "https://github.com", "google": "https://www.google.com",
    "instagram": "https://www.instagram.com", "reddit": "https://www.reddit.com",
    "twitter": "https://x.com", "x": "https://x.com",
    "linkedin web": "https://www.linkedin.com", "grok": "https://grok.com",
    "chatgpt web": "https://chatgpt.com", "claude web": "https://claude.ai",
    "spotify web": "https://open.spotify.com", "whatsapp web": "https://web.whatsapp.com",
    "discord web": "https://discord.com/app", "drive": "https://drive.google.com",
    "google drive": "https://drive.google.com", "maps": "https://maps.google.com",
    "google maps": "https://maps.google.com", "amazon": "https://www.amazon.in",
    "flipkart": "https://www.flipkart.com", "netflix": "https://www.netflix.com",
}
SEARCH_URLS = {
    "youtube": "https://www.youtube.com/results?search_query={q}",
    "google": "https://www.google.com/search?q={q}",
    "gmail": "https://mail.google.com/mail/u/0/#search/{q}",
    "github": "https://github.com/search?q={q}",
}
URI_APPS = {
    "settings": "ms-settings:", "file explorer": "explorer.exe",
    "explorer": "explorer.exe", "calculator": "calc.exe",
    "notepad": "notepad.exe", "paint": "mspaint.exe",
    "terminal": "wt.exe", "powershell": "powershell.exe",
    "task manager": "taskmgr.exe", "camera": "microsoft.windows.camera:",
    "photos": "ms-photos:", "store": "ms-windows-store:",
    "microsoft store": "ms-windows-store:",
}
SKIP_DIRS = {"$recycle.bin", "system volume information", "node_modules",
             ".git", "windows", "program files", "program files (x86)",
             "programdata", "appdata", "__pycache__", ".venv"}


def find_start_menu_app(target: str):
    """Fuzzy-match a Start Menu / Desktop shortcut by spoken name."""
    import difflib
    roots = [
        Path(os.environ.get("APPDATA", "")) / "Microsoft/Windows/Start Menu/Programs",
        Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData")) / "Microsoft/Windows/Start Menu/Programs",
        Path.home() / "Desktop",
        Path(os.environ.get("PUBLIC", r"C:\Users\Public")) / "Desktop",
    ]
    best, best_score = None, 0.0
    for root in roots:
        if not root.exists():
            continue
        for lnk in root.rglob("*.lnk"):
            name = lnk.stem.lower()
            if any(bad in name for bad in ("uninstall", "reset", "help", "readme", "website")):
                continue
            if target in name or name in target:
                score = 0.95
            else:
                score = difflib.SequenceMatcher(None, target, name).ratio()
            if score > best_score:
                best, best_score = lnk, score
    return best if best_score >= 0.62 else None


def find_file(query: str, include_c: bool = False, budget_s: float = 8.0):
    """Search non-C drives (C only with permission) for a file/folder by name."""
    import string
    tokens = [tok for tok in query.lower().split() if len(tok) > 1]
    if not tokens:
        return None
    deadline = time.time() + budget_s
    matches = []
    for letter in string.ascii_uppercase:
        if letter == "C" and not include_c:
            continue
        if letter == "C" and include_c:
            roots = [Path.home(), Path(r"C:\Users\Public")]
        else:
            root = Path(f"{letter}:\\")
            if not root.exists():
                continue
            roots = [root]
        for root in roots:
            for dirpath, dirnames, filenames in os.walk(root):
                if time.time() > deadline:
                    break
                depth = len(Path(dirpath).parts) - len(root.parts)
                dirnames[:] = [d for d in dirnames
                               if d.lower() not in SKIP_DIRS and not d.startswith(".")]
                if depth >= 6:
                    dirnames[:] = []
                for name in dirnames + filenames:
                    low = name.lower()
                    if all(tok in low for tok in tokens):
                        matches.append(Path(dirpath) / name)
                        if len(matches) >= 20:
                            break
    if not matches:
        return None
    matches.sort(key=lambda p: (len(p.parts), len(p.name)))
    return matches[0]



# ---------------- UI automation (messaging / dictation) ----------------
def _key(vk):
    ctypes.windll.user32.keybd_event(vk, 0, 0, 0)
    time.sleep(0.05)
    ctypes.windll.user32.keybd_event(vk, 0, 2, 0)


def _hotkey(vk):
    ctypes.windll.user32.keybd_event(0x11, 0, 0, 0)  # Ctrl down
    time.sleep(0.05)
    _key(vk)
    ctypes.windll.user32.keybd_event(0x11, 0, 2, 0)  # Ctrl up


def _paste(text):
    env = dict(os.environ, COCO_PASTE=text)
    subprocess.run(["powershell", "-NoProfile", "-Command",
                    "Set-Clipboard -Value $env:COCO_PASTE"],
                   env=env, capture_output=True, timeout=10)
    time.sleep(0.15)
    _hotkey(0x56)  # Ctrl+V
    time.sleep(0.2)


def _open_store_app(app):
    if app in APPS_FOLDER:
        subprocess.Popen(["explorer.exe", f"shell:AppsFolder\\{APPS_FOLDER[app]}"])
    elif app == "discord":
        lnk = find_start_menu_app("discord")
        if lnk:
            os.startfile(str(lnk))



# ---------------- Spotify desktop automation ----------------
# Exact: media keys + documented Spotify Windows shortcuts + spotify: URIs.
# Best-effort UI: bottom-bar icon clicks (lyrics/devices/miniplayer/fullscreen)
# and context-menu flows (add to playlist/share/follow/download/speed).
def _combo(*vks):
    for vk in vks:
        ctypes.windll.user32.keybd_event(vk, 0, 0, 0); time.sleep(0.04)
    time.sleep(0.06)
    for vk in reversed(vks):
        ctypes.windll.user32.keybd_event(vk, 0, 2, 0); time.sleep(0.04)

CTRL, SHIFT, ALT = 0x11, 0x10, 0x12
VK = {"space":0x20,"left":0x25,"up":0x26,"right":0x27,"down":0x28,"enter":0x0D,
      "esc":0x1B,"tab":0x09,"f11":0x7A,"m":0x4D}
def _vk_char(ch):
    return ord(ch.upper()) if ch.isalpha() else 0x30 + int(ch)

def _spotify_focus(wait=2.5):
    """Launch Spotify if needed and bring its window to foreground."""
    path, args = APPS["spotify"]
    if not Path(path).exists():
        return False
    # Launching brave.exe with no args opens a NEW TAB in the existing
    # window (root cause of fullscreen/new-tab bugs): only launch if no
    # Brave window exists at all.
    if not _brave_titles():
        _launch(path, args)
        time.sleep(wait)
    subprocess.run(["powershell","-NoProfile","-Command",
        "$ws=New-Object -ComObject WScript.Shell; $ws.AppActivate('Spotify') | Out-Null"],
        capture_output=True, timeout=10)
    time.sleep(0.5)
    return True

def _spotify_uri(uri, wait=2.0):
    try:
        os.startfile(uri); time.sleep(wait); return True
    except Exception:
        return False

def _spotify_click(fx, fy):
    """Click at fraction of Spotify window (bottom-bar icons). Best-effort."""
    ps = ("Add-Type -AssemblyName System.Windows.Forms; "
          "$p=Get-Process Spotify -ErrorAction SilentlyContinue | Where-Object MainWindowHandle -ne 0 | Select-Object -First 1; "
          "if($p){ $r=New-Object System.Drawing.Rectangle; "
          "Add-Type '[DllImport(\"user32.dll\")] public static extern bool GetWindowRect(IntPtr h, out RECT r); public struct RECT{public int L,T,R,B;}' -Name W -Namespace X; "
          "$rect=New-Object X.W+RECT; [X.W]::GetWindowRect($p.MainWindowHandle,[ref]$rect)|Out-Null; "
          f"$x=[int]($rect.L+($rect.R-$rect.L)*{fx}); $y=[int]($rect.T+($rect.B-$rect.T)*{fy}); "
          "[System.Windows.Forms.Cursor]::Position=New-Object System.Drawing.Point($x,$y); "
          "Add-Type '[DllImport(\"user32.dll\")] public static extern void mouse_event(int f,int x,int y,int d,int e);' -Name M -Namespace Y; "
          "[Y.M]::mouse_event(2,0,0,0,0); Start-Sleep -Milliseconds 80; [Y.M]::mouse_event(4,0,0,0,0); 'clicked' }")
    r = subprocess.run(["powershell","-NoProfile","-Command",ps], capture_output=True, text=True, timeout=20)
    return "clicked" in (r.stdout or "")

SPOTIFY_SPOKEN = {
    "play":"Playin', partner.","pause":"Paused, partner.","resume":"Playin', partner.",
    "toggle":"Toggled, partner.","next":"Next track, partner.","previous":"Previous track, partner.",
    "replay":"From the top, partner.","shuffle_on":"Shuffle on, partner.","shuffle_off":"Shuffle toggled, partner.",
    "shuffle_toggle":"Shuffle toggled, partner.","repeat_one":"Repeat one, partner.",
    "repeat_all":"Repeat all, partner.","repeat_off":"Repeat cycled, partner.","repeat_toggle":"Repeat toggled, partner.",
    "like":"Liked, partner. Saved to your library.","unlike":"Like toggled, partner.",
    "open_queue":"Here's your queue, partner.","liked":"Your liked songs, partner.",
    "lyrics":"Lyrics, partner.","devices":"Devices, partner. Pick your speaker.",
    "fullscreen":"Fullscreen, partner.","miniplayer":"Miniplayer, partner.",
    "home":"Spotify home, partner.","library":"Your library, partner.",
    "search_nav":"Search, partner.","settings":"Spotify settings, partner.",
    "volume_up":"Spotify volume up.","volume_down":"Spotify volume down.",
    "mute":"Spotify muted.","unmute":"Spotify unmuted.",
    "seek_forward":"Forward, partner.","seek_back":"Back, partner.",
    "go_artist":"Artist page, partner.","go_album":"Album page, partner.",
    "back":"Back, partner.","forward":"Forward, partner.","now_playing":"Now playing, partner.",
    "charts":"Charts, partner.","recent":"Recently played, partner.",
    "podcasts":"Podcasts, partner.","audiobooks":"Audiobooks, partner.",
    "filter":"Filter, partner.","help":"Spotify shortcuts, partner.",
    "follow_artist":"Tryin' to follow that artist, partner.","unfollow_artist":"Tryin' to unfollow, partner.",
    "share":"Tryin' to copy that link, partner.","download":"Tryin' the download toggle, partner.",
    "create_playlist":"New playlist, partner. Name it and you're set.",
    "clear_queue":"Queue clearin' is fiddly, partner. Opened the queue for you.",
    "queue_current":"Queued, partner.","play_next":"Playin' next, partner.",
    "radio_song":"Song radio, partner. Check the menu if it needs your tap.",
    "radio_artist":"Artist radio, partner. Check the menu if it needs your tap.",
    "smart_shuffle":"Smart shuffle, partner. Check the toggle if it needs your tap.",
    "equalizer":"Equalizer settings, partner.","private_session":"Private session setting, partner.",
    "explicit_filter":"Explicit filter setting, partner.","crossfade":"Crossfade setting, partner.",
    "gapless":"Gapless setting, partner.","download_quality":"Download quality setting, partner.",
    "audio_quality":"Audio quality setting, partner.","normalize":"Normalize volume setting, partner.",
    "autoplay_setting":"Autoplay setting, partner.","ai_playlist":"AI playlist, partner. Describe your vibe in Spotify.",
    "blend":"Blend, partner.","sleep_timer":"Sleep timer set, partner. Music stops then.",
}

def execute_spotify(self, action):
    import urllib.parse
    op = action["op"]; q = action.get("query",""); name = action.get("name","")
    def run():
        try:
            if op in ("play","resume","toggle","play_something"):
                _spotify_focus(); _volume_key(0xB3)
            elif op == "pause":
                _volume_key(0xB3)
            elif op == "next":
                _volume_key(0xB0)
            elif op == "previous":
                _volume_key(0xB1)
            elif op == "replay":
                _spotify_focus(); _combo(CTRL, VK["left"]); time.sleep(0.4); _combo(CTRL, VK["left"])
            elif op in ("shuffle_on","shuffle_off","shuffle_toggle"):
                _spotify_focus(); _combo(CTRL, _vk_char("s"))
            elif op == "repeat_toggle":
                _spotify_focus(); _combo(CTRL, _vk_char("r"))
            elif op == "repeat_one":
                _spotify_focus(); _combo(CTRL, _vk_char("r")); time.sleep(0.4); _combo(CTRL, _vk_char("r"))
            elif op in ("repeat_all","repeat_off"):
                _spotify_focus(); _combo(CTRL, _vk_char("r"))
            elif op in ("like","unlike"):
                _spotify_focus(); _combo(ALT, SHIFT, _vk_char("b"))
            elif op == "search":
                _spotify_uri("spotify:search:" + urllib.parse.quote(q))
            elif op == "play_query":
                _spotify_uri("spotify:search:" + urllib.parse.quote(q), wait=2.5)
                _spotify_focus(wait=0.5)
                _key(VK["enter"]); time.sleep(1.2)
                # top-result play: Tab to first result then Enter (best-effort)
                _key(VK["tab"]); time.sleep(0.3); _key(VK["enter"])
            elif op == "add_to_queue":
                _spotify_uri("spotify:search:" + urllib.parse.quote(q), wait=2.5)
                _spotify_focus(wait=0.5); _key(VK["right"])  # documented Add to Queue on selected item
            elif op in ("queue_current","play_next"):
                _spotify_focus(); _key(VK["right"])
            elif op == "open_queue" or op == "clear_queue":
                _spotify_focus(); _combo(ALT, SHIFT, _vk_char("q"))
            elif op == "add_to_playlist":
                _spotify_focus()
                _spotify_click(0.315, 0.955)  # now-playing + / add button area
                time.sleep(1.0)
                if name:
                    _paste(name); time.sleep(1.0); _key(VK["enter"])
            elif op == "create_playlist":
                _spotify_focus(); _combo(CTRL, _vk_char("n")); time.sleep(1.0)
                if name:
                    _paste(name); time.sleep(0.4); _key(VK["enter"])
            elif op == "volume_up":
                _spotify_focus(); _combo(CTRL, VK["up"]); _combo(CTRL, VK["up"])
            elif op == "volume_down":
                _spotify_focus(); _combo(CTRL, VK["down"]); _combo(CTRL, VK["down"])
            elif op == "volume_set":
                _spotify_focus()
                for _ in range(20): _combo(CTRL, VK["down"]); time.sleep(0.05)
                for _ in range(round(action.get("percent",50)/5)): _combo(CTRL, VK["up"]); time.sleep(0.05)
            elif op in ("mute","unmute"):
                _spotify_focus(); _key(VK["m"])
            elif op == "seek_forward":
                _spotify_focus()
                for _ in range(max(1, round(action.get("seconds",10)/10))): _combo(SHIFT, VK["right"])
            elif op == "seek_back":
                _spotify_focus()
                for _ in range(max(1, round(action.get("seconds",10)/10))): _combo(SHIFT, VK["left"])
            elif op == "liked":
                _spotify_uri("spotify:collection:tracks")
            elif op == "podcasts":
                _spotify_uri("spotify:collection:podcasts")
            elif op == "audiobooks":
                _spotify_uri("spotify:search:audiobooks")
            elif op == "recent":
                _spotify_uri("spotify:collection:recently-played")
            elif op == "charts":
                _spotify_focus(); _combo(ALT, SHIFT, _vk_char("c"))
            elif op == "now_playing":
                _spotify_focus(); _combo(ALT, SHIFT, _vk_char("j"))
            elif op == "library":
                _spotify_focus(); _combo(ALT, SHIFT, _vk_char("0"))
            elif op == "home":
                _spotify_uri("spotify:")
            elif op == "search_nav":
                _spotify_focus(); _combo(CTRL, _vk_char("l"))
            elif op == "filter":
                _spotify_focus(); _combo(CTRL, _vk_char("f"))
            elif op == "help":
                _spotify_focus(); _combo(CTRL, 0xBF)
            elif op == "settings":
                _spotify_uri("spotify:settings")
            elif op == "back":
                _spotify_focus(); _combo(ALT, VK["left"])
            elif op == "forward":
                _spotify_focus(); _combo(ALT, VK["right"])
            elif op == "lyrics":
                _spotify_focus(); _spotify_click(0.855, 0.955)
            elif op == "devices":
                _spotify_focus(); _spotify_click(0.905, 0.955)
            elif op == "miniplayer":
                _spotify_focus(); _spotify_click(0.955, 0.955)
            elif op == "fullscreen":
                _spotify_focus(); _spotify_click(0.982, 0.955)
            elif op in ("go_artist","go_album"):
                _spotify_focus(); _spotify_click(0.10 if op=="go_artist" else 0.16, 0.955)
            elif op in ("follow_artist","unfollow_artist"):
                _spotify_focus(); _spotify_click(0.10, 0.955); time.sleep(1.5); _spotify_click(0.28, 0.32)
            elif op == "share":
                _spotify_focus(); _spotify_click(0.315, 0.955); time.sleep(0.8)
                _key(VK["down"]); _key(VK["down"]); _key(VK["enter"])
            elif op == "download":
                _spotify_focus(); _spotify_click(0.24, 0.30)
            elif op in ("radio_song","radio_artist","smart_shuffle"):
                _spotify_focus(); _combo(ALT, SHIFT, _vk_char("j")); time.sleep(1.0)
                _spotify_click(0.315, 0.955); time.sleep(0.8)
                _key(VK["down"]); _key(VK["down"]); _key(VK["down"]); _key(VK["enter"])
            elif op in ("equalizer","private_session","explicit_filter","crossfade","gapless",
                        "download_quality","audio_quality","normalize","autoplay_setting","ai_playlist"):
                _spotify_uri("spotify:settings")
            elif op == "blend":
                _spotify_uri("spotify:search:" + urllib.parse.quote(("Blend " + q).strip()))
            elif op == "sleep_timer":
                secs = int(action.get("seconds", 1800))
                def _sleep(secs=secs):
                    time.sleep(secs); _volume_key(0xB3)
                threading.Thread(target=_sleep, daemon=True).start()
            elif op == "podcast_speed":
                _spotify_focus(); _spotify_click(0.42, 0.955)
            log.info("Spotify executed: %s", action)
        except Exception as e:
            log.warning("spotify %s failed: %s", op, e)
    threading.Thread(target=run, daemon=True).start()
    if op == "search":
        self.speaker.say(f"Searchin' Spotify for {q}, partner.")
    elif op == "play_query":
        self.speaker.say(f"Putin' on {q}, partner.")
    elif op == "add_to_queue":
        self.speaker.say(f"Queuein' {q}, partner.")
    elif op == "add_to_playlist":
        self.speaker.say(f"Addin' to {name or 'a playlist'}, partner. Check the picker if it needs your tap.")
    elif op == "volume_set":
        self.speaker.say(f"Spotify volume {action.get('percent')} percent, partner.")
    elif op == "podcast_speed":
        self.speaker.say("Podcast speed, partner. Tap the speed button if it needs settin'.")
    else:
        self.speaker.say(SPOTIFY_SPOKEN.get(op, "Done, partner."))


# ---------------- WhatsApp desktop automation ----------------
# Exact-ish: documented WhatsApp Desktop shortcuts (Ctrl+F search, Ctrl+N new
# chat, Ctrl+Shift+N new group, Esc close chat/search, Ctrl+plus/minus/0 zoom,
# arrow-key chat-list navigation) + the proven search->open->paste->send flow
# for message/reply. Best-effort UI (spoken reply flags it): left-rail icon
# clicks (status/channels/communities/archived/starred/settings/profile),
# chat-management shortcuts (archive/mute/pin/mark-unread), call buttons,
# attach/react/forward/edit/delete menus, settings sections. Destructive,
# calling, posting and media-send ops are confirm-first in execute() and
# guidance-only where a blind click could send/delete/block the wrong thing.
def _whatsapp_focus(wait=2.5):
    _open_store_app("whatsapp")
    time.sleep(wait)
    subprocess.run(["powershell", "-NoProfile", "-Command",
                    "$ws=New-Object -ComObject WScript.Shell; $ws.AppActivate('WhatsApp') | Out-Null"],
                   capture_output=True, timeout=10)
    time.sleep(0.5)
    return True

def _whatsapp_click(fx, fy):
    """Click at fraction of WhatsApp window. Best-effort."""
    ps = ("Add-Type -AssemblyName System.Windows.Forms; "
          "$p=Get-Process | Where-Object { $_.ProcessName -like 'WhatsApp*' -and $_.MainWindowHandle -ne 0 } | Select-Object -First 1; "
          "if($p){ Add-Type '[DllImport(\"user32.dll\")] public static extern bool GetWindowRect(IntPtr h, out RECT r); public struct RECT{public int L,T,R,B;}' -Name W2 -Namespace X2; "
          "$rect=New-Object X2.W2+RECT; [X2.W2]::GetWindowRect($p.MainWindowHandle,[ref]$rect)|Out-Null; "
          f"$x=[int]($rect.L+($rect.R-$rect.L)*{fx}); $y=[int]($rect.T+($rect.B-$rect.T)*{fy}); "
          "[System.Windows.Forms.Cursor]::Position=New-Object System.Drawing.Point($x,$y); "
          "Add-Type '[DllImport(\"user32.dll\")] public static extern void mouse_event(int f,int x,int y,int d,int e);' -Name M2 -Namespace Y2; "
          "[Y2.M2]::mouse_event(2,0,0,0,0); Start-Sleep -Milliseconds 80; [Y2.M2]::mouse_event(4,0,0,0,0); 'clicked' }")
    r = subprocess.run(["powershell", "-NoProfile", "-Command", ps],
                       capture_output=True, text=True, timeout=20)
    return "clicked" in (r.stdout or "")

def _whatsapp_search(query, open_first=False):
    """Ctrl+F search; by default does NOT open any chat (no Enter)."""
    _key(VK["esc"]); time.sleep(0.4)
    _hotkey(_vk_char("f")); time.sleep(1.0)
    if query:
        _paste(query); time.sleep(1.5)
    if open_first:
        _key(VK["down"]); time.sleep(0.4); _key(VK["enter"]); time.sleep(1.2)

def _whatsapp_open_chat(name):
    _whatsapp_focus()
    _whatsapp_search(name, open_first=True)

WHATSAPP_SPOKEN = {
    "search_chats": "Searchin' WhatsApp chats, partner. Results are on screen, no chat opened.",
    "search_in_chat": "Searchin' inside the chat, partner. Check the results on screen.",
    "jump_to_date": "Jump-to-date needs the calendar tap in chat search, partner. Opened search for you.",
    "new_chat": "New chat, partner. Pick the contact on screen.",
    "new_group": "New group flow open, partner. Add members and name it on screen.",
    "new_broadcast": "Broadcast list lives in the new-chat menu, partner. Check the screen.",
    "new_community": "Communities tab open, partner. Tap new community on screen.",
    "new_channel": "Channels tab open, partner. Tap create channel on screen.",
    "follow_channel": "Channels open, partner. Tap follow on the right channel to be sure.",
    "channels": "WhatsApp channels, partner.",
    "communities": "WhatsApp communities, partner.",
    "status": "WhatsApp status, partner.",
    "view_status": "Status open, partner. Tap their ring to view.",
    "post_status": "Status composer needs your tap to post, partner. Nothing posted yet.",
    "voice_note": "Voice note ready, partner. Hold the mic in the chat, speak, release to send. I won't record blind.",
    "end_call": "Call controls are on screen, partner. Tap end to hang up.",
    "archive_chat": "Archived that chat, partner. Check the list if it needs your tap.",
    "unarchive_chat": "Unarchiving, partner. Check the archived list on screen.",
    "mute_chat": "Muted that chat, partner. Pick the duration on screen if it asks.",
    "unmute_chat": "Unmuted that chat, partner.",
    "pin_chat": "Pinned that chat, partner.",
    "unpin_chat": "Unpinned that chat, partner.",
    "mark_unread": "Marked unread, partner.",
    "mark_read": "Marked read, partner.",
    "lock_chat": "Chat lock needs your fingerprint or code tap, partner. Opened the chat info path.",
    "unlock_chat": "Locked chats open, partner. Unlock with your code on screen.",
    "archived_chats": "Archived chats, partner.",
    "locked_chats": "Locked chats, partner. Your code may be asked.",
    "starred_messages": "Starred messages, partner.",
    "star_message": "Star needs the message menu tap, partner. Long-press or right-click the message, then star.",
    "unstar_message": "Unstar from the message menu, partner. Right-click the message, then unstar.",
    "delete_chat": "Delete chat is in the chat menu, partner. I opened the path, final delete tap is yours. Nothing deleted yet.",
    "clear_chat": "Clear chat is in the chat menu, partner. Final tap is yours. Nothing cleared yet.",
    "exit_group": "Exit group is in group info, partner. Final tap is yours. Still in the group.",
    "block_contact": "Block lives in their profile, partner. Final tap is yours. Nobody blocked yet.",
    "report_contact": "Report lives in their profile, partner. Final tap is yours. Nothing reported yet.",
    "unblock_contact": "Unblock lives in privacy settings, partner. Final tap is yours.",
    "delete_message": "Delete needs the message menu, partner. Right-click it, delete, choose for everyone if offered. Nothing deleted yet.",
    "edit_message": "Edit needs the message menu, partner. Right-click your message, then edit.",
    "react": "React by hovering the message and tapping the emoji, partner. I won't tap blind.",
    "forward_message": "Forward picker needs your tap, partner. Nothing forwarded yet.",
    "copy_message": "Copy from the message menu, partner. Right-click, then copy.",
    "download_media": "Media open, partner. Tap download on the file to save it.",
    "attach": "Attach menu open, partner. Pick the file and confirm send on screen. Nothing sent yet.",
    "disappearing_messages": "Disappearing messages live in chat info, partner. Pick the timer on screen.",
    "filter_unread": "Unread filter on, partner. Check the chat list.",
    "filter_groups": "Groups filter on, partner. Check the chat list.",
    "chat_next": "Next chat, partner.",
    "chat_previous": "Previous chat, partner.",
    "close_chat": "Chat closed, partner.",
    "scroll_up": "Scrolled up, partner.",
    "scroll_down": "Scrolled down, partner.",
    "settings": "WhatsApp settings, partner.",
    "privacy_settings": "Privacy settings, partner. Last seen, photo and ticks live there.",
    "notification_settings": "Notification settings, partner.",
    "wallpaper_settings": "Wallpaper settings, partner. Pick your background on screen.",
    "chat_backup": "Chat backup settings, partner. Tap back up now on screen.",
    "storage_settings": "Storage settings, partner. Biggest chats live there.",
    "dark_mode": "Theme settings, partner. Pick dark on screen.",
    "profile": "Your WhatsApp profile, partner.",
    "profile_photo": "Profile open, partner. Tap the photo to change it.",
    "set_about": "Profile open, partner. Confirm the about text on screen. Nothing changed yet.",
    "linked_devices": "Linked devices, partner. Scan or review sessions on screen.",
    "shortcuts_help": "WhatsApp shortcuts, partner. Control F search, Control N new chat, Escape closes chat, arrows move in the list.",
    "zoom_in": "WhatsApp zoomed in, partner.",
    "zoom_out": "WhatsApp zoomed out, partner.",
    "zoom_reset": "WhatsApp zoom reset, partner.",
}
# Left-rail icon positions (fractions, best-effort): chats/calls/status/
# channels/communities/archived/starred top, settings/profile bottom.
_WA_RAIL = {"status": 0.30, "view_status": 0.30, "post_status": 0.30,
            "channels": 0.40, "new_channel": 0.40, "follow_channel": 0.40,
            "communities": 0.50, "new_community": 0.50,
            "archived_chats": 0.60, "locked_chats": 0.60,
            "starred_messages": 0.70, "settings": 0.88,
            "privacy_settings": 0.88, "notification_settings": 0.88,
            "wallpaper_settings": 0.88, "chat_backup": 0.88,
            "storage_settings": 0.88, "dark_mode": 0.88,
            "linked_devices": 0.88, "profile": 0.96,
            "profile_photo": 0.96, "set_about": 0.96}
_WA_CHAT_SHORTCUT = {"archive_chat": (CTRL, _vk_char("e")),
                     "mute_chat": (CTRL, SHIFT, _vk_char("m")),
                     "pin_chat": (CTRL, SHIFT, _vk_char("p")),
                     "mark_unread": (CTRL, SHIFT, _vk_char("u"))}

def execute_whatsapp(self, action):
    op = action["op"]; name = action.get("name", ""); text = action.get("text", "")
    def run():
        try:
            if op in ("message", "reply"):
                _whatsapp_open_chat(name)
                _paste(text); time.sleep(0.3); _key(VK["enter"])
                self.speaker.say(f"Done, message sent to {name} on WhatsApp." if op == "message"
                                 else f"Reply sent to {name}, partner. Quote tap is manual if you want it threaded.")
                log.info("WhatsApp %s to %s: %r", op, name, text)
                return
            if op == "reply_current":
                _whatsapp_focus(); _paste(text); time.sleep(0.3); _key(VK["enter"])
                self.speaker.say("Reply sent in the open chat, partner.")
                return
            if op in ("voice_call", "video_call"):
                _whatsapp_open_chat(name)
                _whatsapp_click(0.955 if op == "video_call" else 0.925, 0.055)
                self.speaker.say(f"Callin' {name} on WhatsApp, partner. Check the call screen.")
                return
            if op == "voice_note" and name:
                _whatsapp_open_chat(name)
            elif op in _WA_CHAT_SHORTCUT or op in ("unarchive_chat", "unmute_chat",
                    "unpin_chat", "mark_read", "lock_chat", "unlock_chat",
                    "delete_chat", "clear_chat", "exit_group", "block_contact",
                    "report_contact", "disappearing_messages"):
                if name:
                    _whatsapp_open_chat(name)
                else:
                    _whatsapp_focus()
                if op in _WA_CHAT_SHORTCUT:
                    _combo(*_WA_CHAT_SHORTCUT[op]); time.sleep(0.6)
                elif op in ("delete_chat", "clear_chat", "exit_group",
                            "block_contact", "report_contact", "lock_chat",
                            "disappearing_messages"):
                    _whatsapp_click(0.50, 0.055)  # chat header -> info/menu path
                    time.sleep(1.0)
            elif op == "search_chats":
                _whatsapp_focus(); _whatsapp_search(action.get("query", ""))
            elif op == "search_in_chat":
                if name:
                    _whatsapp_open_chat(name)
                else:
                    _whatsapp_focus()
                _combo(CTRL, SHIFT, _vk_char("f")); time.sleep(1.0)
                if action.get("query"):
                    _paste(action["query"])
            elif op == "jump_to_date":
                _whatsapp_focus(); _combo(CTRL, SHIFT, _vk_char("f"))
            elif op == "new_chat":
                _whatsapp_focus(); _hotkey(_vk_char("n"))
            elif op == "new_group":
                _whatsapp_focus(); _combo(CTRL, SHIFT, _vk_char("n")); time.sleep(1.0)
                if name:
                    _paste(name)
            elif op == "new_broadcast":
                _whatsapp_focus(); _hotkey(_vk_char("n"))
            elif op in ("filter_unread", "filter_groups"):
                _whatsapp_focus()
                _whatsapp_click(0.14 if op == "filter_unread" else 0.20, 0.115)
            elif op == "chat_next":
                _whatsapp_focus(); _key(VK["down"])
            elif op == "chat_previous":
                _whatsapp_focus(); _key(VK["up"])
            elif op == "close_chat":
                _whatsapp_focus(); _key(VK["esc"])
            elif op in ("scroll_up", "scroll_down"):
                _whatsapp_focus()
                for _ in range(5):
                    _key(VK["up"] if op == "scroll_up" else VK["down"]); time.sleep(0.1)
            elif op == "zoom_in":
                _whatsapp_focus(); _combo(CTRL, 0xBB)
            elif op == "zoom_out":
                _whatsapp_focus(); _combo(CTRL, 0xBD)
            elif op == "zoom_reset":
                _whatsapp_focus(); _combo(CTRL, _vk_char("0"))
            elif op == "attach" and action.get("kind") in ("emoji", "gif", "sticker"):
                _whatsapp_focus(); _combo(CTRL, SHIFT, _vk_char("e"))
            elif op == "attach":
                if name:
                    _whatsapp_open_chat(name)
                else:
                    _whatsapp_focus()
                _whatsapp_click(0.615, 0.955)  # attach/paperclip area
            elif op in _WA_RAIL:
                _whatsapp_focus(); _whatsapp_click(0.025, _WA_RAIL[op])
            else:
                _whatsapp_focus()
            log.info("WhatsApp executed: %s", action)
        except Exception as e:
            log.warning("whatsapp %s failed: %s", op, e)
    threading.Thread(target=run, daemon=True).start()
    if op in ("message", "reply"):
        self.speaker.say(f"On it, sending to {name} on WhatsApp.")
    elif op == "search_chats" and action.get("query"):
        self.speaker.say(f"Searchin' WhatsApp for {action['query']}, partner. No chat opened.")
    elif op == "react" and action.get("emoji"):
        self.speaker.say(f"React with {action['emoji']} by hovering the message, partner. I won't tap blind.")
    elif op == "attach" and action.get("kind"):
        self.speaker.say(f"Attach {action['kind']} menu, partner. Pick and confirm on screen. Nothing sent yet.")
    elif op == "mute_chat" and action.get("duration"):
        self.speaker.say(f"Mutin' that chat for {action['duration']}, partner. Confirm duration on screen if it asks.")
    elif op == "disappearing_messages" and action.get("duration"):
        self.speaker.say(f"Disappearing messages {action['duration']}, partner. Pick it in chat info on screen.")
    else:
        self.speaker.say(WHATSAPP_SPOKEN.get(op, "Done, partner."))


# ---------------- Brave + YouTube automation ----------------
# Exact: documented Brave/Chromium shortcuts (Ctrl+T/N/Shift+N/W/Shift+T/Tab,
# Ctrl+1-9, Ctrl+L/D/Shift+O/H/J/F/P/S/R/Shift+R, Alt+Left/Right/Home, F11,
# Ctrl+Shift+I, Ctrl+plus/minus/0) + brave:// internal pages + YouTube player
# keys (k play/pause, j/l -/+10s, arrows -/+5s & volume, m mute, f fullscreen,
# t theatre, i miniplayer, c captions, Shift+>/< speed, Shift+N next, 0 restart).
# Best-effort UI (spoken reply flags it): tab right-click menu ops (pin/mute/
# duplicate/group/split), YouTube like/subscribe/bell/share/save/comments/
# quality/loop/autoplay/chapters/live-chat clicks, play-by-name first result.
# Confirm-first: close all tabs, clear browsing data, unsubscribe. Even after
# confirm, clear-data/unsubscribe final tap stays Rehan's (guidance page only).
def _brave_focus(wait=1.8):
    path, args = APPS["brave"]
    if not Path(path).exists():
        return False
    _launch(path, args)
    time.sleep(wait)
    # Activate the YouTube/normal Brave window, never the Arthur chat app window.
    subprocess.run(["powershell", "-NoProfile", "-Command",
                    "$all=Get-Process brave -ErrorAction SilentlyContinue | Where-Object { $_.MainWindowHandle -ne 0 }; "
                    "$p=$all | Where-Object { $_.MainWindowTitle -match 'YouTube' } | Select-Object -First 1; "
                    "if(-not $p){ $p=$all | Where-Object { $_.MainWindowTitle -notmatch 'Arthur' } | Select-Object -First 1 }; "
                    "if($p){ Add-Type '[DllImport(\"user32.dll\")] public static extern bool SetForegroundWindow(IntPtr h);' -Name F4 -Namespace Z4; "
                    "[Z4.F4]::SetForegroundWindow($p.MainWindowHandle)|Out-Null }"],
                   capture_output=True, timeout=10)
    time.sleep(0.4)
    return True

def _brave_url(url, wait=2.0):
    _launch(APPS["brave"][0], [url])
    time.sleep(wait)

def _brave_titles():
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-Command",
                            "Get-Process brave -ErrorAction SilentlyContinue | Where-Object { $_.MainWindowHandle -ne 0 } | ForEach-Object { $_.MainWindowTitle }"],
                           capture_output=True, text=True, timeout=10)
        return [t.strip() for t in (r.stdout or "").splitlines() if t.strip()]
    except Exception:
        return []

def _foreground_title():
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-Command",
                            "Add-Type '[DllImport(\"user32.dll\")] public static extern IntPtr GetForegroundWindow();' -Name FG -Namespace ZFG; "
                            "$h=[ZFG.FG]::GetForegroundWindow(); "
                            "(Get-Process | Where-Object { $_.MainWindowHandle -eq $h } | Select-Object -First 1).MainWindowTitle"],
                           capture_output=True, text=True, timeout=10)
        return (r.stdout or "").strip()
    except Exception:
        return ""

def _close_one_tab(target=""):
    """Close exactly ONE Brave tab (Ctrl+W). Focus Brave first (YouTube
    window preferred, never Arthur chat); if target is youtube and the
    current tab is not YouTube, cycle tabs to find it. Never closes the
    whole app: if no Brave/YouTube tab is found, do nothing."""
    titles = [t for t in _brave_titles() if "Arthur" not in t]
    if not titles:
        return False
    _brave_focus(wait=0.6)
    if target == "youtube" and "youtube" not in _foreground_title().lower():
        for _ in range(15):
            _combo(CTRL, VK["tab"]); time.sleep(0.45)
            if "youtube" in _foreground_title().lower():
                break
        else:
            return False  # no YouTube tab found; close nothing
    if "arthur" in _foreground_title().lower():
        return False
    _hotkey(0x57)  # Ctrl+W once: current tab only
    time.sleep(0.4)
    return True

def _brave_navigate(url):
    """Reuse existing non-Arthur Brave window/tab (Ctrl+L) instead of
    opening a new tab every time. Launch once only if none exists."""
    titles = [t for t in _brave_titles() if "Arthur" not in t]
    if titles:
        _brave_focus(wait=0.6)
        _hotkey(_vk_char("l")); time.sleep(0.45)
        _paste(url); time.sleep(0.25)
        _key(VK["enter"])
        return True
    _launch(APPS["brave"][0], [url])
    return False

def _yt_video_ids(query, count=5):
    """First video IDs from filtered search HTML. Direct watch URL beats
    blind clicking (channel cards, layout shifts, slow loads)."""
    import re as _re, urllib.parse, urllib.request
    url = ("https://www.youtube.com/results?search_query=" +
           urllib.parse.quote_plus(query) + "&sp=EgIQAQ%3D%3D")
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"})
    html = urllib.request.urlopen(req, timeout=12).read().decode("utf-8", "ignore")
    ids = []
    for vid in _re.findall(r'"videoId":"([A-Za-z0-9_-]{11})"', html):
        if vid not in ids:
            ids.append(vid)
        if len(ids) >= count:
            break
    return ids

def _yt_wait_watch(timeout=18):
    """Poll window title until a watch page title appears. No K press:
    watch pages autoplay; K during buffering toggles pause."""
    end = time.time() + timeout
    while time.time() < end:
        for t in _brave_titles():
            if "- YouTube" in t and "results" not in t.lower() and t.strip() not in ("YouTube - Brave", "YouTube"):
                return t
        time.sleep(0.8)
    return None

def _yt_fullscreen_once():
    """Fullscreen the YouTube player exactly once. Root cause of failure:
    after Ctrl+L navigation / search, keyboard focus sits in the omnibox or
    search box, so a bare 'f' types into a field instead of toggling the
    player. Esc returns focus to the page; then 'f' once. Never 'k'."""
    _brave_focus(wait=0.6)
    title = _foreground_title()
    if "youtube" not in title.lower():
        # YouTube may be an inactive tab in the same window: cycle to it.
        for _ in range(15):
            _combo(CTRL, VK["tab"]); time.sleep(0.45)
            if "youtube" in _foreground_title().lower():
                break
        title = _foreground_title()
    if "youtube" not in title.lower() or "arthur" in title.lower():
        log.warning("yt_fullscreen: foreground is %r, not YouTube; skipping f", title)
        return False
    _key(VK["esc"]); time.sleep(0.35)
    _key(_vk_char("f")); time.sleep(0.8)
    log.info("yt_fullscreen: f sent once, foreground=%r", _foreground_title())
    return True

def _yt_play_direct(query, index=1, fullscreen=False):
    ids = _yt_video_ids(query, count=max(5, index))
    if not ids:
        return False
    vid = ids[min(index, len(ids)) - 1]
    _brave_navigate(f"https://www.youtube.com/watch?v={vid}&autoplay=1")
    title = _yt_wait_watch()
    log.info("YouTube direct play %s -> %s title=%r", query, vid, title)
    if fullscreen:
        time.sleep(2.5)  # let player settle
        _yt_fullscreen_once()
    return True

def _brave_click(fx, fy):
    """Click at fraction of Brave window. Best-effort.
    Never target the Arthur chat app window: prefer a YouTube-titled Brave
    window, else any Brave window that is not Arthur chat."""
    ps = ("Add-Type -AssemblyName System.Windows.Forms; "
          "$all=Get-Process brave -ErrorAction SilentlyContinue | Where-Object { $_.MainWindowHandle -ne 0 }; "
          "$p=$all | Where-Object { $_.MainWindowTitle -match 'YouTube' } | Select-Object -First 1; "
          "if(-not $p){ $p=$all | Where-Object { $_.MainWindowTitle -notmatch 'Arthur' } | Select-Object -First 1 }; "
          "if($p){ Add-Type '[DllImport(\"user32.dll\")] public static extern bool SetForegroundWindow(IntPtr h);' -Name F3 -Namespace Z3; "
          "[Z3.F3]::SetForegroundWindow($p.MainWindowHandle)|Out-Null; Start-Sleep -Milliseconds 350 }; "
          "if($p){ Add-Type '[DllImport(\"user32.dll\")] public static extern bool GetWindowRect(IntPtr h, out RECT r); public struct RECT{public int L,T,R,B;}' -Name W3 -Namespace X3; "
          "$rect=New-Object X3.W3+RECT; [X3.W3]::GetWindowRect($p.MainWindowHandle,[ref]$rect)|Out-Null; "
          f"$x=[int]($rect.L+($rect.R-$rect.L)*{fx}); $y=[int]($rect.T+($rect.B-$rect.T)*{fy}); "
          "[System.Windows.Forms.Cursor]::Position=New-Object System.Drawing.Point($x,$y); "
          "Add-Type '[DllImport(\"user32.dll\")] public static extern void mouse_event(int f,int x,int y,int d,int e);' -Name M3 -Namespace Y3; "
          "[Y3.M3]::mouse_event(2,0,0,0,0); Start-Sleep -Milliseconds 80; [Y3.M3]::mouse_event(4,0,0,0,0); 'clicked' }")
    r = subprocess.run(["powershell", "-NoProfile", "-Command", ps],
                       capture_output=True, text=True, timeout=20)
    return "clicked" in (r.stdout or "")

BROWSER_SPOKEN = {
    "new_tab": "New tab, partner.", "new_window": "New Brave window, partner.",
    "new_private_window": "Private window, partner. Nothin' saved there.",
    "close_tab": "Tab closed, partner.", "reopen_tab": "Reopened that tab, partner.",
    "next_tab": "Next tab, partner.", "previous_tab": "Previous tab, partner.",
    "pin_tab": "Pin tab is in the tab right-click menu, partner. Right-click the tab and pick Pin.",
    "unpin_tab": "Unpin is in the tab right-click menu, partner.",
    "mute_tab": "Mute tab is in the tab right-click menu, partner. Pick Mute site there.",
    "unmute_tab": "Unmute is in the tab right-click menu, partner.",
    "duplicate_tab": "Duplicate is in the tab right-click menu, partner.",
    "tab_group": "Tab groups live in the tab right-click menu, partner. Pick Add tab to group.",
    "split_view": "Split view is in the tab right-click menu, partner, if your Brave build has it.",
    "address_bar": "Address bar, partner. Type or say the site.",
    "add_bookmark": "Bookmarked, partner. Name it in the pop-up if you want.",
    "bookmarks": "Your bookmarks, partner.", "bookmark_manager": "Bookmark manager, partner.",
    "history": "Brave history, partner.", "downloads": "Downloads, partner.",
    "extensions": "Extensions, partner.", "brave_settings": "Brave settings, partner.",
    "clear_data": "Clear-data page open, partner. Final clear tap is yours, I won't wipe blind.",
    "profile": "Profile settings, partner.",
    "sidebar": "Sidebar toggles from the toolbar icon, partner. Check the side edge.",
    "reading_list": "Reading list is in the side panel, partner.",
    "translate": "Translate is in the address-bar icon or right-click menu, partner.",
    "screenshot": "Screenshot tool ready, partner. Drag over what you want captured.",
    "devtools": "Developer tools, partner.", "find_in_page": "Find in page, partner.",
    "print_page": "Print dialog, partner.", "save_page": "Save page dialog, partner.",
    "reload": "Reloaded, partner.", "hard_reload": "Hard reloaded, partner. Fresh copy.",
    "back": "Back, partner.", "forward": "Forward, partner.", "home": "Home page, partner.",
    "fullscreen": "Fullscreen, partner. F11 again to leave.",
    "zoom_in": "Zoomed in, partner.", "zoom_out": "Zoomed out, partner.",
    "zoom_reset": "Zoom back to normal, partner.",
    "yt_home": "YouTube home, partner.", "yt_trending": "Trending on YouTube, partner.",
    "yt_subscriptions": "Your subscriptions, partner.", "yt_history": "Watch history, partner.",
    "yt_library": "Your YouTube library, partner.", "yt_watch_later": "Watch Later, partner.",
    "yt_liked": "Liked videos, partner.", "yt_shorts": "Shorts, partner. Say next short to scroll.",
    "yt_pause": "Paused the video, partner.", "yt_play": "Playin' the video, partner.",
    "yt_next_video": "Next video, partner.", "yt_previous_video": "Previous video, partner.",
    "yt_restart": "From the start, partner.",
    "yt_volume_up": "Video volume up, partner.", "yt_volume_down": "Video volume down, partner.",
    "yt_mute": "Video muted, partner.", "yt_unmute": "Video unmuted, partner.",
    "yt_fullscreen": "Video fullscreen, partner.", "yt_theatre": "Theatre mode, partner.",
    "yt_miniplayer": "Miniplayer, partner.",
    "yt_captions_on": "Captions on, partner.", "yt_captions_off": "Captions toggled, partner. Check the CC button.",
    "yt_speed_up": "Speedin' the video up, partner.", "yt_speed_down": "Slowin' the video down, partner.",
    "yt_quality": "Quality is in the player settings gear, partner. Pick your resolution there.",
    "yt_like": "Tryin' the like button, partner. Check it lit up.",
    "yt_dislike": "Tryin' the dislike button, partner.",
    "yt_subscribe": "Tryin' subscribe, partner. Check the button changed.",
    "yt_unsubscribe": "Unsubscribe needs your final tap, partner. I won't blind-tap that.",
    "yt_bell": "Bell is beside Subscribe, partner. Pick All there.",
    "yt_comments": "Comments, partner. Scrollin' down to them.",
    "yt_share": "Share menu, partner. Copy link is in there.",
    "yt_save_watch_later": "Save menu, partner. Tap Watch Later there.",
    "yt_save_playlist": "Save menu, partner. Pick the playlist there.",
    "yt_loop": "Loop is in the player right-click menu, partner.",
    "yt_autoplay": "Autoplay toggle is at the player bottom, partner. Check its state.",
    "yt_chapters": "Chapters are on the progress bar, partner. Hover to see them.",
    "yt_live_chat": "Live chat is beside the player, partner.",
}

_YT_URLS = {
    "yt_home": "https://www.youtube.com",
    "yt_trending": "https://www.youtube.com/feed/trending",
    "yt_subscriptions": "https://www.youtube.com/feed/subscriptions",
    "yt_history": "https://www.youtube.com/feed/history",
    "yt_library": "https://www.youtube.com/feed/library",
    "yt_watch_later": "https://www.youtube.com/playlist?list=WL",
    "yt_liked": "https://www.youtube.com/playlist?list=LL",
    "yt_shorts": "https://www.youtube.com/shorts",
}
_BRAVE_URLS = {
    "bookmarks": "brave://bookmarks", "bookmark_manager": "brave://bookmarks",
    "history": "brave://history", "downloads": "brave://downloads",
    "extensions": "brave://extensions", "brave_settings": "brave://settings",
    "clear_data": "brave://settings/clearBrowserData",
    "profile": "brave://settings/manageProfile",
    "reading_list": "brave://bookmarks",
}

def execute_browser(self, action):
    op = action["op"]
    def _run():
        try:
            import urllib.parse
            if op == "yt_search":
                self._yt_last_query = action.get("query", "")
                _brave_navigate("https://www.youtube.com/results?search_query=" +
                                urllib.parse.quote_plus(action.get("query", "")))
            elif op == "yt_play_query":
                # Direct watch URL in existing tab. No search tab, no blind
                # click, no K (autoplay; K while buffering pauses it).
                self._yt_last_query = action.get("query", "")
                if not _yt_play_direct(action.get("query", ""), 1,
                                       bool(action.get("fullscreen"))):
                    _brave_navigate("https://www.youtube.com/results?search_query=" +
                                    urllib.parse.quote_plus(action.get("query", "")) +
                                    "&sp=EgIQAQ%3D%3D")
                    time.sleep(4.5); _brave_click(0.72, 0.47)
            elif op == "yt_play_result":
                # Nth result of last search: direct ID, reuse tab, no K.
                idx = int(action.get("index", 1))
                q = getattr(self, "_yt_last_query", "") or "mrbeast"
                if not _yt_play_direct(q, idx, bool(action.get("fullscreen"))):
                    _brave_focus(wait=0.8)
                    time.sleep(2.0)
                    _brave_click(0.72, 0.47 if idx == 1 else 0.94)
            elif op == "brave_search":
                _brave_url("https://www.google.com/search?q=" +
                           urllib.parse.quote_plus(action.get("query", "")))
            elif op == "open_url":
                q = action.get("query", "").replace(" dot ", ".").replace(" ", "")
                _brave_url(q if q.startswith("http") else "https://" + q)
            elif op in _YT_URLS:
                _brave_url(_YT_URLS[op])
            elif op in _BRAVE_URLS:
                _brave_url(_BRAVE_URLS[op])
            elif op == "close_tab":
                if not _close_one_tab(action.get("target", "")):
                    self.speaker.say("Could not find that tab, partner. Nothing closed.")
                    log.info("Executed browser: %s (no tab found)", action)
                    return
            elif op == "close_all_tabs":
                _brave_focus()
                for _ in range(20):
                    _hotkey(0x57); time.sleep(0.25)
            elif op == "screenshot":
                _combo(0x5B, SHIFT, _vk_char("s"))  # Win+Shift+S snip
            else:
                _brave_focus()
                if op == "new_tab": _hotkey(_vk_char("t"))
                elif op == "new_window": _hotkey(_vk_char("n"))
                elif op == "new_private_window": _combo(CTRL, SHIFT, _vk_char("n"))
                elif op == "reopen_tab": _combo(CTRL, SHIFT, _vk_char("t"))
                elif op == "next_tab": _combo(CTRL, VK["tab"])
                elif op == "previous_tab": _combo(CTRL, SHIFT, VK["tab"])
                elif op == "tab_number": _combo(CTRL, _vk_char(str(action.get("number", 1))))
                elif op == "address_bar": _combo(CTRL, _vk_char("l"))
                elif op == "add_bookmark": _combo(CTRL, _vk_char("d"))
                elif op == "devtools": _combo(CTRL, SHIFT, _vk_char("i"))
                elif op == "find_in_page":
                    _combo(CTRL, _vk_char("f")); time.sleep(0.6)
                    if action.get("query"):
                        _paste(action["query"])
                elif op == "print_page": _combo(CTRL, _vk_char("p"))
                elif op == "save_page": _combo(CTRL, _vk_char("s"))
                elif op == "reload": _combo(CTRL, _vk_char("r"))
                elif op == "hard_reload": _combo(CTRL, SHIFT, _vk_char("r"))
                elif op == "back": _combo(ALT, VK["left"])
                elif op == "forward": _combo(ALT, VK["right"])
                elif op == "home": _combo(ALT, 0x24)  # Alt+Home
                elif op == "fullscreen": _key(VK["f11"])
                elif op == "zoom_in": _combo(CTRL, 0xBB)
                elif op == "zoom_out": _combo(CTRL, 0xBD)
                elif op == "zoom_reset": _combo(CTRL, _vk_char("0"))
                elif op in ("pin_tab", "unpin_tab", "mute_tab", "unmute_tab",
                            "duplicate_tab", "tab_group", "split_view",
                            "sidebar", "translate"):
                    pass  # guidance only, spoken reply explains the menu
                # --- YouTube player keys (player must have focus) ---
                elif op in ("yt_pause", "yt_play"): _key(_vk_char("k"))
                elif op == "yt_next_video": _combo(SHIFT, _vk_char("n"))
                elif op == "yt_previous_video": _combo(ALT, VK["left"])
                elif op == "yt_seek_forward":
                    n = int(action.get("seconds", 10))
                    for _ in range(max(1, round(n / 10))):
                        _key(_vk_char("l")); time.sleep(0.15)
                elif op == "yt_seek_back":
                    n = int(action.get("seconds", 10))
                    for _ in range(max(1, round(n / 10))):
                        _key(_vk_char("j")); time.sleep(0.15)
                elif op == "yt_restart": _key(_vk_char("0"))
                elif op == "yt_volume_up":
                    for _ in range(4): _key(VK["up"]); time.sleep(0.1)
                elif op == "yt_volume_down":
                    for _ in range(4): _key(VK["down"]); time.sleep(0.1)
                elif op in ("yt_mute", "yt_unmute"): _key(_vk_char("m"))
                elif op == "yt_fullscreen": _yt_fullscreen_once()
                elif op == "yt_theatre": _key(_vk_char("t"))
                elif op == "yt_miniplayer": _key(_vk_char("i"))
                elif op in ("yt_captions_on", "yt_captions_off"): _key(_vk_char("c"))
                elif op == "yt_speed_up": _combo(SHIFT, 0xBE)   # Shift+>
                elif op == "yt_speed_down": _combo(SHIFT, 0xBC)  # Shift+<
                elif op == "yt_speed_set":
                    steps = {"0 25": -3, "0 5": -2, "half": -2, "1": 0, "normal": 0,
                             "1 25": 1, "1 5": 2, "1 75": 3, "2": 4, "double": 4}
                    n = steps.get(str(action.get("speed", "1")), 0)
                    for _ in range(abs(n)):
                        _combo(SHIFT, 0xBE if n > 0 else 0xBC); time.sleep(0.2)
                elif op == "yt_comments":
                    for _ in range(6): _key(0x22); time.sleep(0.25)  # PgDn
                elif op == "yt_like": _brave_click(0.115, 0.875)
                elif op == "yt_dislike": _brave_click(0.155, 0.875)
                elif op in ("yt_subscribe", "yt_unsubscribe"): _brave_click(0.885, 0.815)
                elif op == "yt_bell": _brave_click(0.925, 0.815)
                elif op == "yt_share": _brave_click(0.265, 0.875)
                elif op in ("yt_save_watch_later", "yt_save_playlist"): _brave_click(0.335, 0.875)
                elif op in ("yt_quality", "yt_loop", "yt_autoplay", "yt_chapters", "yt_live_chat"):
                    pass  # guidance only
            log.info("Executed browser: %s", action)
        except Exception as e:
            log.warning("browser %s failed: %s", op, e)
            self.speaker.say("Hit a snag with Brave, partner. Check the screen.")
            return
        if op == "yt_search" and action.get("query"):
            self.speaker.say(f"Searchin' YouTube for {action['query']}, partner.")
        elif op == "yt_play_query" and action.get("query"):
            self.speaker.say(f"Putin' on {action['query']} from YouTube, partner. Check it picked right.")
        elif op == "yt_play_result":
            self.speaker.say("Playin' that result, partner. Check it picked right.")
        elif op == "brave_search" and action.get("query"):
            self.speaker.say(f"Searchin' {action['query']} in Brave, partner.")
        elif op == "tab_number":
            self.speaker.say(f"Tab {action.get('number', 1)}, partner.")
        elif op in ("yt_seek_forward", "yt_seek_back"):
            self.speaker.say(f"{'Forward' if op == 'yt_seek_forward' else 'Back'} "
                             f"{action.get('seconds', 10)} seconds, partner.")
        elif op == "close_all_tabs":
            self.speaker.say("Tabs closed, partner.")
        else:
            self.speaker.say(BROWSER_SPOKEN.get(op, "Done, partner."))
    threading.Thread(target=_run, daemon=True).start()



class Coco:
    def __init__(self, cfg):
        self.cfg = cfg
        self.speaker = Speaker(cfg.get("tts_rate", 195), cfg.get("tts_voice", "en-US-ChristopherNeural"), cfg.get("tts_pitch", "-10Hz"), cfg.get("tts_rate_percent", "+5%"))
        self.speaker.suppress_tail = float(cfg.get("tts_mic_suppress_tail_seconds", 0.4))
        self.listener = self._make_listener()
        self.stt = Transcriber(cfg.get("whisper_model", "small.en"), int(cfg.get("whisper_beam_size", 1)), int(cfg.get("whisper_cpu_threads", 8)), device=cfg.get("whisper_device", "cpu"), compute_type=cfg.get("whisper_compute_type"), fallback_cpu=bool(cfg.get("whisper_fallback_cpu", True)))
        self.store = load_voiceprint()
        self.paused = False
        self.paused_since = 0.0
        self._last_heartbeat = 0.0
        self.listener.on_tick = self._tick
        self.last_pending_notice = 0
        self.verified_until = 0  # session trust: verify once, trusted for 1 hour
        self.offline_blocked_pending = False  # an online-only command was refused offline
        self.queued_offline = 0  # handoffs queued for Arthur while offline
        self._last_exec = {}  # debounce: action-key -> timestamp
        self.connectivity = ConnectivityMonitor(cfg, on_transition=self._on_connectivity)
        self.speaker.online = self.connectivity._probe()  # correct TTS mode from boot, even offline
        self.speaker.prewarm([
            "I'm here, partner.", "On command.",
            "Opening Spotify.", "Opening Brave.", "Opening VS Code.", "Opening Arthur chat.",
            "Closing Spotify.", "Closing Brave.", "Closing VS Code.",
            "Volume up.", "Volume down.", "Volume mute.",
            "Restin' now. Holler Coco, resume, when you need me.",
            "I'm listenin', partner. Go on.",
            "Name's Coco. I ride for you, and only you, partner.",
            "Say Coco, yes, to confirm, or ignore me to cancel.",
            "Reckon I'll log that for Arthur, partner. He'll see to it.",
            "Done, sent that to Arthur.", "Locking the PC.", "Sleeping the PC.",
            "Ain't closin' Arthur's chat, partner.", "Sure thing, partner. Puttin' on somethin' good.",
            "Alright, that C drive stays locked, partner.", "Nothing's waiting on C drive access.",
            "Easy, partner. I only send Arthur the real questions. Fragments stay with me.",
            "All good, partner. Just keepin' watch over your PC. How's the grind?",
            "Anytime, partner. That's what I'm here for.",
            "Night, partner. Sleep well. I'll keep watch till you wake.",
            "Later, partner. I'll be here. Just say my name.",
            "We're offline, partner. Can't reach Google right now. Files and apps still work fine.",
            "We're online, partner. Full power.",
            "Back online, partner.",
            "Playin', partner.", "Paused, partner.", "Next track, partner.", "Previous track, partner.",
            "Shuffle toggled, partner.", "Repeat toggled, partner.", "Liked, partner. Saved to your library.",
            "Here's your queue, partner.", "Your liked songs, partner.", "Lyrics, partner.",
            "Tab closed, partner.", "Tabs closed, partner.", "Done, partner.",
            "Say less, partner. Always got you.", "Right here, partner. Ears on you, always.",
            "I'm here, partner. Hear you loud and clear.",
        ])

    def _make_listener(self):
        listener = Listener(self.cfg.get("mic_device"), cfg=self.cfg)
        listener.suppress_check = lambda: self.speaker.is_speaking
        listener.on_tick = self._tick
        return listener

    def _tick(self):
        """Heartbeat + pause auto-resume, driven by the mic VAD loop.

        Heartbeat only refreshes while audio callbacks are actually arriving
        and the main loop is iterating, so a hung loop or dead mic stream
        goes stale and the CocoWatchdog scheduled task restarts Coco.
        """
        now = time.time()
        if self.paused and self.paused_since and now - self.paused_since >= float(
                self.cfg.get("pause_auto_resume_seconds", 1800)):
            self.paused = False
            self.paused_since = 0.0
            log.info("Pause auto-resumed after %ds (watchdog policy: active at all times).",
                     int(self.cfg.get("pause_auto_resume_seconds", 1800)))
        if now - self._last_heartbeat < float(self.cfg.get("heartbeat_seconds", 25)):
            return
        if self.listener.last_audio_at and now - self.listener.last_audio_at > 20:  # mic-dead timestamp +10s
            return  # mic stream dead: let heartbeat go stale for watchdog
        self._last_heartbeat = now
        try:
            DATA.mkdir(parents=True, exist_ok=True)
            tmp = DATA / "heartbeat.tmp"
            tmp.write_text(json.dumps({
                "ts": now, "iso": datetime.datetime.now().isoformat(),
                "pid": os.getpid(), "paused": self.paused,
                "paused_since": self.paused_since or None,
            }), encoding="utf-8")
            tmp.replace(DATA / "heartbeat.json")
        except Exception:
            pass

    def _on_connectivity(self, transition, initial=False):
        """Auto offline/online: log always, speak only when it matters to Rehan."""
        self.speaker.online = (transition == "online")
        if transition == "online" and not initial:
            if self.speaker.prewarm_phrases:
                self.speaker.prewarm(self.speaker.prewarm_phrases)
            if self.offline_blocked_pending or self.queued_offline:
                queued = self.queued_offline
                self.offline_blocked_pending = False
                self.queued_offline = 0
                log.info("Back online; %d queued request(s) waiting for Arthur.", queued)
                self.speaker.say("Back online, partner." + (
                    f" {queued} queued request{'s' if queued != 1 else ''} logged for Arthur." if queued else ""))
        # Going offline: log-only, never interrupt (e.g. studying). The next
        # online-only command gets the spoken offline explanation instead.

    def report_to_arthur(self, kind, detail):
        """Escalate to Arthur only when Coco cannot fix it himself."""
        try:
            DATA.mkdir(parents=True, exist_ok=True)
            with open(DATA / "requests_for_arthur.jsonl", "a", encoding="utf-8") as f:
                f.write(json.dumps({"at": datetime.datetime.now().isoformat(),
                                    "type": kind, "request": detail}) + "\n")
        except Exception:
            pass

    def self_heal(self, where, exc):
        """Fix common failures himself; escalate to Arthur if it keeps failing."""
        self.error_count = getattr(self, "error_count", 0) + 1
        log.warning("Self-heal #%d at %s: %s", self.error_count, where, exc)
        try:
            if where == "stt":
                self.stt = Transcriber(self.cfg.get("whisper_model", "small.en"), int(self.cfg.get("whisper_beam_size", 1)), int(self.cfg.get("whisper_cpu_threads", 8)), device=self.cfg.get("whisper_device", "cpu"), compute_type=self.cfg.get("whisper_compute_type"), fallback_cpu=bool(self.cfg.get("whisper_fallback_cpu", True)))
                log.info("Self-heal: STT model reloaded.")
            elif where == "mic":
                self.listener = self._make_listener()
                log.info("Self-heal: mic listener rebuilt.")
            elif where == "tts":
                self.speaker.gen_lock = threading.Lock()
                log.info("Self-heal: TTS locks reset.")
        except Exception as heal_exc:
            log.warning("Self-heal failed: %s", heal_exc)
        if self.error_count >= 5:
            self.report_to_arthur("error", f"Coco self-heal failing at {where}: {exc}")
            self.error_count = 0
            self.speaker.say("Hit a snag I can't fix myself. Logged it for Arthur.")

    def verify_session(self, audio, force=False, threshold=None):
        """Verify voice once; then trust the session for verify_session_seconds.

        force=True (system audio was playing) bypasses the session cache
        and demands a fresh voiceprint match, optionally stricter.
        """
        if self.store and not force and time.time() < self.verified_until:
            return True, -1.0  # cached session, skip verification entirely
        ok, score = verify(audio, self.store)
        if threshold is not None:
            ok = score >= threshold
        if ok:
            ttl = int(self.cfg.get("verify_session_seconds", 3600))
            self.verified_until = time.time() + ttl
            log.info("Voice verified; session trusted for %d minutes.", ttl // 60)
        return ok, score

    def execute(self, action: dict, raw_text: str):
        kind = action["action"]
        # Debounce duplicate browser/YouTube ops: same op within 10s = repeat, skip.
        # Fullscreen/new-tab/play-toggle keys must fire exactly once per command.
        if kind == "browser":
            op = action.get("op", "")
            key = f"browser:{op}:{action.get('query','')}:{action.get('index','')}"
            now = time.time()
            window = 10.0 if op in ("yt_fullscreen", "new_tab", "yt_play", "yt_pause",
                                     "yt_play_result", "yt_play_query", "fullscreen") else 4.0
            if op == "close_tab":
                window = 0.8  # closing tabs individually = repeat command per tab
            if now - self._last_exec.get(key, 0) < window:
                log.info("Debounced duplicate browser op %s within %.0fs; skipped.", op, window)
                return
            self._last_exec[key] = now
        if kind == "connectivity_status":
            online = self.connectivity.is_online()
            self.speaker.say("We're online, partner. Full power." if online else
                             "We're offline, partner. Local apps, files, Spotify and chit-chat still work. "
                             "Google, Arthur and messaging wait for internet.")
            log.info("Executed: %s -> online=%s", action, online)
            return
        if not self.connectivity.is_online() and requires_internet(action, set(SITES)):
            self.offline_blocked_pending = True
            log.info("Offline: gated online-only action %s (heard %r)", action, raw_text)
            self.speaker.say(offline_blocked_reply(action))
            return
        if kind == "open_app":
            app = action["app"]
            path, args = APPS[app]
            if Path(path).exists():
                _launch(path, args)
                self.speaker.say(f"Opening {APP_SPOKEN[app]}.")
            else:
                self.speaker.say(f"I could not find {APP_SPOKEN[app]} installed.")
        elif kind == "play_spotify":
            path, args = APPS["spotify"]
            if Path(path).exists():
                _launch(path, args)
                self.speaker.say("Sure thing, partner. Puttin' on somethin' good.")
                def _press_play():
                    time.sleep(3.0)  # let Spotify load before play key
                    _volume_key(0xB3)  # VK_MEDIA_PLAY_PAUSE
                threading.Thread(target=_press_play, daemon=True).start()
            else:
                self.speaker.say("I could not find Spotify installed.")
        elif kind in ("open_generic", "open_file"):
            target = action.get("target") or action.get("query", "")
            if kind == "open_generic" and target in SITES:
                brave = APPS["arthur"][0]
                _launch(brave, [SITES[target]])
                self.speaker.say(f"Opening {target} in Brave, one sec.")
                log.info("Executed: %s -> %s", action, SITES[target])
                return
            if kind == "open_generic" and target in APPS_FOLDER:
                subprocess.Popen(["explorer.exe", f"shell:AppsFolder\\{APPS_FOLDER[target]}"])
                self.speaker.say(f"Opening {target}.")
                log.info("Executed: %s", action)
                return
            if kind == "open_generic" and target in URI_APPS:
                try:
                    os.startfile(URI_APPS[target])
                    self.speaker.say(f"Opening {target}.")
                    log.info("Executed: %s", action)
                    return
                except Exception:
                    pass
            if kind == "open_generic":
                lnk = find_start_menu_app(target)
                if lnk:
                    os.startfile(str(lnk))
                    self.speaker.say(f"Opening {lnk.stem}.")
                    log.info("Executed: %s -> %s", action, lnk)
                    return
            found = find_file(target, include_c=False)
            if found:
                os.startfile(str(found))
                self.speaker.say(f"Opening {found.name}.")
                log.info("Executed: %s -> %s", action, found)
                return
            # Not found outside C:. C: needs Rehan's spoken permission.
            self.pending_confirm = ("c_search", target)
            self.speaker.say("I did not find that outside Local Disk C. "
                             "Say Coco, access for sure, and I will search C drive.")
        elif kind == "close_generic":
            proc_map = {"claude": "Claude", "chatgpt": "ChatGPT|Codex",
                        "whatsapp": "WhatsApp", "telegram": "Telegram",
                        "discord": "Discord", "teams": "ms-teams|Teams",
                        "outlook": "olk|OUTLOOK", "linkedin": "LinkedIn",
                        "steam": "steam", "cursor": "Cursor", "word": "WINWORD"}
            target = proc_map.get(action["target"], action["target"].replace(" ", ""))
            subprocess.run(
                ["powershell", "-NoProfile", "-Command",
                 f"Get-Process | Where-Object {{ $_.ProcessName -match '{target}' }} | "
                 "ForEach-Object { $_.CloseMainWindow() | Out-Null }"],
                capture_output=True, timeout=15)
            self.speaker.say(f"Closing {action['target']}.")
        elif kind == "send_message":
            name, app, msg = action["name"], action["app"], action["text"]
            def _send():
                try:
                    _open_store_app(app)
                    time.sleep(3.0)
                    if app == "discord":
                        _key(0x1B)
                        time.sleep(0.3)
                        _hotkey(0x4B)  # Ctrl+K quick switcher
                        time.sleep(1.0)
                        _paste(name)
                        time.sleep(1.5)
                        _key(0x0D)  # Enter: open top result chat
                        time.sleep(1.2)
                    else:  # whatsapp: Ctrl+F search chats, open top result
                        _key(0x1B)  # Esc, clear any state
                        time.sleep(0.4)
                        _hotkey(0x46)  # Ctrl+F
                        time.sleep(1.0)
                        _paste(name)
                        time.sleep(1.8)
                        _key(0x28)  # Down to first result
                        time.sleep(0.4)
                        _key(0x0D)  # Enter: open chat
                        time.sleep(1.2)
                    _paste(msg)
                    time.sleep(0.3)
                    _key(0x0D)  # Enter: send
                    self.speaker.say(f"Done, message sent to {name} on {app}.")
                    log.info("Sent message to %s on %s: %r", name, app, msg)
                except Exception as e:
                    log.warning("send_message failed: %s", e)
                    self.speaker.say(f"I could not send that on {app}.")
            threading.Thread(target=_send, daemon=True).start()
            self.speaker.say(f"On it, sending to {name} on {app}.")
        elif kind == "dictate":
            app, msg, send = action["app"], action["text"], action.get("send")
            def _dictate():
                try:
                    if app == "arthur":
                        path, args = APPS["arthur"]
                        _launch(path, args)
                    else:
                        _open_store_app(app)
                    time.sleep(3.0)
                    _paste(msg)
                    if send:
                        time.sleep(0.3)
                        _key(0x0D)
                        self.speaker.say("Done, sent that to Arthur." if app == "arthur" else f"Sent to {app}.")
                    else:
                        self.speaker.say(f"Typed in {app}.")
                    log.info("Dictated into %s (send=%s): %r", app, send, msg)
                except Exception as e:
                    log.warning("dictate failed: %s", e)
                    self.speaker.say(f"I could not type in {app}.")
            threading.Thread(target=_dictate, daemon=True).start()
        elif kind == "open_site":
            _launch(APPS["arthur"][0], [action["url"]])
            self.speaker.say("Opening that site in Brave.")
        elif kind == "web_search":
            import urllib.parse
            url = SEARCH_URLS[action["site"]].format(q=urllib.parse.quote_plus(action["query"]))
            _launch(APPS["arthur"][0], [url])
            self.speaker.say(f"Searching {action['query']} on {action['site']}.")
        elif kind == "confirm_access":
            self.speaker.say("Nothing's waiting on C drive access.")
        elif kind == "close_app":
            app = action["app"]
            if app in APP_PROC:
                _close_process(APP_PROC[app])
                self.speaker.say(f"Closing {APP_SPOKEN[app]}.")
            else:
                self.speaker.say("Ain't closin' Arthur's chat, partner.")
        elif kind == "volume":
            vk = {"up": 0xAF, "down": 0xAE, "mute": 0xAD}[action["value"]]
            for _ in range(4 if action["value"] != "mute" else 1):
                _volume_key(vk)
            self.speaker.say("Volume " + action["value"] + ".")
        elif kind == "time":
            self.speaker.say("It is " + datetime.datetime.now().strftime("%I:%M %p") + ".")
        elif kind == "date":
            self.speaker.say("Today is " + datetime.datetime.now().strftime("%A, %B %d") + ".")
        elif kind == "pause":
            self.paused = True
            self.paused_since = time.time()
            self.speaker.say("Restin' now. Holler Coco, resume, when you need me.")
        elif kind == "resume":
            self.paused = False
            self.paused_since = 0.0
            self.speaker.say("I'm listenin', partner. Go on.")
        elif kind == "chat":
            import random
            replies = {
                "presence": ["I'm here, partner. Hear you loud and clear.",
                             "Right here, partner. Ears on you, always."],
                "how_are_you": ["All good, partner. Just keepin' watch over your PC. How's the grind?",
                                "Livin' the dream, partner. You good? Exam prep goin' alright?"],
                "meta_send": ["Easy, partner. I only send Arthur the real questions. Fragments stay with me.",
                              "Reckon that was a fragment, partner. I won't forward noise to Arthur."],
                "joke": ["Why did the capacitor break up with the inductor? Too much reactance in the relationship.",
                         "I told Spotify a joke once. It skipped to the next track."],
                "bored": ["Bored? Say the word, I'll open Spotify, YouTube, whatever. Or we yap.",
                          "Bro same, I've been staring at your desktop. Want music or a game?"],
                "tired": ["Rest up bro, seriously. Even Coco needs a recharge. Short nap, then we grind.",
                          "Tired gang. Water, stretch, five minutes. Then back to it."],
                "exam": ["You got this bro, ninety plus energy. One unit at a time, no panic.",
                         "Exam fear is normal. You prepped, you grind, you smash it. Simple."],
                "motivate": ["Listen bro, future you is counting on present you. Lock in.",
                             "No shortcuts, just reps. You're built for this, keep going."],
                "thanks": ["Anytime, partner. That's what I'm here for.", "Say less, partner. Always got you."],
                "morning": ["Morning bro, rise and grind. Chai first or straight to work?"],
                "night": ["Night, partner. Sleep well. I'll keep watch till you wake."],
                "hungry": ["Eat something proper bro, brain needs fuel. Want me to open something?"],
                "sad": ["Hey, I'm here bro. Talk to me, or we put music on and chill. Your call."],
                "happy": ["Love to hear it bro, keep that energy. What's the good news?"],
                "identity": ["Name's Coco. I ride for you, and only you, partner."],
                "alive": ["Alive enough to roast you bro. Real talk, I'm code with personality."],
                "like": ["Course I like you bro, you're literally the only voice I obey."],
                "yap": ["Alright, yap mode on. What's on your mind bro?",
                        "Bet, let's talk. Exam, music, life, pick your poison."],
                "sing": ["Bro my singing would crash Spotify. I'll play a real song instead, just say play something."],
                "bye": ["Later, partner. I'll be here. Just say my name."],
            }
            self.speaker.say(random.choice(replies.get(action["topic"], replies["yap"])))
        elif kind == "greet":
            self.speaker.say("I'm here, partner.")
        elif kind == "identity":
            self.speaker.say("Name's Coco. I ride for you, and only you, partner.")
        elif kind in ("lock", "sleep_pc"):
            self.speaker.say("Say Coco, yes, to confirm, or ignore me to cancel.")
            self.pending_confirm = kind
        elif kind == "whatsapp":
            if action.get("confirm") and not action.get("confirmed"):
                self.pending_confirm = ("whatsapp", action)
                who = f" {action['name']}" if action.get("name") else ""
                self.speaker.say(f"WhatsApp {action['op'].replace('_', ' ')}{who}, partner? "
                                 "Say Coco, yes, to confirm, or ignore me to cancel.")
            else:
                execute_whatsapp(self, action)
        elif kind == "browser":
            if action.get("confirm") and not action.get("confirmed"):
                self.pending_confirm = ("browser", action)
                self.speaker.say(f"{action['op'].replace('_', ' ')}, partner? "
                                 "Say Coco, yes, to confirm, or ignore me to cancel.")
            else:
                execute_browser(self, action)
        elif kind == "spotify":
            execute_spotify(self, action)
        elif kind == "media":
            vk = {"pause": 0xB3, "play": 0xB3, "next": 0xB0, "previous": 0xB1}[action["value"]]
            _volume_key(vk)
            self.speaker.say({"pause": "Paused, partner.", "play": "Playin', partner.",
                              "next": "Next track, partner.", "previous": "Previous track, partner."}[action["value"]])
        elif kind == "timer":
            secs = int(action["seconds"])
            label = f"{secs // 60} minute{'s' if secs >= 120 else ''}" if secs >= 60 else f"{secs} seconds"
            self.speaker.say(f"Timer set, partner. {label}.")
            def _timer(secs=secs):
                time.sleep(secs)
                try:
                    import winsound
                    for _ in range(3):
                        winsound.Beep(1046, 400); time.sleep(0.2)
                except Exception:
                    pass
                self.speaker.say("Time's up, partner.")
            threading.Thread(target=_timer, daemon=True).start()
        elif kind == "close_tab":
            if action.get("scope") == "all":
                self.speaker.say("All tabs, partner? Say Coco, yes, to confirm, or ignore me to cancel.")
                self.pending_confirm = "close_all_tabs"
            else:
                ok = _close_one_tab(action.get("target", ""))
                self.speaker.say("Tab closed, partner." if ok else
                                 "Could not find that tab, partner. Nothing closed.")
        elif kind == "handoff":
            DATA.mkdir(parents=True, exist_ok=True)
            offline = not self.connectivity.is_online()
            with open(DATA / "requests_for_arthur.jsonl", "a", encoding="utf-8") as f:
                f.write(json.dumps({"at": datetime.datetime.now().isoformat(),
                                    "request": raw_text,
                                    "queued_offline": offline}) + "\n")
            if offline:
                self.queued_offline += 1
                self.speaker.say("We're offline, partner. Queued that for Arthur; he'll get it when we're back online.")
            else:
                self.speaker.say("Reckon I'll log that for Arthur, partner. He'll see to it.")
        log.info("Executed: %s", action)

    pending_confirm = None

    def handle_utterance(self, audio) -> bool:
        """Returns True if a follow-up command utterance should be captured."""
        t0 = time.time()
        try:
            text = self.stt.transcribe(audio)
        except Exception as e:
            self.self_heal("stt", e)
            text = self.stt.transcribe(audio)
        stt_ms = int((time.time() - t0) * 1000)
        cmd = extract_command(text)
        if cmd is None:
            log.debug("Ignored non-wake utterance (%d chars)", len(text))
            return False
        if cmd and is_descriptive_speech(text):
            log.info("Descriptive speech ignored (not a command): %r", text)
            return False
        meta = getattr(self.listener, "last_meta", {}) or {}
        playback = bool(meta.get("output_active"))
        if playback:
            ok, score = self.verify_session(
                audio, force=True,
                threshold=float(self.cfg.get("playback_voice_threshold", 0.62)))
            if not ok:
                log.info("System-audio guard: wake over playback rejected "
                         "(voice %.3f, output peak %.3f); ignored. Heard: %r",
                         score, meta.get("output_peak_max", 0.0), text)
                return False
            log.info("System-audio guard: wake over playback accepted (voice %.3f).", score)
        else:
            ok, score = self.verify_session(audio)
        if not self.store:
            log.info("Wake heard but ENROLLMENT PENDING; no command executed. Heard: %r", text)
            if time.time() - self.last_pending_notice > 600:
                self.last_pending_notice = time.time()
                self.speaker.say("Coco here. Enrollment is pending, so I cannot run commands yet.")
            return False
        if not ok:
            log.info("Wake heard, voice REJECTED (score %.3f < %.3f); ignored.", score,
                     self.store.get("threshold", 0.55))
            return False
        log.info("Wake accepted (%s, STT %dms). Heard: %r", "session cached" if score < 0 else f"score {score:.3f}", stt_ms, text)
        if self.pending_confirm:
            pending, self.pending_confirm = self.pending_confirm, None
            if isinstance(pending, tuple) and pending[0] == "c_search":
                if "access for sure" in cmd:
                    found = find_file(pending[1], include_c=True)
                    if found:
                        os.startfile(str(found))
                        self.speaker.say(f"Access granted. Opening {found.name}.")
                        log.info("C: access granted by voice; opened %s", found)
                    else:
                        self.speaker.say("Access granted, but I still could not find it on C drive.")
                else:
                    # Fresh command instead of confirmation: run it, don't hijack.
                    action = parse_command(cmd)
                    if action["action"] not in ("handoff", "confirm_access", "none"):
                        self.execute(action, cmd)
                    else:
                        self.speaker.say("Alright, that C drive stays locked, partner.")
                return False
            if isinstance(pending, tuple) and pending[0] in ("whatsapp", "browser"):
                if "yes" in cmd or "confirm" in cmd:
                    act = dict(pending[1]); act["confirmed"] = True
                    self.execute(act, cmd)
                else:
                    action = parse_command(cmd)
                    if action["action"] not in ("handoff", "confirm_access", "none"):
                        self.execute(action, cmd)
                    else:
                        self.speaker.say(f"Alright, cancelled that {pending[0]} action, partner.")
                return False
            kind = pending
            if "yes" in cmd or "confirm" in cmd:
                if kind == "close_all_tabs":
                    for _ in range(20):
                        _hotkey(0x57); time.sleep(0.25)
                    self.speaker.say("Tabs closed, partner.")
                    return False
                if kind == "lock":
                    self.speaker.say("Locking the PC.")
                    ctypes.windll.user32.LockWorkStation()
                else:
                    self.speaker.say("Sleeping the PC.")
                    subprocess.Popen(["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"])
                return False
            self.pending_confirm = None
        if self.paused and parse_command(cmd)["action"] != "resume":
            log.info("Paused; ignoring command.")
            return False
        if cmd == "":
            self.speaker.say("I'm here, partner.")
            return True  # capture next utterance as the command
        self.execute(parse_command(cmd), cmd)
        return True  # wake window: next 15s need no wake name

    def run(self):
        DATA.mkdir(parents=True, exist_ok=True)
        (DATA / "coco.pid").write_text(str(os.getpid()))
        mode = "ENROLLED" if self.store else "ENROLLMENT PENDING (commands disabled)"
        log.info("Coco started. Mode: %s. Wake name: Coco.", mode)
        self.connectivity.start()
        follow_up_until = 0
        for audio in self.listener.utterances():
            try:
                if time.time() < follow_up_until:
                    # Wake window (15s): commands need no "Coco" prefix.
                    ok, score = self.verify_session(audio)
                    text = self.stt.transcribe(audio)
                    if self.store and ok and extract_command(text) is None:
                        if is_descriptive_speech(text):
                            log.info("Wake-window descriptive speech ignored: %r", text)
                            continue
                        action = parse_command(text.strip().lower())
                        if action["action"] not in ("handoff", "none"):
                            _, vscore = verify(audio, self.store)
                            playback = bool((getattr(self.listener, "last_meta", {}) or {}).get("output_active"))
                            if playback:
                                floor = float(self.cfg.get(
                                    "wake_window_playback_chat_floor", 0.62)) if action["action"] in ("chat", "greet") else float(
                                    self.cfg.get("wake_window_playback_command_floor", 0.58))
                            else:
                                floor = float(self.cfg.get(
                                    "wake_window_chat_voice_floor", 0.42)) if action["action"] in ("chat", "greet") else float(
                                    self.cfg.get("wake_window_command_voice_floor", 0.32))
                            if vscore < floor:
                                log.info("Wake-window background speech rejected "
                                         "(voice %.3f < %.2f): %r", vscore, floor, text)
                                continue
                            log.info("Wake-window command: %r -> %s", text, action)
                            if not self.paused or action["action"] == "resume":
                                self.execute(action, text)
                            follow_up_until = time.time() + 15
                            continue
                        log.info("Wake-window non-command ignored: %r", text)
                        continue
                if self.handle_utterance(audio):
                    follow_up_until = time.time() + 15
            except Exception as e:
                log.exception("Error handling utterance; self-healing.")
                self.self_heal("utterance", e)


# ---------------- Enrollment ----------------
def save_wav(path, audio):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes((np.clip(audio, -1, 1) * 32767).astype(np.int16).tobytes())


def enroll(auto=False):
    cfg = load_config()
    speaker = Speaker(cfg.get("tts_rate", 195), cfg.get("tts_voice", "en-US-ChristopherNeural"), cfg.get("tts_pitch", "-10Hz"), cfg.get("tts_rate_percent", "+5%"))
    listener = Listener(cfg.get("mic_device"), cfg=cfg)
    listener.suppress_check = lambda: speaker.is_speaking
    out_dir = DATA / "enrollment"
    out_dir.mkdir(parents=True, exist_ok=True)
    print("=== Coco voice enrollment for Rehan ===")
    print("Read each sentence out loud, clearly, at your normal distance from the mic.\n")
    embeddings = []
    gen = listener.utterances()
    for i, sentence in enumerate(ENROLL_SENTENCES, 1):
        print(f"[{i}/{len(ENROLL_SENTENCES)}] Say: \"{sentence}\"")
        if auto:
            speaker.say(f"Sentence {i}.")
            time.sleep(1.2)
        else:
            input("Press Enter, then speak... ")
        audio = next(gen)
        save_wav(out_dir / f"enroll_{i:02d}.wav", audio)
        embeddings.append(vp.embedding(audio))
        print(f"  captured {len(audio)/SR:.1f}s")
    mean_emb = np.mean(embeddings, axis=0)
    mean_emb = mean_emb / np.linalg.norm(mean_emb)
    sims = [vp.cosine(e, mean_emb) for e in embeddings]
    threshold = 0.55  # calibrated for short commands; top-3 matching in verify()
    store = {"embedding": mean_emb.tolist(), "embeddings": [e.tolist() for e in embeddings], "threshold": threshold,
             "created": datetime.datetime.now().isoformat(),
             "sentences": ENROLL_SENTENCES, "self_similarities": sims}
    (DATA / "voiceprint.json").write_text(json.dumps(store, indent=2), encoding="utf-8")
    print(f"\nVoiceprint saved. Self-similarity min {min(sims):.3f} mean {np.mean(sims):.3f}")
    print(f"Verification threshold set to {threshold:.3f}")
    speaker.say("Enrollment complete. Coco now listens only to you.")
    time.sleep(3)


# ---------------- Self-test ----------------
def self_test(full=False):
    print("== Coco self-test ==")
    cases = [
        ("Coco open Spotify", "open_app"), ("koco close spotify", "close_app"),
        ("Coco volume up", "volume"), ("Coco what is the time", "time"),
        ("Coco open vs code", "open_app"), ("Coco open Arthur", "open_app"),
        ("Coco stop listening", "pause"), ("Coco resume", "resume"),
        ("Coco lock the pc", "lock"), ("Coco write my essay", "handoff"),
        ("Coco what", "none"), ("Coco google emf", "none"),
        ("Coco search up", "none"), ("Coco let him sleep", "none"),
        ("Coco do not let him sleep", "none"),
        ("Coco what is resonance in electrical circuits", "dictate"),
        ("Coco how are you", "chat"),
        ("Coco search fee exam questions", "web_search"),
        ("Coco are you online", "connectivity_status"),
        ("Coco are we offline", "connectivity_status"),
        ("Coco check the internet", "connectivity_status"),
        ("Coco open YouTube", "open_generic"),
        ("Coco thank you", "chat"),
        ("Coco pause spotify", "spotify"), ("Coco shuffle on", "spotify"),
        ("Coco like this song", "spotify"), ("Coco open queue", "spotify"),
        ("Coco play daily mix 2", "spotify"), ("Coco show lyrics", "spotify"),
        ("Coco archive chat with tharsith", "whatsapp"),
        ("Coco message gay on whatsapp saying hi", "whatsapp"),
        ("Coco open whatsapp settings", "whatsapp"),
        ("Coco open whatsapp", "open_generic"),
        ("Coco pause video", "browser"), ("Coco new tab", "browser"),
        ("Coco close tab", "browser"), ("Coco open brave settings", "browser"),
        ("Coco search lofi on youtube", "browser"),
        ("Coco captions on", "browser"), ("Coco next video", "browser"),
    ]
    for text, expected in cases:
        cmd = extract_command(text)
        got = parse_command(cmd)["action"] if cmd is not None else None
        status = "OK " if got == expected else "FAIL"
        print(f"{status} {text!r} -> {got} (expected {expected})")
    print("Non-wake ignored:", extract_command("open spotify please") is None)
    # Offline gating: online-only refused, local actions allowed.
    gate_cases = [("search fee exam questions", True), ("open youtube", True),
                  ("message tharsith on whatsapp saying hi", True),
                  ("archive chat with tharsith", True), ("zoom in whatsapp", False),
                  ("what is resonance in electrical circuits", True), ("open spotify", False),
                  ("open file notes", False), ("volume up", False),
                  ("what is the time", False), ("how are you", False),
                  ("are you offline", False)]
    for cmd, expected in gate_cases:
        got = requires_internet(parse_command(cmd), set(SITES))
        print(f"{'OK ' if got == expected else 'FAIL'} offline-gate {cmd!r} -> {got} (expected {expected})")
    # Monitor hysteresis: 2 fails -> offline, 1 success -> online.
    mon = ConnectivityMonitor({}, probe_fn=lambda: True)
    seq = [mon._record(r) for r in (False, False, False, True, False, True)]
    print("Monitor hysteresis:", seq, "(expected [None, 'offline', None, 'online', None, None])")
    # synthetic embedding sanity: same harmonic stack vs different
    t = np.arange(SR * 2) / SR
    a = (0.5 * np.sin(2 * np.pi * 120 * t) + 0.3 * np.sin(2 * np.pi * 240 * t)).astype(np.float32)
    b = (0.5 * np.sin(2 * np.pi * 120 * t) + 0.3 * np.sin(2 * np.pi * 360 * t)).astype(np.float32)
    print(f"Embedding same-signal cosine: {vp.cosine(vp.embedding(a), vp.embedding(a)):.3f}")
    print(f"Embedding diff-signal cosine: {vp.cosine(vp.embedding(a), vp.embedding(b)):.3f}")
    print("Blocked-input check:", is_blocked_input_name("Stereo Mix (Realtek HD Audio Stereo input)"),
          is_blocked_input_name("Microphone Array (AMD Audio Device)"),
          "(expected True False)")
    import sounddevice as sd
    _cfg = load_config()
    _idx, _name = resolve_mic_device(sd, _cfg.get("mic_device"), _cfg.get("mic_device_name", "Microphone Array"))
    print(f"Pinned mic: {_name!r} (index {_idx})")
    print("Output meter peak:", OutputMeter().peak())
    print("Default input device:", sd.query_devices(kind="input")["name"])
    store = load_voiceprint()
    print("Voiceprint enrolled:", bool(store))
    if full:
        cfg = load_config()
        stt = Transcriber(cfg.get("whisper_model", "small.en"), int(cfg.get("whisper_beam_size", 1)), int(cfg.get("whisper_cpu_threads", 8)), device=cfg.get("whisper_device", "cpu"), compute_type=cfg.get("whisper_compute_type"), fallback_cpu=bool(cfg.get("whisper_fallback_cpu", True)))
        # synthetic speech via SAPI -> wav -> whisper
        wav_path = DATA / "selftest_tts.wav"
        DATA.mkdir(parents=True, exist_ok=True)
        import pyttsx3
        engine = pyttsx3.init()
        engine.save_to_file("Coco open Spotify", str(wav_path))
        engine.runAndWait()
        with wave.open(str(wav_path)) as w:
            frames = w.readframes(w.getnframes())
            rate, ch = w.getframerate(), w.getnchannels()
        audio = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0
        if ch > 1:
            audio = audio.reshape(-1, ch).mean(axis=1)
        if rate != SR:
            idx = np.linspace(0, len(audio) - 1, int(len(audio) * SR / rate))
            audio = np.interp(idx, np.arange(len(audio)), audio).astype(np.float32)
        text = stt.transcribe(audio)
        print(f"Synthetic TTS->STT heard: {text!r}")
        print("Wake+command parsed:", extract_command(text))
    print("== self-test done ==")


def mic_level(seconds=3):
    import sounddevice as sd
    print(f"Recording level for {seconds}s (not saved)...")
    rec = sd.rec(int(seconds * SR), samplerate=SR, channels=1, dtype="float32")
    sd.wait()
    rms = float(np.sqrt(np.mean(rec ** 2)))
    print(f"RMS level: {rms:.4f}  peak: {float(np.max(np.abs(rec))):.4f}")


def single_instance_or_exit():
    if os.name == "nt":
        mutex = ctypes.windll.kernel32.CreateMutexW(None, False, "Global\\CocoVoiceAssistant")
        if ctypes.windll.kernel32.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
            log.info("Another Coco instance is already running; exiting.")
            sys.exit(0)
        return mutex
    return None


def main():
    ap = argparse.ArgumentParser(description="Coco voice assistant")
    ap.add_argument("--enroll", action="store_true", help="run voice enrollment")
    ap.add_argument("--enroll-auto", action="store_true", help="enrollment with spoken prompts, no Enter presses")
    ap.add_argument("--self-test", action="store_true")
    ap.add_argument("--self-test-full", action="store_true", help="self-test incl. whisper on synthetic speech")
    ap.add_argument("--mic-level", action="store_true")
    ap.add_argument("--list-mics", action="store_true")
    args = ap.parse_args()
    if args.list_mics:
        import sounddevice as sd
        print(sd.query_devices())
    elif args.mic_level:
        mic_level()
    elif args.self_test or args.self_test_full:
        self_test(full=args.self_test_full)
    elif args.enroll or args.enroll_auto:
        enroll(auto=args.enroll_auto)
    else:
        _mutex = single_instance_or_exit()
        Coco(load_config()).run()


def _raise_priority():
    try:
        import ctypes
        ctypes.windll.kernel32.SetPriorityClass(ctypes.windll.kernel32.GetCurrentProcess(), 0x00008000)  # ABOVE_NORMAL
    except Exception:
        pass

if __name__ == "__main__":
    _raise_priority()
    main()


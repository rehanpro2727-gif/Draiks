"""Lightweight speaker embedding for Draiks.

Log-mel filterbank statistics (mean/std/delta-mean) with per-utterance CMVN.
No heavy ML dependency: numpy only. This is a pragmatic v1 voiceprint —
good at telling Mohammed apart from other voices in the same room/mic,
NOT security-grade biometrics. Threshold is calibrated at enrollment.
"""
import numpy as np

SR = 16000
N_MEL = 26


def _mel_filterbank(nfilt=N_MEL, nfft=512, sr=SR, low=80, high=7600):
    def hz2mel(hz):
        return 2595 * np.log10(1 + hz / 700.0)

    def mel2hz(mel):
        return 700 * (10 ** (mel / 2595.0) - 1)

    points = mel2hz(np.linspace(hz2mel(low), hz2mel(high), nfilt + 2))
    bins = np.floor((nfft + 1) * points / sr).astype(int)
    fb = np.zeros((nfilt, nfft // 2 + 1))
    for j in range(nfilt):
        lo, ctr, hi = bins[j], bins[j + 1], bins[j + 2]
        for i in range(lo, ctr):
            if ctr > lo:
                fb[j, i] = (i - lo) / (ctr - lo)
        for i in range(ctr, hi):
            if hi > ctr:
                fb[j, i] = (hi - i) / (hi - ctr)
    return fb


_FB = _mel_filterbank()


def embedding(audio: np.ndarray, sr: int = SR) -> np.ndarray:
    """audio: float32 mono in [-1, 1]. Returns L2-normalised embedding."""
    x = np.asarray(audio, dtype=np.float64).flatten()
    if sr != SR:  # crude resample
        idx = np.linspace(0, len(x) - 1, int(len(x) * SR / sr))
        x = np.interp(idx, np.arange(len(x)), x)
    if len(x) < SR // 4:
        x = np.pad(x, (0, SR // 4 - len(x)))
    # pre-emphasis
    x = np.append(x[0], x[1:] - 0.97 * x[:-1])
    frame, hop, nfft = 400, 160, 512
    n_frames = 1 + (len(x) - frame) // hop
    frames = np.stack([x[i * hop:i * hop + frame] for i in range(n_frames)])
    frames = frames * np.hamming(frame)
    power = (np.abs(np.fft.rfft(frames, nfft)) ** 2) / nfft
    energy = power.sum(axis=1)
    mel = np.log(np.maximum(power @ _FB.T, 1e-10))
    # keep voiced frames (top 60% energy) to reduce silence/room noise
    if len(mel) > 10:
        thresh = np.percentile(energy, 40)
        mel = mel[energy >= thresh]
    # Spectral-envelope shape: band-centred mel mean/std -> DCT (MFCC-like,
    # dropping c0 so overall loudness/channel level doesn't dominate).
    def dct(v, keep):
        n = len(v)
        k = np.arange(keep)[:, None]
        basis = np.cos(np.pi * k * (2 * np.arange(n) + 1) / (2 * n))
        return basis @ v

    mel_mean = mel.mean(axis=0)
    mel_mean = mel_mean - mel_mean.mean()
    mel_std = mel.std(axis=0)
    mel_std = mel_std - mel_std.mean()
    delta = np.gradient(mel, axis=0)
    # Pitch (median log-F0 via autocorrelation on voiced frames) — a strong
    # speaker cue that pure spectral shape misses.
    f0s = []
    raw_frames = frames[energy >= np.percentile(energy, 60)] if len(frames) > 10 else frames
    for fr in raw_frames[::3]:
        corr = np.correlate(fr, fr, mode="full")[len(fr) - 1:]
        lo, hi = SR // 300, SR // 70  # 70-300 Hz
        if hi < len(corr):
            lag = lo + int(np.argmax(corr[lo:hi]))
            if corr[lag] > 0.3 * corr[0]:
                f0s.append(np.log(SR / lag))
    if f0s:
        pitch = np.array([np.median(f0s), np.percentile(f0s, 75) - np.percentile(f0s, 25)])
    else:
        pitch = np.array([np.log(120.0), 0.2])
    feat = np.concatenate([
        2.0 * dct(mel_mean, 13)[1:],          # timbre shape
        1.0 * dct(mel_std, 9)[1:],            # spectral variability shape
        0.5 * delta.std(axis=0),              # dynamics
        1.2 * (pitch - np.array([np.log(140.0), 0.2])),  # pitch, centred (low weight: unstable on short commands)
    ])
    norm = np.linalg.norm(feat)
    return (feat / norm) if norm > 0 else feat


def cosine(a, b) -> float:
    a, b = np.asarray(a, dtype=np.float64), np.asarray(b, dtype=np.float64)
    denom = np.linalg.norm(a) * np.linalg.norm(b)
    return float(np.dot(a, b) / denom) if denom > 0 else 0.0

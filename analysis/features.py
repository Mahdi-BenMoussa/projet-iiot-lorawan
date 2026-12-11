"""Couche 4 — fonction 1 : indicateurs temporels + analyse fréquentielle (FFT)."""
import numpy as np
from scipy.stats import kurtosis
from scipy.signal import hilbert

# Roulement SKF 6205 (CWRU, côté entraînement) — multiplicateurs de la fréquence de rotation
BEARING_MULT = {"BPFO": 3.5848, "BPFI": 5.4152, "BSF": 4.7135, "FTF": 0.39828}


def time_features(x):
    x = np.asarray(x, float)
    rms = float(np.sqrt(np.mean(x ** 2)))
    peak = float(np.max(np.abs(x)))
    return {
        "rms": rms,
        "peak": peak,
        "crest": peak / rms if rms > 0 else 0.0,
        "kurtosis": float(kurtosis(x, fisher=False)),   # ~3 pour un signal sain
        "std": float(np.std(x)),
    }


def spectrum(x, fs):
    """Spectre d'amplitude (fenêtre de Hann)."""
    x = np.asarray(x, float) - np.mean(x)
    w = np.hanning(len(x))
    X = np.abs(np.fft.rfft(x * w)) * 2 / np.sum(w)
    f = np.fft.rfftfreq(len(x), 1 / fs)
    return f, X


def envelope_spectrum(x, fs):
    """Spectre d'enveloppe : méthode classique pour faire ressortir BPFO/BPFI."""
    env = np.abs(hilbert(np.asarray(x, float) - np.mean(x)))
    return spectrum(env, fs)


def defect_frequencies(rpm):
    fr = rpm / 60.0
    return {k: m * fr for k, m in BEARING_MULT.items()}


def band_amplitude(f, X, f0, tol=6.0):
    """Amplitude max du spectre autour de f0 ± tol Hz."""
    m = (f >= f0 - tol) & (f <= f0 + tol)
    return float(X[m].max()) if m.any() else 0.0


def analyze(x, fs, rpm=1797):
    feats = time_features(x)
    fe, Xe = envelope_spectrum(x, fs)
    for name, f0 in defect_frequencies(rpm).items():
        if name in ("BPFO", "BPFI"):
            feats[f"env_{name}"] = band_amplitude(fe, Xe, f0)
    return feats

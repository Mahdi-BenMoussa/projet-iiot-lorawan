"""
Test hors réseau (sans Docker) : dataset -> trames LoRaWAN -> réassemblage -> indicateurs -> règles.
Usage :
    python analysis/test_offline.py data/97.mat data/130.mat
Sans argument : signaux synthétiques (sain puis défaut bague extérieure).
"""
import sys, os
import numpy as np
sys.path.insert(0, os.path.dirname(__file__))
from payload import FS, WINDOW, encode_window, decode_frame, Reassembler
from features import analyze, defect_frequencies
from rules import RuleEngine


def load_mat(path):
    import scipy.io as sio
    m = sio.loadmat(path)
    key = [k for k in m if k.endswith("_DE_time")][0]
    return m[key].ravel()


def synthetic(n, faulty, rng):
    t = np.arange(n) / FS
    x = 0.05 * np.sin(2 * np.pi * 29.95 * t) + 0.04 * rng.standard_normal(n)
    if faulty:  # impacts périodiques à BPFO excitant une résonance à 3 kHz
        bpfo = defect_frequencies(1797)["BPFO"]
        imp = np.zeros(n); imp[(np.arange(0, t[-1], 1 / bpfo) * FS).astype(int)] = 1
        h = np.exp(-800 * t[:200]) * np.sin(2 * np.pi * 3000 * t[:200])
        x += 1.5 * np.convolve(imp, h)[:n]
    return x


def main():
    rng = np.random.default_rng(0)
    if len(sys.argv) > 1:
        signals = [(os.path.basename(p), load_mat(p)) for p in sys.argv[1:]]
    else:
        signals = [("synth_sain", synthetic(WINDOW * 15, False, rng)),
                   ("synth_defaut_BPFO", synthetic(WINDOW * 15, True, rng))]

    re_, engine, wid = Reassembler(), RuleEngine(), 0
    for name, sig in signals:
        print(f"\n=== {name} ({len(sig)} échantillons) ===")
        for k, start in enumerate(range(0, len(sig) - WINDOW + 1, WINDOW)):
            if k >= 15:                            # 15 fenêtres max par fichier
                break
            frames = encode_window(sig[start:start + WINDOW], 1, wid, 45.0)
            win = None
            for fr in frames:                      # simulation de la réception
                r = re_.push(decode_frame(fr))
                if r is not None:
                    win = r
            f = analyze(win, FS); f["temp_c"] = 45.0
            ev = engine.evaluate(1, f)
            print(f"win {wid:3d} | {len(frames)} trames ({len(frames[0])} o) | "
                  f"RMS={f['rms']:.3f} Crête={f['crest']:.2f} Kurt={f['kurtosis']:.2f} "
                  f"envBPFO={f['env_BPFO']:.4f} envBPFI={f['env_BPFI']:.4f}"
                  + ("".join(f"  >> {e['event']} {e['metric']} [{e['severity']}]" for e in ev)))
            wid += 1


if __name__ == "__main__":
    main()

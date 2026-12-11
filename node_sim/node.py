"""
Couche 1 + 2 : nœud capteur LoRaWAN simulé + passerelle virtuelle.
Rejoue les vibrations CWRU (ou un signal synthétique), découpe chaque fenêtre en trames
(analysis/payload.py), chiffre en AES-128 et envoie vers ChirpStack après un join OTAA.

Exemples :
  python node_sim\\node.py --mat data\\97.mat data\\130.mat --windows 15
  python node_sim\\node.py --synthetic
"""
import argparse, json, os, sys, time
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "analysis"))
from lorawan import build_join_request, parse_join_accept, build_uplink, MTYPE_JOIN_ACCEPT
from gateway import VirtualGateway
from payload import FS, WINDOW, encode_window


def load_signal(path):
    import scipy.io as sio
    m = sio.loadmat(path)
    key = [k for k in m if k.endswith("_DE_time")][0]
    return m[key].ravel()


def synthetic(n, faulty, rng, mult=3.5848):
    t = np.arange(n) / FS
    x = 0.05 * np.sin(2 * np.pi * 29.95 * t) + 0.04 * rng.standard_normal(n)
    if faulty:
        fdef = mult * 1797 / 60                     # 3.5848 = BPFO, 5.4152 = BPFI
        imp = np.zeros(n); imp[(np.arange(0, t[-1], 1 / fdef) * FS).astype(int)] = 1
        h = np.exp(-800 * t[:200]) * np.sin(2 * np.pi * 3000 * t[:200])
        x += 1.5 * np.convolve(imp, h)[:n]
    return x


def next_dev_nonce(dev_eui):
    """DevNonce incrémental persistant (ChirpStack refuse un DevNonce déjà utilisé)."""
    f = os.path.join(HERE, f"state_{dev_eui}.json")
    st = json.load(open(f)) if os.path.exists(f) else {"dev_nonce": 0}
    st["dev_nonce"] = (st["dev_nonce"] + 1) & 0xFFFF
    json.dump(st, open(f, "w"))
    return st["dev_nonce"]


def otaa_join(gw, cfg, app_key, retries=5):
    for attempt in range(1, retries + 1):
        dn = next_dev_nonce(cfg["dev_eui"])
        gw.send_uplink(build_join_request(app_key, cfg["join_eui"], cfg["dev_eui"], dn))
        print(f"[OTAA] Join-Request envoyé (DevNonce={dn}, tentative {attempt})")
        deadline = time.time() + 8
        while time.time() < deadline:
            phy = gw.wait_downlink(deadline - time.time())
            if phy and phy[0] == MTYPE_JOIN_ACCEPT:
                s = parse_join_accept(app_key, phy, dn)
                print(f"[OTAA] Join-Accept OK -> DevAddr={s['dev_addr']:08X}")
                print(f"       NwkSKey={s['nwk_skey'].hex()}  AppSKey={s['app_skey'].hex()}")
                return s
    raise SystemExit("[OTAA] Échec du join : vérifier DevEUI/AppKey, gateway enregistrée, ChirpStack démarré.")


def build_demo(n, rng, data_dir):
    """Scénario de démonstration : 6 phases de n fenêtres.
    Phases CRITIQUE = vraies données CWRU ; phases ALERTE = défauts simulés sur le signal sain 97.mat."""
    def mat(name):
        p = os.path.join(data_dir, name)
        return load_signal(p) if os.path.exists(p) else None
    healthy, ir, orr = mat("97.mat"), mat("105.mat"), mat("130.mat")
    if healthy is None:
        print("[demo] data/97.mat absent -> signal sain synthétique")
        healthy = synthetic(WINDOW * n * 6, False, rng)
    if ir is None or orr is None:
        print("[demo] 105/130.mat absents -> défaut synthétique")
        ir = synthetic(WINDOW * n * 2, True, rng, 5.4152)
        orr = synthetic(WINDOW * n * 2, True, rng, 3.5848)
    fr = 1797 / 60.0
    t = np.arange(WINDOW) / FS

    def unbalance(x, w):            # balourd : composante 1x rotation (29,95 Hz) -> RMS élevé, sans chocs
        return x + 0.42 * np.sin(2 * np.pi * fr * (t + w * WINDOW / FS))

    def spikes(x, w):               # chocs isolés non périodiques -> facteur de crête élevé, kurtosis < seuil
        x = x.copy()
        i = rng.integers(100, WINDOW - 100)
        x[i] = np.sign(rng.standard_normal()) * 6.0 * np.sqrt(np.mean(x ** 2))   # choc = 6 x RMS
        return x

    def combined(x, w):             # défaut multiple : bague intérieure + bague extérieure (fin de vie)
        nwin_o = (len(orr) - WINDOW) // WINDOW
        j = (w + 3) % nwin_o
        return x + orr[j * WINDOW:(j + 1) * WINDOW]

    #        libellé affiché                                            signal   transfo     T début -> fin
    phases = [("NORMAL - roulement sain (97.mat)",                      healthy, None,      42, 42),
              ("CRITIQUE - défaut bague intérieure BPFI (105.mat)",     ir,      None,      42, 50),
              ("CRITIQUE - défaut bague extérieure BPFO (130.mat)",     orr,     None,      50, 58),
              ("ALERTE - RMS élevé : balourd simulé (97.mat + 1x)",     healthy, unbalance, 58, 60),
              ("ALERTE - facteur de crête : chocs isolés (97.mat)",     healthy, spikes,    60, 63),
              ("ALERTE - échauffement du palier > 70 °C (97.mat)",      healthy, None,      71, 80),
              ("CRITIQUE - défaut multiple : BPFI + BPFO + RMS + T > 70 °C", ir, combined, 80, 88)]
    out = []
    for k, (label, sig, fn, t0, t1) in enumerate(phases):
        nwin = (len(sig) - WINDOW) // WINDOW
        for w in range(n):
            j = (k * n + w) % nwin if sig is healthy else w % nwin
            x = sig[j * WINDOW:(j + 1) * WINDOW]
            if fn:
                x = fn(x, w)
            temp = t0 + (t1 - t0) * w / max(n - 1, 1) + rng.normal(0, 0.15)
            out.append((label, x, temp))
    return out


def build_files(sources, n, rng):
    out, temp = [], 42.0
    for name, sig in sources:
        faulty = ("defaut" in name) if name.startswith("synth") else \
            not name.startswith(("97.", "98.", "99.", "100."))
        for w in range(n):
            start = (w * WINDOW) % (len(sig) - WINDOW)
            temp += (0.8 if faulty else 0.0) + rng.normal(0, 0.2)
            out.append((f"Rejeu {name}", sig[start:start + WINDOW], temp))
    return out


def dry_run(windows):
    """Sans réseau : applique directement l'analyse et les règles (vérification du scénario)."""
    sys.path.insert(0, os.path.join(HERE, "..", "analysis"))
    from features import analyze
    from rules import RuleEngine
    eng, cur = RuleEngine(), None
    for wid, (label, x, temp) in enumerate(windows):
        if label != cur:
            print(f"\n=== {label} ===")
            cur = label
        f = analyze(x, FS); f["temp_c"] = temp
        ev = eng.evaluate(1, f)
        act = [(r.metric, r.severity) for r in eng.rules if r.active]
        st = "CRITIQUE" if any(s == "CRITICAL" for _, s in act) else "ALERTE" if act else "NORMAL"
        print(f"win {wid:3d} | RMS={f['rms']:.3f} Crête={f['crest']:.2f} Kurt={f['kurtosis']:.2f} "
              f"BPFO={f['env_BPFO']:.3f} BPFI={f['env_BPFI']:.3f} T={temp:5.1f} | {st:8s} "
              + " ".join(f"{e['event']}:{e['metric']}" for e in ev))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=os.path.join(HERE, "config.json"))
    ap.add_argument("--mat", nargs="*", help="fichiers CWRU .mat rejoués dans l'ordre")
    ap.add_argument("--synthetic", action="store_true")
    ap.add_argument("--demo", action="store_true",
                    help="scénario 7 phases : normal, BPFI, BPFO, alerte RMS, alerte crête, alerte température, défaut multiple")
    ap.add_argument("--data", default=os.path.join(HERE, "..", "data"), help="dossier des fichiers CWRU")
    ap.add_argument("--dry-run", action="store_true", help="vérifier le scénario sans réseau")
    ap.add_argument("--machine", type=int, default=1)
    ap.add_argument("--windows", type=int, default=15, help="fenêtres par fichier / par phase")
    a = ap.parse_args()

    rng = np.random.default_rng(7)
    if a.demo:
        windows = build_demo(a.windows, rng, a.data)
    elif a.mat:
        windows = build_files([(os.path.basename(p), load_signal(p)) for p in a.mat], a.windows, rng)
    else:
        windows = build_files([("synth_sain", synthetic(WINDOW * a.windows, False, rng)),
                               ("synth_defaut", synthetic(WINDOW * a.windows, True, rng))], a.windows, rng)
    if a.dry_run:
        dry_run(windows)
        return

    cfg = json.load(open(a.config, encoding="utf-8-sig"))
    app_key = bytes.fromhex(cfg["app_key"])
    gw = VirtualGateway(cfg["gateway_eui"], cfg["server_host"], cfg["server_port"], cfg["freq_mhz"], cfg["datr"])
    time.sleep(1)                                   # laisse passer le premier PULL_DATA
    sess = otaa_join(gw, cfg, app_key)

    fcnt, cur = 0, None
    try:
        for wid, (label, x, temp) in enumerate(windows):
            if label != cur:
                print(f"\n=== {label} ===")
                cur = label
            frames = encode_window(x, a.machine, wid, temp)
            for fr in frames:
                gw.send_uplink(build_uplink(sess["nwk_skey"], sess["app_skey"], sess["dev_addr"],
                                            fcnt, cfg["fport"], fr))
                fcnt += 1
                time.sleep(cfg["frame_interval_s"])
            print(f"window {wid:4d} | {len(frames)} trames | FCnt={fcnt} | T={temp:.1f}°C")
            time.sleep(cfg["window_interval_s"])
    except KeyboardInterrupt:
        pass
    finally:
        gw.close()


if __name__ == "__main__":
    main()
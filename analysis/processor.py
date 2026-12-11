"""
Couche 4 : application d'analyse temps réel.
ChirpStack (MQTT) -> réassemblage des fenêtres -> indicateurs + FFT -> moteur de règles
-> SQLite (historique, spectres, alarmes) + republication MQTT des résultats.

Usage : python analysis\\processor.py   (broker par défaut : localhost:1883)
"""
import argparse, base64, json, os, sqlite3, sys, time
import numpy as np
import paho.mqtt.client as mqtt

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from payload import FS, decode_frame, Reassembler
from features import analyze, spectrum, envelope_spectrum
from rules import RuleEngine

DB = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "iiot.db")
UP_TOPIC = "application/+/device/+/event/up"


def init_db(path):
    db = sqlite3.connect(path, check_same_thread=False)
    db.executescript("""
    PRAGMA journal_mode=WAL;
    CREATE TABLE IF NOT EXISTS measures(ts REAL, machine_id INT, window_id INT, dev_eui TEXT,
        rms REAL, peak REAL, crest REAL, kurtosis REAL, env_BPFO REAL, env_BPFI REAL, temp_c REAL,
        rssi REAL, snr REAL);
    CREATE TABLE IF NOT EXISTS spectra(ts REAL, machine_id INT, window_id INT, kind TEXT, freqs TEXT, amps TEXT);
    CREATE TABLE IF NOT EXISTS alarms(ts REAL, machine_id INT, metric TEXT, event TEXT, value REAL, severity TEXT);
    CREATE TABLE IF NOT EXISTS state(machine_id INT, metric TEXT, active INT, severity TEXT, ts REAL,
        PRIMARY KEY(machine_id, metric));
    """)
    return db


def reset_db(db):
    """Nouvelle session de supervision : on repart d'une base vide."""
    for t in ("measures", "spectra", "alarms", "state"):
        db.execute(f"DELETE FROM {t}")
    db.commit()


class Processor:
    def __init__(self, db, client):
        self.db, self.client = db, client
        self.re = Reassembler()
        self.engines = {}
        self.last_temp, self.link = {}, {}

    def on_uplink(self, msg):
        up = json.loads(msg)
        if "data" not in up:
            return
        dev = up.get("deviceInfo", {}).get("devEui", "?")
        rx = (up.get("rxInfo") or [{}])[0]
        frame = decode_frame(base64.b64decode(up["data"]))
        mid = frame["machine_id"]
        self.last_temp[mid] = frame["temp_c"]
        self.link[mid] = (dev, rx.get("rssi"), rx.get("snr"))
        win = self.re.push(frame)
        if win is not None:
            self.process_window(mid, frame["window_id"], win)

    def process_window(self, mid, wid, x):
        ts = time.time()
        f = analyze(x, FS)
        f["temp_c"] = self.last_temp[mid]
        eng = self.engines.setdefault(mid, RuleEngine())
        events = eng.evaluate(mid, f)
        dev, rssi, snr = self.link[mid]

        self.db.execute("INSERT INTO measures VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (ts, mid, wid, dev, f["rms"], f["peak"], f["crest"], f["kurtosis"],
                         f["env_BPFO"], f["env_BPFI"], f["temp_c"], rssi, snr))
        for kind, (fr, X) in (("fft", spectrum(x, FS)), ("envelope", envelope_spectrum(x, FS))):
            m = fr <= (3000 if kind == "fft" else 500)
            self.db.execute("INSERT INTO spectra VALUES(?,?,?,?,?,?)",
                            (ts, mid, wid, kind, json.dumps(np.round(fr[m], 2).tolist()),
                             json.dumps(np.round(X[m], 6).tolist())))
        self.db.execute("DELETE FROM spectra WHERE ts < ?", (ts - 600,))   # garde 10 min de spectres
        for r in eng.rules:                                   # état courant du moteur de règles
            self.db.execute("INSERT OR REPLACE INTO state VALUES(?,?,?,?,?)",
                            (mid, r.metric, int(r.active), r.severity, ts))
        for e in events:
            self.db.execute("INSERT INTO alarms VALUES(?,?,?,?,?,?)",
                            (e["ts"], mid, e["metric"], e["event"], e["value"], e["severity"]))
            self.client.publish(f"iiot/machine/{mid}/alarm", json.dumps(e))
        self.db.commit()

        self.client.publish(f"iiot/machine/{mid}/features",
                            json.dumps({"ts": ts, "window_id": wid, **f, "state": eng.state()}))
        flag = " ".join(f"!! {e['event']} {e['metric']}" for e in events)
        print(f"M{mid} win {wid:4d} | RMS={f['rms']:.3f} Crête={f['crest']:.2f} "
              f"Kurt={f['kurtosis']:.2f} BPFO={f['env_BPFO']:.4f} BPFI={f['env_BPFI']:.4f} "
              f"T={f['temp_c']:.1f} {flag}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=1883)
    ap.add_argument("--tls", action="store_true", help="MQTT over TLS (port 8883)")
    ap.add_argument("--keep", action="store_true", help="conserver l'historique précédent")
    a = ap.parse_args()

    db = init_db(DB)
    if not a.keep:
        reset_db(db)
        print("[DB] base remise à zéro (utiliser --keep pour conserver l'historique)")
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="iiot-processor")
    if a.tls:
        client.tls_set()
    proc = Processor(db, client)

    def on_connect(c, u, flags, rc, props=None):
        print(f"[MQTT] connecté ({rc}) -> abonnement {UP_TOPIC}")
        c.subscribe(UP_TOPIC)

    def on_message(c, u, m):
        try:
            proc.on_uplink(m.payload)
        except Exception as e:
            print("[ERR]", e)

    client.on_connect, client.on_message = on_connect, on_message
    client.connect(a.host, a.port, 60)
    print(f"[DB] {os.path.abspath(DB)}")
    client.loop_forever()


if __name__ == "__main__":
    main()
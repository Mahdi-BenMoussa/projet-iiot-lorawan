"""
Format des charges utiles (FRMPayload) LoRaWAN — partagé entre le nœud simulé et l'analyse.

Contrainte EU868 : FRMPayload max 222 octets (DR5). On découpe donc une fenêtre
vibratoire de WINDOW échantillons en paquets de CHUNK échantillons int16.

Trame "chunk" (type 0x01) — 8 + 2*CHUNK octets = 208 octets :
  [0]    type        uint8  = 0x01
  [1]    machine_id  uint8
  [2:4]  window_id   uint16 (big-endian)
  [4]    chunk_idx   uint8
  [5]    n_chunks    uint8
  [6:8]  temp_x10    int16  température (°C x10, simulée)
  [8:]   CHUNK x int16       accélération (g x 1000)
"""
import struct
import numpy as np

FS = 12000          # Hz (CWRU 12k Drive End)
WINDOW = 2048       # échantillons par fenêtre -> résolution FFT = 5.86 Hz
CHUNK = 100         # échantillons par trame
SCALE = 1000.0      # g -> int16
HDR = struct.Struct(">BBHBBh")
TYPE_CHUNK = 0x01


def encode_window(x, machine_id, window_id, temp_c):
    """Découpe une fenêtre (np.array float, en g) en liste de payloads bytes."""
    q = np.clip(np.round(np.asarray(x) * SCALE), -32768, 32767).astype(">i2")
    n = int(np.ceil(len(q) / CHUNK))
    frames = []
    for i in range(n):
        part = q[i * CHUNK:(i + 1) * CHUNK]
        hdr = HDR.pack(TYPE_CHUNK, machine_id, window_id & 0xFFFF, i, n, int(round(temp_c * 10)))
        frames.append(hdr + part.tobytes())
    return frames


def decode_frame(b):
    """Retourne un dict à partir d'un payload bytes."""
    t, mid, wid, idx, n, temp = HDR.unpack(b[:HDR.size])
    samples = np.frombuffer(b[HDR.size:], dtype=">i2").astype(float) / SCALE
    return {"type": t, "machine_id": mid, "window_id": wid, "chunk_idx": idx,
            "n_chunks": n, "temp_c": temp / 10.0, "samples": samples}


class Reassembler:
    """Reconstruit les fenêtres complètes à partir des chunks reçus (ordre quelconque)."""

    def __init__(self):
        self.buf = {}   # (machine_id, window_id) -> {idx: samples}

    def push(self, frame):
        key = (frame["machine_id"], frame["window_id"])
        parts = self.buf.setdefault(key, {})
        parts[frame["chunk_idx"]] = frame["samples"]
        if len(parts) == frame["n_chunks"]:
            del self.buf[key]
            return np.concatenate([parts[i] for i in range(frame["n_chunks"])])
        return None

"""
Pile LoRaWAN 1.0.3 minimale côté nœud (classe A, OTAA, uplinks non confirmés).
Sécurité : AES-128 (chiffrement FRMPayload, dérivation des clés de session)
           AES-CMAC (MIC : intégrité + authentification).
Réf. : LoRaWAN 1.0.3 Specification, §4.3.3 (chiffrement), §4.4 (MIC), §6.2 (OTAA).
"""
import struct
from Crypto.Cipher import AES
from Crypto.Hash import CMAC

MTYPE_JOIN_REQUEST = 0x00
MTYPE_JOIN_ACCEPT = 0x20
MTYPE_UNCONF_UP = 0x40


def eui_le(hex_str):
    """EUI/clé écrite MSB-first (comme dans ChirpStack) -> octets little-endian sur l'air."""
    return bytes.fromhex(hex_str)[::-1]


def aes_ecb_encrypt(key, data):
    return AES.new(key, AES.MODE_ECB).encrypt(data)


def cmac4(key, data):
    c = CMAC.new(key, ciphermod=AES)
    c.update(data)
    return c.digest()[:4]


# ---------------- OTAA ----------------
def build_join_request(app_key, join_eui_hex, dev_eui_hex, dev_nonce):
    msg = bytes([MTYPE_JOIN_REQUEST]) + eui_le(join_eui_hex) + eui_le(dev_eui_hex) + struct.pack("<H", dev_nonce)
    return msg + cmac4(app_key, msg)


def parse_join_accept(app_key, phy, dev_nonce):
    """Déchiffre le Join-Accept, vérifie le MIC, dérive NwkSKey/AppSKey."""
    if phy[0] != MTYPE_JOIN_ACCEPT:
        raise ValueError("pas un Join-Accept")
    # Le serveur "déchiffre" pour chiffrer -> le nœud chiffre pour déchiffrer (spec §6.2.5)
    dec = aes_ecb_encrypt(app_key, phy[1:])
    body, mic = dec[:-4], dec[-4:]
    if cmac4(app_key, phy[:1] + body) != mic:
        raise ValueError("MIC du Join-Accept invalide (AppKey incorrecte ?)")
    app_nonce, net_id = body[0:3], body[3:6]
    dev_addr = struct.unpack("<I", body[6:10])[0]
    dn = struct.pack("<H", dev_nonce)
    pad = lambda b: b + bytes(16 - len(b))
    nwk_skey = aes_ecb_encrypt(app_key, pad(b"\x01" + app_nonce + net_id + dn))
    app_skey = aes_ecb_encrypt(app_key, pad(b"\x02" + app_nonce + net_id + dn))
    return {"dev_addr": dev_addr, "nwk_skey": nwk_skey, "app_skey": app_skey,
            "dl_settings": body[10], "rx_delay": body[11]}


# ---------------- Données ----------------
def encrypt_frm_payload(key, dev_addr, fcnt, payload, direction=0):
    out = bytearray()
    for i in range((len(payload) + 15) // 16):
        a = b"\x01" + bytes(4) + bytes([direction]) + struct.pack("<II", dev_addr, fcnt) + b"\x00" + bytes([i + 1])
        s = aes_ecb_encrypt(key, a)
        blk = payload[i * 16:(i + 1) * 16]
        out += bytes(x ^ y for x, y in zip(blk, s))
    return bytes(out)


def build_uplink(nwk_skey, app_skey, dev_addr, fcnt, fport, payload):
    enc = encrypt_frm_payload(app_skey, dev_addr, fcnt, payload)
    msg = bytes([MTYPE_UNCONF_UP]) + struct.pack("<I", dev_addr) + b"\x00" + struct.pack("<H", fcnt & 0xFFFF) \
        + bytes([fport]) + enc
    b0 = b"\x49" + bytes(4) + b"\x00" + struct.pack("<II", dev_addr, fcnt) + b"\x00" + bytes([len(msg)])
    return msg + cmac4(nwk_skey, b0 + msg)

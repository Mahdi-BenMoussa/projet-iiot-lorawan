"""
Passerelle LoRaWAN virtuelle — protocole Semtech UDP Packet Forwarder (GWMP v2).
Vers ChirpStack Gateway Bridge (UDP 1700) :
  PUSH_DATA (0x00) -> rxpk (trames montantes)      <- PUSH_ACK (0x01)
  PULL_DATA (0x02) -> keep-alive / voie descendante <- PULL_ACK (0x04)
  <- PULL_RESP (0x03) txpk (trame descendante)       -> TX_ACK (0x05)
"""
import base64, json, os, queue, socket, struct, threading, time

PROTO_VER = 2


class VirtualGateway:
    def __init__(self, gw_eui_hex, host, port, freq=868.1, datr="SF7BW125"):
        self.eui = bytes.fromhex(gw_eui_hex)
        self.addr = (host, port)
        self.freq, self.datr = freq, datr
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.settimeout(0.5)
        self.downlinks = queue.Queue()
        self.t0 = time.monotonic()
        self.running = True
        threading.Thread(target=self._rx_loop, daemon=True).start()
        threading.Thread(target=self._keepalive, daemon=True).start()

    def _token(self):
        return os.urandom(2)

    def _tmst(self):
        return int((time.monotonic() - self.t0) * 1e6) & 0xFFFFFFFF

    def _keepalive(self):
        while self.running:
            self.sock.sendto(bytes([PROTO_VER]) + self._token() + b"\x02" + self.eui, self.addr)
            time.sleep(5)

    def _rx_loop(self):
        while self.running:
            try:
                data, _ = self.sock.recvfrom(4096)
            except (socket.timeout, ConnectionResetError, OSError):
                continue
            if len(data) < 4:
                continue
            ident = data[3]
            if ident == 0x03:                       # PULL_RESP -> downlink
                txpk = json.loads(data[4:].decode())["txpk"]
                self.downlinks.put(base64.b64decode(txpk["data"]))
                ack = bytes([PROTO_VER]) + data[1:3] + b"\x05" + self.eui \
                    + json.dumps({"txpk_ack": {"error": "NONE"}}).encode()
                self.sock.sendto(ack, self.addr)

    def send_uplink(self, phy_payload, rssi=-65, lsnr=9.0):
        rxpk = {"tmst": self._tmst(), "chan": 0, "rfch": 0, "freq": self.freq, "stat": 1,
                "modu": "LORA", "datr": self.datr, "codr": "4/5", "rssi": rssi, "lsnr": lsnr,
                "size": len(phy_payload), "data": base64.b64encode(phy_payload).decode()}
        pkt = bytes([PROTO_VER]) + self._token() + b"\x00" + self.eui + json.dumps({"rxpk": [rxpk]}).encode()
        self.sock.sendto(pkt, self.addr)

    def wait_downlink(self, timeout):
        try:
            return self.downlinks.get(timeout=timeout)
        except queue.Empty:
            return None

    def close(self):
        self.running = False

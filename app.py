# Bridge Aligner для Ubiquiti airMAX (airOS 8): LiteBeam 5AC, Lite AP GPS и похожие.
# Запуск: python app.py   (демо без оборудования: python app.py --demo)
# Только стандартная библиотека Python 3.8+, ничего ставить не нужно.

import json, math, os, random, socket, ssl, struct, sys, threading, time, webbrowser
import http.cookiejar, urllib.error, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = 8080
for _a in sys.argv:
    if _a.startswith("--port="):
        PORT = int(_a.split("=", 1)[1])
HERE = os.path.dirname(os.path.abspath(__file__))
DEMO = "--demo" in sys.argv

CTX = ssl.create_default_context()
CTX.check_hostname = False
CTX.verify_mode = ssl.CERT_NONE   # у радио самоподписанный сертификат


# ---------- Поиск устройств Ubiquiti (протокол discovery, UDP 10001) ----------

def _broadcasts():
    out = {"255.255.255.255"}
    try:
        for ip in socket.gethostbyname_ex(socket.gethostname())[2]:
            if not ip.startswith("127."):
                a = ip.split(".")
                out.add(".".join(a[:3] + ["255"]))
    except Exception:
        pass
    return out


def _parse_discovery(data, addr):
    if len(data) < 4 or data[0] != 1:
        return None
    dev = {"ip": addr[0]}
    i, end = 4, min(len(data), 4 + struct.unpack(">H", data[2:4])[0])
    while i + 3 <= end:
        t = data[i]
        ln = struct.unpack(">H", data[i + 1:i + 3])[0]
        v = data[i + 3:i + 3 + ln]
        i += 3 + ln
        txt = lambda: v.decode("utf-8", "ignore").strip("\x00 ")
        if t == 0x01 and ln == 6:
            dev["mac"] = ":".join("%02X" % b for b in v)
        elif t == 0x02 and ln == 10:
            dev.setdefault("mac", ":".join("%02X" % b for b in v[:6]))
        elif t == 0x03:
            dev["firmware"] = txt()
        elif t == 0x0B:
            dev["hostname"] = txt()
        elif t == 0x0C:
            dev["model"] = txt()
        elif t == 0x0D:
            dev["essid"] = txt()
        elif t == 0x14:
            dev["model_full"] = txt()
    return dev


def discover(seconds=3.0):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    s.settimeout(0.3)
    try:
        s.bind(("", 0))
    except Exception:
        pass
    for b in _broadcasts():
        for _ in range(2):
            try:
                s.sendto(b"\x01\x00\x00\x00", (b, 10001))
            except Exception:
                pass
    found, t0 = {}, time.time()
    while time.time() - t0 < seconds:
        try:
            data, addr = s.recvfrom(2048)
        except socket.timeout:
            continue
        except Exception:
            break
        d = _parse_discovery(data, addr)
        if d:
            found[d["ip"]] = d
    s.close()
    return sorted(found.values(), key=lambda d: tuple(int(x) for x in d["ip"].split(".")))


def scan_subnet(prefix):
    """Запасной поиск: у кого в подсети открыт порт 443."""
    def probe(ip):
        try:
            with socket.create_connection((ip, 443), timeout=0.4):
                return ip
        except Exception:
            return None
    with ThreadPoolExecutor(64) as ex:
        ips = [r for r in ex.map(probe, ["%s.%d" % (prefix, n) for n in range(1, 255)]) if r]
    return [{"ip": ip, "model": "?"} for ip in ips]


# ---------- Работа с airOS 8 ----------

class AirOS:
    def __init__(self, ip, user, pw):
        self.ip, self.user, self.pw = ip, user, pw
        self.jar = http.cookiejar.CookieJar()
        self.op = urllib.request.build_opener(
            urllib.request.HTTPSHandler(context=CTX),
            urllib.request.HTTPCookieProcessor(self.jar))
        self.csrf = None
        self.lock = threading.Lock()

    def login(self):
        body = urllib.parse.urlencode({"username": self.user, "password": self.pw}).encode()
        req = urllib.request.Request("https://%s/api/auth" % self.ip, data=body,
                                     headers={"Content-Type": "application/x-www-form-urlencoded"})
        with self.op.open(req, timeout=6) as r:
            self.csrf = r.headers.get("X-CSRF-ID")
            r.read()
        return True

    def status(self):
        with self.lock:
            for attempt in (1, 2):
                if attempt == 2 or (self.csrf is None and not list(self.jar)):
                    self.login()
                req = urllib.request.Request("https://%s/status.cgi" % self.ip)
                if self.csrf:
                    req.add_header("X-CSRF-ID", self.csrf)
                try:
                    with self.op.open(req, timeout=5) as r:
                        txt = r.read().decode("utf-8", "ignore")
                    return json.loads(txt)
                except (urllib.error.HTTPError, json.JSONDecodeError):
                    if attempt == 2:
                        raise


def _dbm(v, nf):
    if v is None:
        return None
    try:
        v = float(v)
    except Exception:
        return None
    if v == 0:
        return None
    if v > 0 and nf is not None:     # chainrssi у airOS в RSSI, переводим в dBm
        v = v + float(nf)
    return round(v)


def _chains(lst, nf):
    out = [_dbm(x, nf) for x in (lst or [])]
    return [c for c in out if c is not None][:2]


def _mbps(v):
    try:
        v = float(v)
    except Exception:
        return None
    return round(v / 1000.0) if v > 5000 else round(v)


def normalize(ip, st):
    host = st.get("host", {}) or {}
    w = st.get("wireless", {}) or {}
    mode = str(w.get("mode", ""))
    is_ap = mode.startswith("ap")
    links = []
    for s in w.get("sta", []) or []:
        rem = s.get("remote", {}) or {}
        am = s.get("airmax", {}) or {}
        nf = s.get("noisefloor", w.get("noisef"))
        rnf = rem.get("noisefloor", nf)
        links.append({
            "mac": s.get("mac"),
            "ip": s.get("lastip"),
            "name": rem.get("hostname") or s.get("name") or s.get("lastip") or s.get("mac"),
            "signal": _dbm(s.get("signal"), nf),
            "chains": _chains(s.get("chainrssi"), nf),
            "remote_signal": _dbm(rem.get("signal"), rnf),
            "remote_chains": _chains(rem.get("chainrssi"), rnf),
            "noise": _dbm(nf, None),
            "distance_m": s.get("distance") or w.get("distance"),
            "dl_mbps": _mbps(am.get("dl_capacity")),
            "ul_mbps": _mbps(am.get("ul_capacity")),
            "tx_rate": s.get("tx_rate") or s.get("txrate"),
            "rx_rate": s.get("rx_rate") or s.get("rxrate"),
            "ccq": s.get("ccq"),
        })
    return {
        "ip": ip,
        "name": host.get("hostname") or ip,
        "model": host.get("devmodel") or host.get("model"),
        "fw": host.get("fwversion"),
        "role": "ap" if is_ap else "station",
        "mode": mode,
        "essid": w.get("essid"),
        "freq": w.get("frequency"),
        "width": w.get("chanbw") or w.get("chwidth"),
        "txpower": w.get("txpower"),
        "links": links,
        "t": time.time(),
    }


# ---------- Демо: 2 сектора и 11 столбов ----------

class Demo:
    def __init__(self):
        random.seed(7)
        self.devs = [{"ip": "192.168.1.20", "hostname": "Sector-North", "model": "LAP-GPS", "mac": "24:5A:4C:00:00:20"},
                     {"ip": "192.168.1.21", "hostname": "Sector-South", "model": "LAP-GPS", "mac": "24:5A:4C:00:00:21"}]
        self.st = {}
        for n in range(1, 12):
            ip = "192.168.1.%d" % (30 + n)
            ap = "192.168.1.20" if n <= 6 else "192.168.1.21"
            self.devs.append({"ip": ip, "hostname": "Pole-%02d" % n, "model": "LBE-5AC-Gen2",
                              "mac": "24:5A:4C:00:01:%02d" % n})
            # смещение антенны от идеала в градусах (горизонт, вертикаль)
            self.st[ip] = {"ap": ap, "name": "Pole-%02d" % n, "dist": 70 + n * 32,
                           "off": [random.uniform(-9, 9), random.uniform(-5, 5)], "t": time.time()}
        self.st["192.168.1.41"]["off"] = [14, 6]   # один заметно кривой

    def _sig(self, s):
        # медленный дрейф, как будто антенну крутят
        dt = time.time() - s["t"]
        s["t"] = time.time()
        for k in (0, 1):
            s["off"][k] += random.uniform(-0.25, 0.25) * dt * 2
        loss = 20 * math.log10(s["dist"] / 50.0)
        miss = 0.18 * s["off"][0] ** 2 + 0.35 * s["off"][1] ** 2
        base = -42 - loss - min(miss, 30)
        return base + random.uniform(-1, 1), base + random.uniform(-1.5, 1.5)

    def status(self, ip):
        if ip in self.st:
            s = self.st[ip]
            a, b = self._sig(s)
            ap = next(d for d in self.devs if d["ip"] == s["ap"])
            return {"ip": ip, "name": s["name"], "model": "LBE-5AC-Gen2", "fw": "8.7.x (демо)", "role": "station",
                    "mode": "sta-ptmp", "essid": "PARK-5G", "freq": 5745, "width": 40, "txpower": 20,
                    "links": [self._link(ap["hostname"], s["ap"], b, a, s["dist"], ip)], "t": time.time()}
        links = []
        for sip, s in self.st.items():
            if s["ap"] == ip:
                a, b = self._sig(s)
                links.append(self._link(s["name"], sip, a, b, s["dist"], sip))
        d = next(d for d in self.devs if d["ip"] == ip)
        return {"ip": ip, "name": d["hostname"], "model": "LAP-GPS", "fw": "8.7.x (демо)", "role": "ap",
                "mode": "ap-ptmp", "essid": "PARK-5G", "freq": 5745 if ip.endswith("20") else 5180,
                "width": 40, "txpower": 24, "links": links, "t": time.time()}

    def _link(self, name, ip, sig, rsig, dist, seed):
        r = random.Random(seed)
        c = lambda v: [round(v + r.uniform(-2, 3)), round(v + r.uniform(-3, 2))]
        cap = max(8, int(310 + (sig + 60) * 9))
        return {"mac": "", "ip": ip, "name": name, "signal": round(sig), "chains": c(sig),
                "remote_signal": round(rsig), "remote_chains": c(rsig), "noise": -95,
                "distance_m": dist, "dl_mbps": cap, "ul_mbps": int(cap * 0.85),
                "tx_rate": None, "rx_rate": None, "ccq": None}


demo = Demo() if DEMO else None
sessions = {}
creds = {"user": "", "pw": ""}


# ---------- HTTP сервер ----------

class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, obj, ctype="application/json"):
        body = obj if isinstance(obj, bytes) else json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype + "; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _body(self):
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n) or b"{}")

    def do_GET(self):
        u = urllib.parse.urlparse(self.path)
        q = dict(urllib.parse.parse_qsl(u.query))
        if u.path in ("/", "/index.html"):
            with open(os.path.join(HERE, "index.html"), "rb") as f:
                return self._send(200, f.read(), "text/html")
        if u.path == "/api/info":
            return self._send(200, {"demo": DEMO, "lan": lan_urls(), "logged": sorted(sessions)})
        if u.path == "/api/discover":
            if DEMO:
                return self._send(200, {"devices": demo.devs})
            devs = discover()
            if not devs and q.get("prefix"):
                devs = scan_subnet(q["prefix"])
            return self._send(200, {"devices": devs})
        if u.path == "/api/status":
            ip = q.get("ip", "")
            try:
                if DEMO:
                    return self._send(200, demo.status(ip))
                if ip not in sessions:
                    return self._send(401, {"error": "Сначала войди на это устройство"})
                return self._send(200, normalize(ip, sessions[ip].status()))
            except Exception as e:
                return self._send(502, {"error": "Нет ответа от %s: %s" % (ip, e)})
        self._send(404, {"error": "not found"})

    def do_POST(self):
        u = urllib.parse.urlparse(self.path)
        if u.path == "/api/login":
            b = self._body()
            ips, user, pw = b.get("ips", []), b.get("user", ""), b.get("pw", "")
            res = {}
            if DEMO:
                return self._send(200, {"result": {ip: "ok" for ip in ips}})

            def one(ip):
                try:
                    c = AirOS(ip, user, pw)
                    c.login()
                    normalize(ip, c.status())
                    sessions[ip] = c
                    return ip, "ok"
                except Exception as e:
                    return ip, "ошибка: %s" % e
            with ThreadPoolExecutor(12) as ex:
                for ip, r in ex.map(one, ips):
                    res[ip] = r
            return self._send(200, {"result": res})
        self._send(404, {"error": "not found"})


def lan_urls():
    out = []
    try:
        for ip in socket.gethostbyname_ex(socket.gethostname())[2]:
            if not ip.startswith("127."):
                out.append("http://%s:%d" % (ip, PORT))
    except Exception:
        pass
    return out


def main():
    global PORT
    srv = None
    for p in [PORT] + list(range(8081, 8100)):
        try:
            srv = ThreadingHTTPServer(("0.0.0.0", p), H)
            PORT = p
            break
        except OSError:
            continue
    if srv is None:
        print("Не нашёл свободный порт 8080-8099. Запусти с --port=9000")
        return
    url = "http://localhost:%d" % PORT
    print("Bridge Aligner запущен" + (" в ДЕМО-режиме" if DEMO else ""))
    print("На этом компьютере: " + url)
    for u in lan_urls():
        print("С телефона в той же сети: " + u)
    print("Закрыть: Ctrl+C или закрыть это окно.")
    if "--no-browser" not in sys.argv:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()

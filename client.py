"""
client.py - Local sing-box SOCKS5 Bridge for Railway VLESS + WebSocket Server.
Exposes 127.0.0.1:1080 (TCP + UDP Associate) for Growtopia, Lucifer Bot, and Browsers.
"""
import os
import sys
import json
import time
import ssl
import socket
import struct
import argparse
import urllib.parse
import subprocess
from typing import Dict, Any, Optional, Tuple

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
SINGBOX_BIN = os.path.join(BASE_DIR, "sing-box.exe")
CONFIG_TXT = os.path.join(BASE_DIR, "config.txt")
CLIENT_JSON = os.path.join(BASE_DIR, "client_singbox.json")


def parse_vless_uri(uri: str) -> Dict[str, Any]:
    uri = uri.strip()
    rest = uri[len("vless://"):]
    if "#" in rest:
        rest, _ = rest.rsplit("#", 1)
    if "?" in rest:
        rest, qs = rest.split("?", 1)
        params = dict(urllib.parse.parse_qsl(qs))
    else:
        params = {}
    uuid_val, hostport = rest.split("@", 1)
    host, port_s = hostport.rsplit(":", 1)
    raw_path = urllib.parse.unquote(params.get("path", "/ws"))
    path_only = raw_path.split("?", 1)[0] or "/ws"
    return {
        "domain": host.strip(),
        "server_port": int(port_s),
        "uuid": uuid_val.strip(),
        "path": path_only,
        "host": params.get("host", host).strip(),
        "sni": params.get("sni", host).strip(),
        "tls": params.get("security", "tls").lower() == "tls",
        "fp": params.get("fp", "chrome"),
    }


def load_config_txt() -> Dict[str, Any]:
    cfg: Dict[str, Any] = {
        "domain": "",
        "server_port": 443,
        "uuid": "",
        "path": "/ws",
        "local_port": 1080,
        "tls": True,
        "fp": "chrome",
    }
    if not os.path.isfile(CONFIG_TXT):
        return cfg

    with open(CONFIG_TXT, "r", encoding="utf-8", errors="ignore") as f:
        for raw_line in f:
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            if line.startswith("vless://"):
                parsed = parse_vless_uri(line)
                cfg.update(parsed)
                continue
            if "=" in line:
                k, v = line.split("=", 1)
                k = k.strip().lower()
                v = v.strip()
                if not v:
                    continue
                if k == "vless_uri" and v.startswith("vless://"):
                    cfg.update(parse_vless_uri(v))
                elif k in ("domain", "server", "host"):
                    v = v.replace("https://", "").replace("http://", "").strip("/")
                    cfg["domain"] = v
                elif k == "uuid":
                    cfg["uuid"] = v
                elif k in ("path", "ws_path"):
                    cfg["path"] = v if v.startswith("/") else "/" + v
                elif k == "local_port":
                    cfg["local_port"] = int(v)
                elif k == "server_port":
                    cfg["server_port"] = int(v)
    return cfg


def build_client_config(cfg: Dict[str, Any]) -> str:
    domain = cfg["domain"]
    outbound: Dict[str, Any] = {
        "type": "vless",
        "tag": "vless-out",
        "server": domain,
        "server_port": int(cfg.get("server_port", 443)),
        "uuid": cfg["uuid"],
        "transport": {
            "type": "ws",
            "path": cfg.get("path", "/ws"),
            "headers": {
                "Host": cfg.get("host") or domain
            },
            "max_early_data": 2048,
            "early_data_header_name": "Sec-WebSocket-Protocol"
        }
    }
    if cfg.get("tls", True):
        outbound["tls"] = {
            "enabled": True,
            "server_name": cfg.get("sni") or domain,
            "utls": {
                "enabled": True,
                "fingerprint": cfg.get("fp", "chrome")
            }
        }

    sb_cfg = {
        "log": {
            "level": "warn",
            "timestamp": True
        },
        "inbounds": [
            {
                "type": "socks",
                "tag": "socks-in",
                "listen": "127.0.0.1",
                "listen_port": int(cfg.get("local_port", 1080))
            }
        ],
        "outbounds": [
            outbound,
            {
                "type": "direct",
                "tag": "direct"
            }
        ],
        "route": {
            "final": "vless-out"
        }
    }
    with open(CLIENT_JSON, "w", encoding="utf-8") as f:
        json.dump(sb_cfg, f, indent=2)
    return CLIENT_JSON


def socks5_connect(local_port: int, target_host: str, target_port: int, timeout: float = 8.0) -> socket.socket:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(timeout)
    s.connect(("127.0.0.1", local_port))
    s.sendall(b"\x05\x01\x00")
    if s.recv(2) != b"\x05\x00":
        s.close()
        raise RuntimeError("SOCKS5 auth failed")

    host_b = target_host.encode("utf-8")
    s.sendall(b"\x05\x01\x00\x03" + bytes([len(host_b)]) + host_b + struct.pack("!H", target_port))
    head = s.recv(4)
    if len(head) < 4 or head[1] != 0:
        s.close()
        raise RuntimeError(f"SOCKS5 connect rejected: {head!r}")
    atyp = head[3]
    if atyp == 1:
        s.recv(6)
    elif atyp == 3:
        dlen = s.recv(1)[0]
        s.recv(dlen + 2)
    elif atyp == 4:
        s.recv(18)
    return s


def socks5_http_get(local_port: int, host: str, port: int, path: str, use_tls: bool = True, headers: Optional[Dict[str, str]] = None, timeout: float = 8.0) -> Tuple[int, str]:
    sock = socks5_connect(local_port, host, port, timeout=timeout)
    try:
        if use_tls:
            ctx = ssl.create_default_context()
            sock = ctx.wrap_socket(sock, server_hostname=host)
        hdrs = {"Host": host, "User-Agent": "curl/8.0", "Connection": "close"}
        if headers:
            hdrs.update(headers)
        req = f"GET {path} HTTP/1.1\r\n" + "".join(f"{k}: {v}\r\n" for k, v in hdrs.items()) + "\r\n"
        sock.sendall(req.encode("utf-8"))
        chunks = []
        while True:
            data = sock.recv(4096)
            if not data:
                break
            chunks.append(data)
        raw = b"".join(chunks).decode("utf-8", errors="ignore")
        header_part, _, body = raw.partition("\r\n\r\n")
        status_line = header_part.splitlines()[0] if header_part else ""
        parts = status_line.split()
        status_code = int(parts[1]) if len(parts) >= 2 and parts[1].isdigit() else 0
        return status_code, body
    finally:
        try:
            sock.close()
        except Exception:
            pass


def test_udp_via_socks5(local_port: int, timeout: float = 6.0) -> Tuple[bool, int]:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(timeout)
    try:
        s.connect(("127.0.0.1", local_port))
        s.sendall(b"\x05\x01\x00")
        if s.recv(2) != b"\x05\x00":
            return False, 0
        s.sendall(b"\x05\x03\x00\x01\x00\x00\x00\x00\x00\x00")
        resp = s.recv(10)
        if len(resp) < 10 or resp[1] != 0:
            return False, 0
        relay_ip = socket.inet_ntoa(resp[4:8])
        if relay_ip == "0.0.0.0":
            relay_ip = "127.0.0.1"
        relay_port = struct.unpack("!H", resp[8:10])[0]

        dns_query = b"\x12\x34\x01\x00\x00\x01\x00\x00\x00\x00\x00\x00\x06google\x03com\x00\x00\x01\x00\x01"
        pkt = b"\x00\x00\x00\x01" + socket.inet_aton("1.1.1.1") + struct.pack("!H", 53) + dns_query
        u = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        u.settimeout(timeout)
        t0 = time.monotonic()
        u.sendto(pkt, (relay_ip, relay_port))
        data, _ = u.recvfrom(4096)
        lat = int((time.monotonic() - t0) * 1000)
        u.close()
        return (len(data) > 12 and data[10:12] == b"\x12\x34"), lat
    except Exception:
        return False, 0
    finally:
        s.close()


def probe_tunnel(local_port: int):
    print(f"[*] Menguji koneksi TCP & Exit IP via SOCKS5 127.0.0.1:{local_port}...")
    ip_info: Dict[str, Any] = {}
    lat_ms = 0
    try:
        t0 = time.monotonic()
        st, body = socks5_http_get(local_port, "ipwho.is", 443, "/", use_tls=True, timeout=8.0)
        lat_ms = int((time.monotonic() - t0) * 1000)
        if st == 200 and "{" in body:
            ip_info = json.loads(body[body.index("{"):body.rindex("}") + 1])
    except Exception as e:
        print(f"[!] Probe ipwho.is gagal ({e}), mencoba fallback ip-api...")
        try:
            t0 = time.monotonic()
            st, body = socks5_http_get(local_port, "ip-api.com", 80, "/json", use_tls=False, timeout=8.0)
            lat_ms = int((time.monotonic() - t0) * 1000)
            if st == 200 and "{" in body:
                d = json.loads(body[body.index("{"):body.rindex("}") + 1])
                ip_info = {
                    "ip": d.get("query", "?"),
                    "country_code": d.get("countryCode", "?"),
                    "city": d.get("city", "?"),
                    "connection": {"isp": d.get("isp", "?")},
                    "timezone": {"id": d.get("timezone", "?")},
                }
        except Exception as e2:
            print(f"[!] Probe TCP gagal: {e2}")

    print(f"[*] Menguji UDP-over-WebSocket (DNS Query 1.1.1.1:53)...")
    udp_ok, udp_lat = test_udp_via_socks5(local_port, timeout=6.0)

    print(f"[*] Menguji Growtopia AWS WAF (login.growtopiagame.com)...")
    waf_status = 0
    try:
        waf_status, _ = socks5_http_get(
            local_port,
            "login.growtopiagame.com",
            443,
            "/player/login/dashboard",
            use_tls=True,
            headers={"User-Agent": "Ubi/Growtopia"},
            timeout=8.0,
        )
    except Exception:
        waf_status = 0

    print("-" * 68)
    if ip_info.get("ip"):
        conn_obj = ip_info.get("connection") or {}
        tz_obj = ip_info.get("timezone") or {}
        isp = conn_obj.get("isp") or conn_obj.get("org") or "Unknown"
        tz = tz_obj.get("id") if isinstance(tz_obj, dict) else str(tz_obj)
        print("  STATUS KONEKSI     : AKTIF & TERHUBUNG")
        print(f"  Exit IP Address    : {ip_info.get('ip')}")
        print(f"  Lokasi / Negara    : {ip_info.get('country_code', '?')} ({ip_info.get('city', '?')})")
        print(f"  Provider / ISP     : {isp}")
        print(f"  Timezone           : {tz}")
        print(f"  Latency TCP        : {lat_ms} ms")
    else:
        print("  STATUS KONEKSI     : GAGAL PROBE TCP (Cek domain/UUID/status Railway)")

    print(f"  UDP Associate      : {'SUPPORTED (' + str(udp_lat) + ' ms)' if udp_ok else 'GAGAL / TIDAK MERESPON'}")
    if waf_status in (200, 302):
        waf_text = f"ALLOWED (HTTP {waf_status})"
    elif waf_status == 403:
        waf_text = "BLOCKED BY AWS WAF (HTTP 403 - IP Datacenter)"
    else:
        waf_text = f"NO RESPONSE / HTTP {waf_status}"
    print(f"  Growtopia AWS WAF  : {waf_text}")
    print("-" * 68)
    print("  SOCKS5 Bridge Siap Pakai:")
    print(f"    Protocol : SOCKS5 (TCP + UDP)")
    print(f"    Host     : 127.0.0.1")
    print(f"    Port     : {local_port}")
    print("-" * 68)
    print("  Tekan Ctrl + C untuk berhenti.")


def main():
    parser = argparse.ArgumentParser(description="Railway VLESS+WS -> Local SOCKS5 Bridge (sing-box)")
    parser.add_argument("--uri", type=str, default="", help="Full vless:// URI")
    parser.add_argument("--domain", type=str, default="", help="Railway public domain")
    parser.add_argument("--uuid", type=str, default="", help="VLESS UUID")
    parser.add_argument("--path", type=str, default="", help="WebSocket path (default: /ws)")
    parser.add_argument("--port", type=int, default=0, help="Local SOCKS5 port (default: 1080)")
    parser.add_argument("--server-port", type=int, default=0, help="Remote port (default: 443)")
    parser.add_argument("--no-tls", action="store_true", help="Disable TLS (only for local testing)")
    args = parser.parse_args()

    if not os.path.isfile(SINGBOX_BIN):
        print(f"[ERROR] sing-box.exe tidak ditemukan di: {SINGBOX_BIN}")
        sys.exit(1)

    cfg = load_config_txt()
    if args.uri:
        cfg.update(parse_vless_uri(args.uri))
    if args.domain:
        cfg["domain"] = args.domain.replace("https://", "").replace("http://", "").strip("/")
    if args.uuid:
        cfg["uuid"] = args.uuid.strip()
    if args.path:
        cfg["path"] = args.path if args.path.startswith("/") else "/" + args.path
    if args.port:
        cfg["local_port"] = args.port
    if args.server_port:
        cfg["server_port"] = args.server_port
    if args.no_tls:
        cfg["tls"] = False

    if not cfg.get("domain") or "YOUR-RAILWAY" in cfg.get("domain", "") or not cfg.get("uuid") or "YOUR-UUID" in cfg.get("uuid", ""):
        print("=" * 68)
        print("  [!] Konfigurasi belum diisi!")
        print(f"  Buka file: {CONFIG_TXT}")
        print("  Lalu isi domain Railway & UUID Anda (atau tempel vless:// link).")
        print("=" * 68)
        sys.exit(1)

    build_client_config(cfg)
    chk = subprocess.run([SINGBOX_BIN, "check", "-c", CLIENT_JSON], capture_output=True, text=True)
    if chk.returncode != 0:
        print("[ERROR] Config sing-box tidak valid:", chk.stderr)
        sys.exit(1)

    print(f"[*] Menjalankan sing-box -> {cfg['domain']}:{cfg['server_port']} (WS: {cfg['path']})")
    proc = subprocess.Popen(
        [SINGBOX_BIN, "run", "-c", CLIENT_JSON],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        encoding="utf-8",
        errors="ignore",
    )
    time.sleep(1.0)
    if proc.poll() is not None:
        err = proc.stderr.read() if proc.stderr else ""
        print(f"[ERROR] sing-box berhenti tiba-tiba:\n{err}")
        sys.exit(1)

    try:
        probe_tunnel(int(cfg.get("local_port", 1080)))
        while proc.poll() is None:
            time.sleep(1.0)
    except KeyboardInterrupt:
        print("\n[*] Menghentikan sing-box...")
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except Exception:
            proc.kill()


if __name__ == "__main__":
    main()

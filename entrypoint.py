"""
entrypoint.py - Railway container entrypoint for sing-box VLESS + WebSocket server behind Nginx.
- Nginx listens on 0.0.0.0:$PORT:
    * Serves 200 OK on / and /health for Railway healthchecks.
    * Proxies WebSocket traffic on $WS_PATH to internal sing-box (127.0.0.1:10086).
- sing-box handles VLESS + WS (TCP + UDP-over-WS encapsulated outbound direct).
"""
import os
import sys
import json
import uuid
import urllib.parse
import subprocess

INTERNAL_SB_PORT = 10086


def resolve_uuid() -> tuple[str, bool]:
    """Use env UUID if provided, otherwise generate a stable deterministic UUID."""
    env_uuid = os.environ.get("UUID", "").strip()
    if env_uuid:
        return env_uuid, False
    seed = os.environ.get("RAILWAY_SERVICE_ID") or os.environ.get("RAILWAY_PROJECT_ID") or "railway-vless-singbox-default"
    generated = str(uuid.uuid5(uuid.NAMESPACE_DNS, f"vless-ws:{seed}"))
    return generated, True


def write_singbox_config(user_uuid: str, ws_path: str, path: str = "/app/server_config.json"):
    cfg = {
        "log": {
            "level": os.environ.get("LOG_LEVEL", "warn"),
            "timestamp": True
        },
        "inbounds": [
            {
                "type": "vless",
                "tag": "vless-in",
                "listen": "127.0.0.1",
                "listen_port": INTERNAL_SB_PORT,
                "users": [
                    {
                        "uuid": user_uuid
                    }
                ],
                "transport": {
                    "type": "ws",
                    "path": ws_path,
                    "max_early_data": 2048,
                    "early_data_header_name": "Sec-WebSocket-Protocol"
                }
            }
        ],
        "outbounds": [
            {
                "type": "direct",
                "tag": "direct"
            }
        ],
        "route": {
            "final": "direct"
        }
    }
    with open(path, "w", encoding="utf-8") as f:
        json.dump(cfg, f, indent=2)


def write_nginx_config(port: int, ws_path: str):
    nginx_conf = f"""server {{
    listen {port} default_server;
    listen [::]:{port} default_server;

    access_log off;

    location = / {{
        default_type text/plain;
        return 200 "Service online\\n";
    }}

    location = /health {{
        default_type application/json;
        return 200 '{{"status":"ok"}}';
    }}

    location {ws_path} {{
        if ($http_upgrade != "websocket") {{
            return 404;
        }}
        proxy_redirect off;
        proxy_pass http://127.0.0.1:{INTERNAL_SB_PORT};
        proxy_http_version 1.1;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection "upgrade";
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_buffering off;
        proxy_read_timeout 86400s;
        proxy_send_timeout 86400s;
    }}
}}
"""
    # Remove default site and write clean single server block
    for stale in ("/etc/nginx/sites-enabled/default", "/etc/nginx/conf.d/default.conf"):
        if os.path.exists(stale):
            os.remove(stale)
    with open("/etc/nginx/conf.d/vless.conf", "w", encoding="utf-8") as f:
        f.write(nginx_conf)


def main():
    port = int(os.environ.get("PORT", "8080"))
    ws_path = os.environ.get("WS_PATH", "/ws").strip() or "/ws"
    if not ws_path.startswith("/"):
        ws_path = "/" + ws_path

    user_uuid, is_auto = resolve_uuid()
    domain = os.environ.get("RAILWAY_PUBLIC_DOMAIN", "").strip()

    write_singbox_config(user_uuid, ws_path)
    write_nginx_config(port, ws_path)

    # Validate configs before starting
    subprocess.run(["sing-box", "check", "-c", "/app/server_config.json"], check=True)
    subprocess.run(["nginx", "-t"], check=True)

    host_display = domain if domain else "<YOUR-RAILWAY-DOMAIN.up.railway.app>"
    encoded_path = urllib.parse.quote(ws_path + "?ed=2048", safe="")
    vless_uri = (
        f"vless://{user_uuid}@{host_display}:443"
        f"?encryption=none&security=tls&type=ws&host={host_display}&sni={host_display}&fp=chrome&path={encoded_path}#Railway-VLESS"
    )

    print("=" * 68, flush=True)
    print("  Railway VLESS + WS (sing-box) Server Starting", flush=True)
    print("=" * 68, flush=True)
    print(f"  Listen Port : 0.0.0.0:{port} (Nginx -> sing-box 127.0.0.1:{INTERNAL_SB_PORT})", flush=True)
    print(f"  Domain      : {host_display}", flush=True)
    print(f"  WS Path     : {ws_path}", flush=True)
    print(f"  UUID        : {user_uuid}" + (" (auto-generated; set env UUID to override)" if is_auto else " (from env UUID)"), flush=True)
    print("-" * 68, flush=True)
    print("  VLESS URI (Private - only shown in Railway Logs):", flush=True)
    print(f"  {vless_uri}", flush=True)
    print("=" * 68, flush=True)

    # Start Nginx in background, then exec sing-box in foreground
    subprocess.run(["nginx"], check=True)
    os.execvp("sing-box", ["sing-box", "run", "-c", "/app/server_config.json"])


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        print(f"[FATAL] {e}", file=sys.stderr, flush=True)
        sys.exit(1)

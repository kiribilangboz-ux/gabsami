# Railway VLESS + WebSocket (`sing-box`)

Server **VLESS + WebSocket + TLS** berbasis **`sing-box`** untuk dideploy ke **Railway**, dilengkapi client lokal Windows yang mengonversinya menjadi **SOCKS5 (`127.0.0.1:1080`)** dengan dukungan **TCP + UDP-over-WebSocket**.

## Arsitektur

```
[Laptop: Growtopia / Lucifer / Browser]
   │  SOCKS5 (TCP + UDP Associate) -> 127.0.0.1:1080
   ▼
[client.py + sing-box.exe]
   │  VLESS + WebSocket + TLS (port 443)
   │  (Paket UDP dibungkus di dalam jalur WebSocket)
   ▼
[Railway Edge (*.up.railway.app:443)]
   │  Terminasi TLS -> Forward WS ke container :$PORT
   ▼
[Nginx -> sing-box server (127.0.0.1:10086)]
   │  Membongkar paket & mengirim TCP/UDP keluar
   ▼
[Internet]
```

---

## Cara Deploy ke Railway

### 1. Push Folder ke GitHub
```powershell
cd "C:\Users\X1\.gemini\antigravity-ide\scratch\railway-vless-singbox"
git init
git add Dockerfile entrypoint.py .dockerignore .gitignore README.md
git commit -m "Deploy Railway VLESS sing-box"
git branch -M main
git remote add origin https://github.com/USERNAME/NAMA-REPO.git
git -c http.version=HTTP/1.1 push -u origin main
```
*(File `sing-box.exe`, `config.txt`, `start.bat` otomatis diabaikan oleh `.gitignore` sehingga tidak ikut ter-upload ke GitHub).*

### 2. Deploy di Railway Dashboard
1. Buka **Railway Dashboard** -> **New Project** -> **Deploy from GitHub repo**.
2. Pilih repo yang baru di-push.
3. *(Opsional)* Di tab **Variables**, Anda bisa atur:
   * `UUID`: Isi dengan UUID custom Anda (jika dikosongkan, sistem otomatis membuat UUID stabil dan menampilkannya di Deploy Logs).
   * `WS_PATH`: Path WebSocket (default: `/ws`).
4. Di tab **Settings** -> **Networking**, klik **Generate Domain** (contoh: `xxxx.up.railway.app`).
5. Buka tab **Deploy Logs** — salin link **`vless://...`** atau nilai **`UUID`** dan **`Domain`** yang tercetak di log.

---

## Cara Pakai di Laptop

### Opsi A: Sebagai SOCKS5 `127.0.0.1:1080` (Growtopia / Lucifer / Browser)
1. Buka file `config.txt` dan isi `domain=` serta `uuid=` (atau langsung tempel `vless_uri=vless://...`).
2. Klik 2x `start.bat` (atau jalankan `python client.py`).
3. Program otomatis mengetes:
   * Exit IP & Lokasi server Railway
   * Koneksi **UDP Associate** (DNS query via UDP-over-WS)
   * Status **Growtopia AWS WAF** (`login.growtopiagame.com`)
4. Sambungkan aplikasi Anda ke **SOCKS5 `127.0.0.1:1080`**.

### Opsi B: Pakai Langsung di v2rayN / Hiddify / NekoBox
Cukup copy link `vless://...` yang tampil di **Railway Deploy Logs** lalu import ke aplikasi VPN favorit Anda.

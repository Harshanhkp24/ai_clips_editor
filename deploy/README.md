# Clips AI — Deployment & Operations Guide (Phase 5)

This guide covers deploying **Managed Mode** on a self-managed Ubuntu Linux VM (GCP Compute Engine, GoDaddy VPS, DigitalOcean, etc.). **Do not expose the desktop Local Mode API directly to the public internet.**

## 1. Firewall (UFW)
Allow only SSH, HTTP, and HTTPS:
```bash
sudo ufw allow OpenSSH
sudo ufw allow 80/tcp
sudo ufw allow 443/tcp
sudo ufw enable
```

## 2. DNS `A` Records
| Type | Host | Value |
| --- | --- | --- |
| `A` | `clips` | `<VM_PUBLIC_IP>` |
| `A` | `api.clips` | `<VM_PUBLIC_IP>` |

## 3. Nginx Reverse Proxy
```bash
sudo apt update && sudo apt install -y nginx certbot python3-certbot-nginx screen
sudo cp deploy/nginx/clips.conf /etc/nginx/sites-available/clips.conf
# Edit yourdomain.com inside /etc/nginx/sites-available/clips.conf
sudo ln -sf /etc/nginx/sites-available/clips.conf /etc/nginx/sites-enabled/clips.conf
sudo nginx -t && sudo systemctl reload nginx
```

## 4. Free HTTPS (Certbot)
```bash
sudo certbot --nginx -d clips.yourdomain.com -d api.clips.yourdomain.com
```

## 5. Run Services (Choose One)

**Option A — Docker Compose (recommended):**
```bash
cp deploy/.env.production.example .env
# Edit .env with your domain and optional keys
docker compose -f deploy/docker-compose.yml up -d --build
```

**Option B — GNU `screen` helper:**
```bash
chmod +x scripts/vm_start.sh
./scripts/vm_start.sh start
./scripts/vm_start.sh status
./scripts/vm_start.sh logs
```

## 6. Verification
- `curl https://api.clips.yourdomain.com/api/health` returns `{"status":"ok", ...}`.
- `https://clips.yourdomain.com` loads over HTTPS with no mixed-content errors.
- Only ports `80` and `443` (plus SSH) are publicly exposed; `8134` and `4321` stay bound to `127.0.0.1`.
- Managed uploads remain **opt-in**; configure upload size limits, auth, and retention cleanup before opening to external users.

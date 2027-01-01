# Clips AI

Local-first video repurposing for long lectures, podcasts, and tutorials. Clips AI keeps large source videos on the user's device in Local Mode, creates multiple editable clip candidates, and exports individual vertical or horizontal clips with captions.

## Architecture

```mermaid
flowchart LR
  subgraph Client[Local desktop or browser]
    UI[Next.js App Router UI]
    Tauri[Tauri 2 shell and OS keychain]
    UI --> Tauri
  end
  UI -->|loopback HTTP and job events| API[FastAPI API]
  Tauri -->|stdio MCP| MCP[Local media MCP]
  API --> Graph[LangGraph workflow]
  Graph --> Transcript[Transcript and Hinglish QC]
  Transcript --> Discover[Clip discovery]
  Discover --> Score[Clip scoring]
  Score --> Caption[Caption generation]
  API -->|local subprocess or MCP| FFmpeg[FFmpeg and FFprobe]
  MCP --> FFmpeg
  API --> Whisper[Faster Whisper]
  API --> Local[(Local project store and exports)]
  API -. optional managed adapters .-> Firebase[Firebase Auth and Firestore]
  API -. optional managed adapters .-> S3[S3 compatible object storage]
  Graph -. opt-in redacted traces .-> Langfuse[Langfuse]
```

```mermaid
sequenceDiagram
  actor User
  participant UI as Next.js UI
  participant API as FastAPI
  participant Media as Media MCP / FFmpeg
  participant ASR as Faster Whisper
  participant Graph as LangGraph agents
  User->>UI: Select local video and set clip goals
  UI->>API: Start job with local path (Local Mode)
  API->>Media: Probe video and extract 16 kHz mono audio
  Media-->>API: Metadata and audio path
  API->>ASR: Transcribe with word timestamps
  ASR-->>API: Transcript segments and words
  API->>Graph: Normalize, discover, score, caption
  Graph-->>API: Multiple ranked clip candidates
  API-->>UI: Progress events and candidates
  User->>UI: Review and approve individual clips
  UI->>API: Render approved clip IDs
  API->>Media: Cut, crop, burn captions
  Media-->>UI: Local export paths
```

The desktop app starts a loopback-only API and local stdio media server. Local Mode never uploads source video. BYOK credentials belong in the OS keychain in desktop builds. Managed Mode is an optional deployment adapter: Firebase owns user/project metadata, object storage handles explicit uploads, and a server queue can run processing and metering. Do not expose the local service directly to the public internet.

## Repository layout

```text
apps/web/                 Next.js dashboard, import, logs, editor, library, settings
apps/desktop/             Tauri 2 shell and native integration
services/api/             FastAPI routes, Pydantic contracts, LangGraph workflow
services/mcp_media/       Local stdio FFmpeg/FFprobe/file tools
packages/contracts/       Shared API contract documentation/types
scripts/                  Local and deployment helpers
docs/                     Architecture and operations notes
app/                      Existing runnable local prototype (kept during migration)
```

## Prerequisites

- Python 3.11+
- Node.js 20+
- Rust stable and the Tauri 2 system prerequisites for your OS
- FFmpeg and FFprobe on `PATH` (or configure `FFMPEG_PATH` / `FFPROBE_PATH`)
- Git

## Run the current prototype

The current root app is a local FastAPI prototype. It can probe local videos and export clip ranges. It does not yet include the complete Next.js/Tauri/LangGraph product.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m uvicorn app.main:app --host 127.0.0.1 --port 8765
```

Open `http://127.0.0.1:8765`. It binds to loopback. Use only on the computer that owns the source files.

## Media MCP service

```bash
python -m venv .venv
. .venv/bin/activate
pip install -r services/mcp_media/requirements.txt
python -m services.mcp_media.server
```

It communicates over stdio and exposes `probe_video`, `extract_audio`, `cut_clip`, `burn_captions`, and `list_local_videos`. For `cut_clip`, pass one interval per output call; every approved candidate produces a separate file. `aspect_ratio` accepts `9:16`, `16:9`, or `source`.

## Environment

Copy `.env.example` to `.env` for local development. Do not commit `.env`. Local desktop BYOK secrets should be stored in the OS keychain; environment variables are for development or managed server deployment only. Leave Firebase, S3, and Langfuse unset for local use.

OpenRouter is optional for clip discovery. Set `OPENROUTER_MODEL=openrouter/free` and add your own `OPENROUTER_API_KEY` to `.env`; free inference still requires an OpenRouter account key and is rate-limited. Enable the OpenRouter checkbox in the transcript panel to send transcript text for cloud discovery. The source video and Faster Whisper transcription remain local. Without the key or with the checkbox off, clip suggestions use local heuristics.

## Development phases

The checked project roadmap and acceptance gates are in [docs/PROJECT_PLAN.md](docs/PROJECT_PLAN.md).

1. Run and verify media probing, audio extraction, and separate multi-clip exports.
2. Add typed FastAPI job endpoints and the four-stage LangGraph workflow: transcript, discovery, scoring, captions.
3. Add Next.js review/editor UI with stable `/projects/[projectId]?clip=[clipId]` routes.
4. Add Tauri file picker, keychain, and supervised local service.
5. Add separately configured managed deployment adapters if needed.

## GoDaddy server setup (managed mode)

Use a GoDaddy Linux VPS with SSH/root access for the API and web app. GoDaddy's VPS plans list Linux images and root/SSH access; its VPS Containers feature accepts Docker Compose on eligible self-managed Linux VPS plans without a control panel. Shared cPanel hosting is not suitable for the Python worker, FFmpeg jobs, or long-running containers. See [GoDaddy VPS hosting](https://www.godaddy.com/hosting/vps-hosting) and [VPS Containers](https://www.godaddy.com/hosting/vps-hosting/containers).

1. Provision Ubuntu 24.04 LTS (or another supported current Linux image), a static public IP, and enough CPU/RAM/disk for your expected concurrent jobs. Start with at least 4 vCPU, 8 GB RAM, and SSD space sized for temporary uploads; GPU acceleration is optional. Confirm current plans and regional pricing in your GoDaddy account.
2. Point DNS `A` records for `app.yourdomain.com` and `api.yourdomain.com` to the VPS IP. Keep the desktop local API off public DNS.
3. SSH in, create a non-root deploy user, add an SSH key, update packages, enable a firewall for SSH/HTTP/HTTPS, and install Docker Engine plus the Compose plugin.
4. Clone the repository, create server-only `.env` values, and deploy the web/API/reverse proxy with Docker Compose. Put TLS termination at Caddy or Nginx; only expose ports 80/443 publicly.
5. Configure Firebase authorized domains and server credentials only if managed authentication is enabled. Configure a private S3 bucket only if users explicitly choose cloud upload. Set upload size limits, retention cleanup, and backups before accepting user media.
6. Add health checks, log rotation, disk alerts, and tested backups. FFmpeg temporary workspaces should be outside the web root and removed after each job. Keep API keys in a secret manager or protected server environment, never in the image or Git.

GoDaddy is only the host/DNS provider here; it does not make local processing available to a remotely hosted web page. A browser on the user's computer cannot safely hand a local path to a remote server. Keep large-video processing in the Tauri/local service, or ask the user to opt in to upload for managed processing.

## Deployment notes

`scripts/deploy.sh` is a small SSH helper for a VPS that already has Docker Compose installed. It does not provision DNS, TLS, Firebase, or storage. Review `.env.example` and the Compose file before deployment.

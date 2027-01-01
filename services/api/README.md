# Clips AI API

Local FastAPI service using SQLite, FFmpeg/FFprobe, Faster Whisper, and a four-node LangGraph pipeline. Source videos and extracted audio remain on the user's device.

From the repository root in PowerShell:

```powershell
.\.venv\Scripts\python.exe -m pip install -r services/api/requirements.txt
$env:PYTHONPATH = (Get-Location).Path
.\.venv\Scripts\python.exe -m uvicorn services.api.app.main:app --host 127.0.0.1 --port 8134 --reload
```

Open `http://127.0.0.1:8134/docs`. Use `POST /api/projects` with a local video path, then `POST /api/projects/{id}/process`; poll `GET /api/projects/{id}` for logs and clips. Click `POST /api/clips/{id}/render` to create an export.

`OPENROUTER_API_KEY` is optional and is never required for local transcription, deterministic clip discovery/scoring, or rendering. The present graph keeps transcript normalization local and deterministic; OpenRouter structured normalization is a follow-up integration. Langfuse is also optional and its toggle is currently exposed in health/config only.

# Clips AI API

Local FastAPI service using SQLite (with transcript & pipeline caching), FFmpeg/FFprobe, Faster Whisper (`int8` CPU / auto CUDA), and a four-node LangGraph pipeline (Transcript QC with Custom Glossary, combined Discovery & Scoring, and Captions). Source videos and extracted audio remain on the user's device.

From the repository root in PowerShell:

```powershell
.\.venv\Scripts\python.exe -m pip install -r services/api/requirements.txt
.\.venv\Scripts\python.exe -m uvicorn services.api.app.main:app --host 127.0.0.1 --port 8134 --reload
```

Open `http://127.0.0.1:8134/docs`. Key endpoints:
- `GET /api/health` — FFmpeg, FFprobe, and LLM readiness
- `GET /api/settings`, `PUT /api/settings`, `POST /api/settings/test-llm` — BYOK provider config (OpenRouter, OpenAI, Anthropic, Gemini, Ollama) and Custom Glossary
- `POST /api/system/pick-video` — native OS file picker (Local Mode)
- `POST /api/projects`, `GET /api/projects`, `GET /api/projects/{id}`
- `POST /api/projects/{id}/process` — cached Faster Whisper + LangGraph pipeline with `>2.5s` gap logging
- `PATCH /api/clips/{id}` — edit title, timestamps, and `.srt` captions
- `POST /api/clips/{id}/render` — `quality`: `"preview"` (`ultrafast`/`crf 28`) or `"final"` (`medium`/`crf 20`)
- `GET /api/clips/stream/{id}`, `GET /api/projects/{id}/stream` — HTTP Range (`206`) video streaming
- `GET /api/clips/{id}/download` — download rendered `.mp4`

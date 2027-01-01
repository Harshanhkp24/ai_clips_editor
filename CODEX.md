# Clips AI — contributor rules

- Keep Local Mode functional without Firebase, S3, or a hosted LLM.
- Never upload source video in Local Mode. Bind its API to loopback and validate local paths.
- Keep API inputs and outputs in Pydantic schemas. Keep provider keys out of logs, project JSON, and source control; desktop credentials belong in the OS keychain.
- Preserve timestamps and transcript evidence. Model output must be schema-validated and constrained to the probed media duration.
- Media operations use argument arrays with subprocess, never shell interpolation. Use unique temporary workspaces and clean them after jobs.
- Keep cloud storage, identity, queues, and billing behind interfaces so they are optional.
- UI routes should be reloadable and clip selection should use `?clip=<clipId>`.
- Use Mermaid diagrams for architecture docs. Run checks only when requested or when a change requires a focused smoke check.

## Commands

- API: `python -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8765`
- Web (once scaffolded): `npm run dev -- --port 3000`
- Local media MCP: `python -m services.mcp_media.server`
- Development helper: `bash scripts/dev.sh`

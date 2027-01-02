# Clips AI Desktop (Tauri 2)

Local-first desktop shell wrapping `apps/web/` with native security and lifecycle management:

- **Supervised local API:** Automatically starts `services.api.app.main:app` on `127.0.0.1:8134` when launched (reuses an existing instance if already running) and stops it cleanly on exit.
- **OS Keychain BYOK storage:** Exposes `set_api_key`, `has_api_key`, and `delete_api_key` commands via the `keyring` crate (Windows Credential Manager / macOS Keychain / Linux Secret Service). Raw secrets are never returned to the webview.
- **Native dialogs:** Enables `tauri-plugin-dialog` for zero-copy local video and output folder selection.
- **Strict loopback CSP:** Restricts network/media access to `127.0.0.1:4321` and `127.0.0.1:8134`.

## Run in Development

Prerequisites: Rust stable (`cargo`/`rustc`), Node.js 20+, and the repo's Python `.venv`.

```powershell
cd apps\desktop
npm install
npm run dev
```

To build a distributable desktop binary (note: switch `apps/web/next.config.ts` to `output: "export"` before bundling static `../web/out`):

```powershell
npm run build
```

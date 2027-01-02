"use client";

import { FormEvent, useEffect, useState } from "react";
import { Sidebar } from "../components/Sidebar";

const API = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://127.0.0.1:8134";

type AppSettings = {
  llm_provider: "openrouter" | "groq" | "openai" | "anthropic" | "gemini" | "ollama";
  llm_model: string;
  has_api_key: boolean;
  ollama_base_url: string;
  default_whisper_model: string;
  custom_glossary: string;
  ffmpeg_path: string;
  ffprobe_path: string;
  output_dir: string;
  langfuse_enabled: boolean;
};

const defaultModels: Record<AppSettings["llm_provider"], string> = {
  openrouter: "openrouter/free",
  groq: "llama-3.3-70b-versatile",
  openai: "gpt-4o-mini",
  anthropic: "claude-3-5-sonnet-latest",
  gemini: "gemini-2.0-flash",
  ollama: "qwen2.5:7b",
};

export default function SettingsPage() {
  const [form, setForm] = useState<AppSettings>({
    llm_provider: "openrouter",
    llm_model: "openrouter/free",
    has_api_key: false,
    ollama_base_url: "http://127.0.0.1:11434/v1",
    default_whisper_model: "small",
    custom_glossary: "",
    ffmpeg_path: "ffmpeg",
    ffprobe_path: "ffprobe",
    output_dir: "",
    langfuse_enabled: false,
  });
  const [apiKey, setApiKey] = useState("");
  const [notice, setNotice] = useState("");
  const [testResult, setTestResult] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    fetch(`${API}/api/settings`)
      .then((r) => r.json())
      .then((data) => setForm((prev) => ({ ...prev, ...data })))
      .catch(() => setNotice("Could not reach API on 127.0.0.1:8134."));
  }, []);

  async function save(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setNotice("");
    try {
      const res = await fetch(`${API}/api/settings`, {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ...form, api_key: apiKey || undefined }),
      });
      if (!res.ok) throw new Error(`API returned ${res.status}`);
      const updated = await res.json();
      setForm(updated);
      setApiKey("");
      setNotice("Settings saved locally.");
    } catch (err) {
      setNotice(err instanceof Error ? err.message : "Could not save settings.");
    } finally {
      setBusy(false);
    }
  }

  async function testConnection() {
    setBusy(true);
    setTestResult("Testing connection…");
    try {
      const res = await fetch(`${API}/api/settings/test-llm`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          llm_provider: form.llm_provider,
          llm_model: form.llm_model,
          api_key: apiKey || undefined,
          ollama_base_url: form.ollama_base_url,
        }),
      });
      const data = await res.json();
      setTestResult(data.ok ? `✓ ${data.message} (${data.latency_ms}ms)` : `✕ ${data.message}`);
    } catch (err) {
      setTestResult(`✕ ${err instanceof Error ? err.message : "Connection test failed."}`);
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="shell">
      <Sidebar />
      <section className="content">
        <header className="top">
          <div>
            <small className="eyebrow">YOUR WORKSPACE / SETTINGS</small>
            <h1>Studio settings</h1>
            <p>Configure BYOK LLM providers, Whisper defaults, custom Hinglish glossary, and local media paths.</p>
          </div>
        </header>
        {notice && <div className="notice" style={{ marginBottom: 14 }}>{notice}</div>}
        <form className="card settings-form" onSubmit={save}>
          <div className="section-title"><span className="step">01</span><div><h2>LLM Provider (BYOK)</h2><p>Keys stay on your device and are never returned to the browser.</p></div></div>
          <div className="settings-grid">
            <label>PROVIDER
              <select value={form.llm_provider} onChange={(e) => {
                const p = e.target.value as AppSettings["llm_provider"];
                setForm({ ...form, llm_provider: p, llm_model: defaultModels[p] });
              }}>
                <option value="openrouter">OpenRouter (Free)</option>
                <option value="groq">Groq (Fast Free)</option>
                <option value="openai">OpenAI</option>
                <option value="anthropic">Anthropic</option>
                <option value="gemini">Google Gemini</option>
                <option value="ollama">Ollama (Local)</option>
              </select>
            </label>
            <label>MODEL NAME
              <input value={form.llm_model} onChange={(e) => setForm({ ...form, llm_model: e.target.value })} placeholder="openrouter/free" />
            </label>
            {form.llm_provider === "ollama" ? (
              <label>OLLAMA BASE URL
                <input value={form.ollama_base_url} onChange={(e) => setForm({ ...form, ollama_base_url: e.target.value })} />
              </label>
            ) : (
              <label>API KEY {form.has_api_key ? "(CONFIGURED)" : "(NOT SET)"}
                <input type="password" value={apiKey} onChange={(e) => setApiKey(e.target.value)} placeholder={form.has_api_key ? "•••••••• (leave blank to keep)" : "Paste API key…"} />
              </label>
            )}
            <label>DEFAULT WHISPER MODEL
              <select value={form.default_whisper_model} onChange={(e) => setForm({ ...form, default_whisper_model: e.target.value })}>
                <option value="tiny">Tiny · fastest test</option>
                <option value="base">Base</option>
                <option value="small">Small · recommended</option>
                <option value="medium">Medium · better Hinglish</option>
                <option value="large-v3">Large v3 · slower</option>
              </select>
            </label>
          </div>
          <div style={{ display: "flex", gap: 10, marginTop: 14, alignItems: "center" }}>
            <button type="button" className="outline" style={{ width: "auto" }} disabled={busy} onClick={testConnection}>Test Connection</button>
            {testResult && <small className="muted">{testResult}</small>}
          </div>

          <div className="section-title" style={{ marginTop: 28 }}><span className="step">02</span><div><h2>Custom Vocabulary Glossary</h2><p>Names, colleges, companies, and acronyms passed into Hinglish Transcript QC.</p></div></div>
          <textarea className="caption-editor" rows={2} value={form.custom_glossary} onChange={(e) => setForm({ ...form, custom_glossary: e.target.value })} placeholder="e.g. Harshan Kumar, B.Tech, CSE, AI/ML, VIT Bhopal, LangGraph, FFmpeg" />

          <div className="section-title" style={{ marginTop: 28 }}><span className="step">03</span><div><h2>Paths & Observability</h2><p>Local binaries and optional tracing toggle.</p></div></div>
          <div className="settings-grid">
            <label>FFMPEG PATH<input value={form.ffmpeg_path} onChange={(e) => setForm({ ...form, ffmpeg_path: e.target.value })} /></label>
            <label>FFPROBE PATH<input value={form.ffprobe_path} onChange={(e) => setForm({ ...form, ffprobe_path: e.target.value })} /></label>
            <label>OUTPUT CLIPS FOLDER<input value={form.output_dir} onChange={(e) => setForm({ ...form, output_dir: e.target.value })} placeholder="Default: ~/.clips-ai/exports" /></label>
          </div>
          <label className="check-row"><input type="checkbox" checked={form.langfuse_enabled} onChange={(e) => setForm({ ...form, langfuse_enabled: e.target.checked })} /> Enable Langfuse tracing (config flag; redacted by default)</label>

          <button className="primary wide" disabled={busy}>Save settings</button>
        </form>
      </section>
    </main>
  );
}

"use client";

import { ChangeEvent, FormEvent, Suspense, useCallback, useEffect, useRef, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { Sidebar } from "./components/Sidebar";

const API = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://127.0.0.1:8134";
type Settings = { min_duration: number; max_duration: number; aspect_ratio: "9:16" | "16:9"; max_clips: number; focus_tags: string[]; whisper_model: string; use_openrouter: boolean; custom_glossary?: string };
type Project = { id: string; name: string; source_path: string; duration: number; status: string; settings: Settings; created_at: string };
type Score = { hook_strength: number; clarity: number; self_containment: number; pacing: number; total: number; reason?: string };
type Clip = { id: string; project_id: string; start_time: number; end_time: number; title: string; hook: string; summary: string; transcript: string; score: Score; captions_srt: string; rendered_path?: string | null; status: string };
type Detail = { project: Project; clips: Clip[]; logs: { id: number; step: string; status: string; message: string; created_at: string }[] };

const defaultSettings: Settings = { min_duration: 30, max_duration: 60, aspect_ratio: "9:16", max_clips: 6, focus_tags: [], whisper_model: "small", use_openrouter: false, custom_glossary: "" };
const clock = (seconds: number) => `${Math.floor(seconds / 60).toString().padStart(2, "0")}:${Math.floor(seconds % 60).toString().padStart(2, "0")}`;

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API}${path}`, { ...init, headers: { "Content-Type": "application/json", ...init?.headers } });
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new Error(body.detail ?? `API returned ${response.status}`);
  }
  return response.json();
}

function StudioInner() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const requestedProject = searchParams.get("project") ?? undefined;
  const requestedClip = searchParams.get("clip") ?? undefined;

  const [projects, setProjects] = useState<Project[]>([]);
  const [detail, setDetail] = useState<Detail | null>(null);
  const [path, setPath] = useState("");
  const [settings, setSettings] = useState(defaultSettings);
  const [captionDrafts, setCaptionDrafts] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [renderBust, setRenderBust] = useState<Record<string, number>>({});
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const refresh = useCallback(async (selectedId?: string) => {
    const result = await request<{ projects: Project[] }>("/api/projects");
    setProjects(result.projects);
    const id = selectedId ?? requestedProject ?? detail?.project.id ?? result.projects[0]?.id;
    if (id) {
      const next = await request<Detail>(`/api/projects/${id}`);
      setDetail(next);
      setCaptionDrafts((prev) => {
        const merged = { ...prev };
        for (const clip of next.clips) {
          if (merged[clip.id] === undefined) merged[clip.id] = clip.captions_srt;
        }
        return merged;
      });
    }
  }, [detail?.project.id, requestedProject]);

  useEffect(() => { refresh().catch((error) => setNotice(error.message)); }, [refresh]);
  useEffect(() => {
    if (detail?.project.settings) setSettings({ ...defaultSettings, ...detail.project.settings });
  }, [detail?.project.id]);
  useEffect(() => {
    if (!detail || !["queued", "processing"].includes(detail.project.status)) return;
    const timer = window.setInterval(() => refresh(detail.project.id).catch((error) => setNotice(error.message)), 2500);
    return () => window.clearInterval(timer);
  }, [detail?.project.id, detail?.project.status, refresh]);

  async function browseFile() {
    setBusy(true);
    setNotice("");
    try {
      const response = await fetch(`${API}/api/system/pick-video`, { method: "POST" });
      if (response.status === 501) {
        // Hosted / headless server (e.g., Render): fall back to standard browser file upload.
        fileInputRef.current?.click();
        return;
      }
      if (!response.ok) {
        const body = await response.json().catch(() => ({}));
        throw new Error(body.detail ?? `API returned ${response.status}`);
      }
      const result = (await response.json()) as { path: string; cancelled: boolean };
      if (!result.cancelled && result.path) {
        setPath(result.path);
        setNotice("File selected. Click \"Inspect video →\" to probe metadata.");
      }
    } catch (error) {
      setNotice(error instanceof Error ? error.message : "Could not open file picker.");
    } finally {
      setBusy(false);
    }
  }

  async function handleFileUpload(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file) return;
    if (file.size > 25 * 1024 * 1024) {
      setNotice("Demo upload limit is 25 MB on free cloud hosting. Use Local Mode / Desktop app for larger videos.");
      return;
    }
    setBusy(true);
    setNotice(`Uploading ${file.name} (${(file.size / (1024 * 1024)).toFixed(1)} MB)…`);
    try {
      const formData = new FormData();
      formData.append("file", file);
      formData.append("settings_json", JSON.stringify(settings));
      const response = await fetch(`${API}/api/projects/upload`, { method: "POST", body: formData });
      const body = await response.json().catch(() => ({}));
      if (!response.ok) throw new Error(body.detail ?? `Upload failed (${response.status})`);
      setNotice(body.message);
      router.replace(`/?project=${body.project.id}`, { scroll: false });
      await refresh(body.project.id);
    } catch (error) {
      setNotice(error instanceof Error ? error.message : "Upload failed.");
    } finally {
      setBusy(false);
    }
  }

  async function importVideo(event: FormEvent) {
    event.preventDefault(); setBusy(true); setNotice("");
    try {
      const result = await request<{ project: Project; message: string }>("/api/projects", { method: "POST", body: JSON.stringify({ path, settings }) });
      setNotice(result.message); setPath("");
      router.replace(`/?project=${result.project.id}`, { scroll: false });
      await refresh(result.project.id);
    } catch (error) { setNotice(error instanceof Error ? error.message : "Import failed."); }
    finally { setBusy(false); }
  }

  async function processProject() {
    if (!detail) return;
    setBusy(true); setNotice("Local processing started. Repeated runs reuse cached Whisper transcripts automatically.");
    try { await request(`/api/projects/${detail.project.id}/process`, { method: "POST", body: JSON.stringify({ settings }) }); await refresh(detail.project.id); }
    catch (error) { setNotice(error instanceof Error ? error.message : "Processing could not start."); }
    finally { setBusy(false); }
  }

  async function renderClip(clip: Clip, quality: "preview" | "final" = "preview") {
    setBusy(true);
    setNotice(`${quality === "preview" ? "Fast-rendering preview" : "Exporting final HD"} for ${clip.title}…`);
    try {
      await request(`/api/clips/${clip.id}/render`, { method: "POST", body: JSON.stringify({ aspect_ratio: settings.aspect_ratio, quality }) });
      setRenderBust((prev) => ({ ...prev, [clip.id]: Date.now() }));
      await refresh(detail?.project.id);
      setNotice(quality === "preview" ? "Fast preview rendered and ready to play inline." : "Final clip exported to your local output folder.");
    } catch (error) { setNotice(error instanceof Error ? error.message : "Render failed."); }
    finally { setBusy(false); }
  }

  async function saveClip(clip: Clip, fields: Partial<Pick<Clip, "start_time" | "end_time" | "title" | "captions_srt">>) {
    try {
      await request(`/api/clips/${clip.id}`, { method: "PATCH", body: JSON.stringify(fields) });
      await refresh(detail?.project.id);
    } catch (error) { setNotice(error instanceof Error ? error.message : "Clip update failed."); }
  }

  async function saveAndReburn(clip: Clip) {
    const edited = captionDrafts[clip.id] ?? clip.captions_srt;
    await saveClip(clip, { captions_srt: edited });
    await renderClip(clip, "preview");
  }

  const candidateCountLabel = (n: number) => `${n} individual ${n === 1 ? "candidate" : "candidates"}`;

  return (
    <main className="shell">
      <Sidebar />
      <section className="content">
        <header className="top">
          <div>
            <small className="eyebrow">YOUR WORKSPACE / CLIP STUDIO</small>
            <h1>Find the moments worth sharing.</h1>
            <p>Import a local video, review distinct clips, edit captions, and export the ones you approve.</p>
          </div>
          <span className="local-pill">
            <span className="dot" />
            {settings.use_openrouter ? "Video local · LLM via provider" : "100% Local Mode"}
          </span>
        </header>
        <div className="columns">
          <div className="main-column">
            <section className="card">
              <div className="section-title"><span className="step">01</span><div><h2>Choose your source</h2><p>Paste a full Windows path. Your video is never uploaded.</p></div></div>
              <form onSubmit={importVideo}>
                <label htmlFor="source">VIDEO FILE PATH</label>
                <div className="input-row">
                  <input
                    ref={fileInputRef}
                    type="file"
                    accept="video/mp4,video/quicktime,video/x-matroska,video/webm,video/x-msvideo,.m4v"
                    style={{ display: "none" }}
                    onChange={handleFileUpload}
                  />
                  <button type="button" className="outline" style={{ width: "auto", height: 41, whiteSpace: "nowrap" }} disabled={busy} onClick={browseFile}>Browse file…</button>
                  <input id="source" value={path} onChange={(event) => setPath(event.target.value)} placeholder="C:\Users\You\Videos\lecture.mp4" required />
                  <button disabled={busy}>{busy ? "Working…" : "Inspect video →"}</button>
                </div>
                <small className="muted">MP4, MOV, MKV, WebM, M4V, AVI</small>
              </form>
              {detail && <div className="source-ok">{detail.project.name} · {clock(detail.project.duration)} · {detail.project.status}</div>}
            </section>

            <section className="card">
              <div className="section-title"><span className="step">02</span><div><h2>Clip preferences</h2><p>Choose how the local pipeline finds and formats moments.</p></div></div>
              <div className="settings-grid">
                <label>WHISPER MODEL
                  <select value={settings.whisper_model} onChange={(e) => setSettings({ ...settings, whisper_model: e.target.value })}>
                    <option value="tiny">Tiny · quick test</option>
                    <option value="base">Base</option>
                    <option value="small">Small · recommended</option>
                    <option value="medium">Medium · better Hinglish</option>
                    <option value="large-v3">Large v3 · slower</option>
                  </select>
                </label>
                <label>CLIP LENGTH
                  <select value={`${settings.min_duration}-${settings.max_duration}`} onChange={(e) => { const [min, max] = e.target.value.split("-").map(Number); setSettings({ ...settings, min_duration: min, max_duration: max }); }}>
                    <option value="15-30">15–30 seconds</option>
                    <option value="30-60">30–60 seconds</option>
                    <option value="45-80">45–80 seconds</option>
                  </select>
                </label>
                <label>ASPECT RATIO
                  <select value={settings.aspect_ratio} onChange={(e) => setSettings({ ...settings, aspect_ratio: e.target.value as Settings["aspect_ratio"] })}>
                    <option value="9:16">Vertical · 9:16</option>
                    <option value="16:9">Horizontal · 16:9</option>
                  </select>
                </label>
                <label>TARGET CLIPS
                  <select value={settings.max_clips} onChange={(e) => setSettings({ ...settings, max_clips: Number(e.target.value) })}>
                    <option value="4">4 clips</option>
                    <option value="6">6 clips</option>
                    <option value="10">10 clips</option>
                  </select>
                </label>
              </div>
              <label style={{ display: "block", marginTop: 14, fontSize: 9, fontWeight: 700, letterSpacing: 1.4, color: "#8992a3" }}>
                CUSTOM GLOSSARY (NAMES / ACRONYMS)
                <input
                  style={{ width: "100%", height: 38, marginTop: 6, border: "1px solid #dfe4ed", borderRadius: 8, padding: "0 12px", fontWeight: 400, letterSpacing: 0 }}
                  value={settings.custom_glossary ?? ""}
                  onChange={(e) => setSettings({ ...settings, custom_glossary: e.target.value })}
                  placeholder="e.g. Harshan Kumar, B.Tech, CSE, VIT Bhopal, LangGraph, FFmpeg"
                />
              </label>
              <label className="check-row">
                <input type="checkbox" checked={settings.use_openrouter} onChange={(e) => setSettings({ ...settings, use_openrouter: e.target.checked })} />
                Use configured LLM for Hinglish QC + combined Discovery &amp; Scoring
                <small>Only transcript text is sent; source video stays local. Configure provider in Settings.</small>
              </label>
              {detail && (
                <button className="primary wide" disabled={busy || ["queued", "processing"].includes(detail.project.status)} onClick={processProject}>
                  {detail.project.status === "completed" ? "Process again" : "Transcribe & find clips →"}
                </button>
              )}
            </section>

            {notice && <div className="notice" role="status">{notice}</div>}

            {detail && (
              <section className="card">
                <div className="section-title"><span className="step">03</span><div><h2>Clip workspace</h2><p>{candidateCountLabel(detail.clips.length)} · preview, edit captions, and export</p></div></div>
                {detail.clips.length ? (
                  <div className="clip-grid">
                    {detail.clips.map((clip) => {
                      const isSelected = requestedClip === clip.id;
                      const previewSrc = clip.rendered_path
                        ? `${API}/api/clips/stream/${clip.id}?v=${renderBust[clip.id] ?? 1}`
                        : `${API}/api/projects/${detail.project.id}/stream#t=${clip.start_time},${clip.end_time}`;
                      return (
                        <article
                          className={`clip-card ${isSelected ? "clip-selected" : ""}`}
                          key={clip.id}
                          onClick={() => router.replace(`/?project=${detail.project.id}&clip=${clip.id}`, { scroll: false })}
                        >
                          <div className="clip-head">
                            <span className="score">{clip.score.total}<small>/100</small></span>
                            <span className="clip-time">{clock(clip.start_time)} – {clock(clip.end_time)}</span>
                          </div>
                          <div className={`player-frame ${settings.aspect_ratio === "9:16" ? "frame-vertical" : "frame-wide"}`}>
                            <video key={previewSrc} controls preload="metadata" src={previewSrc} />
                          </div>
                          <input className="title-edit" aria-label="Clip title" defaultValue={clip.title} onBlur={(e) => e.target.value !== clip.title && saveClip(clip, { title: e.target.value })} />
                          <p>{clip.summary}</p>
                          <div className="score-pills">
                            <span>Hook {clip.score.hook_strength}</span>
                            <span>Clarity {clip.score.clarity}</span>
                            <span>Standalone {clip.score.self_containment}</span>
                            <span>Pacing {clip.score.pacing}</span>
                          </div>
                          {clip.score.reason && <small className="muted" style={{ display: "block", marginBottom: 8 }}>{clip.score.reason}</small>}
                          <details>
                            <summary>Edit transcript &amp; SRT captions</summary>
                            <p>{clip.transcript}</p>
                            <textarea
                              className="caption-editor"
                              rows={7}
                              value={captionDrafts[clip.id] ?? clip.captions_srt}
                              onChange={(e) => setCaptionDrafts((prev) => ({ ...prev, [clip.id]: e.target.value }))}
                            />
                            <button type="button" className="outline" style={{ marginTop: 8 }} disabled={busy} onClick={() => saveAndReburn(clip)}>
                              Save &amp; Re-burn Captions
                            </button>
                          </details>
                          <div className="time-edit">
                            <label>Start (sec)<input type="number" step="0.1" min="0" defaultValue={clip.start_time} onBlur={(e) => Number(e.target.value) !== clip.start_time && saveClip(clip, { start_time: Number(e.target.value) })} /></label>
                            <label>End (sec)<input type="number" step="0.1" min="0" defaultValue={clip.end_time} onBlur={(e) => Number(e.target.value) !== clip.end_time && saveClip(clip, { end_time: Number(e.target.value) })} /></label>
                          </div>
                          <div className="render-actions">
                            <button className="outline" disabled={busy} onClick={() => renderClip(clip, "preview")}>Fast Preview</button>
                            <button className="primary render-final" disabled={busy} onClick={() => renderClip(clip, "final")}>Export HD ↗</button>
                          </div>
                          {clip.rendered_path && <a className="download" href={`${API}/api/clips/${clip.id}/download`}>Download rendered clip</a>}
                        </article>
                      );
                    })}
                  </div>
                ) : (
                  <div className="empty">{detail.project.status === "processing" || detail.project.status === "queued" ? "Transcribing locally and searching for distinct moments…" : "Import a video, then start the local pipeline to find clips."}</div>
                )}
              </section>
            )}

            {detail && (
              <section className="card" id="logs">
                <div className="section-title"><span className="step">04</span><div><h2>Processing logs</h2><p>Step-by-step local pipeline progress (including gap warnings &amp; cache hits)</p></div></div>
                <div className="logs">
                  {detail.logs.map((log) => (
                    <div className="log" key={log.id}><span className={`log-dot ${log.status}`} /><b>{log.step}</b><span>{log.message}</span></div>
                  ))}
                </div>
              </section>
            )}
          </div>

          <aside className="right-column">
            <section className="card">
              <small className="eyebrow">RECENT PROJECTS</small>
              <h2>Your library</h2>
              {projects.length ? projects.map((project) => (
                <button key={project.id} className={`project-link ${detail?.project.id === project.id ? "selected" : ""}`} onClick={() => { router.replace(`/?project=${project.id}`, { scroll: false }); refresh(project.id); }}>
                  <b>{project.name}</b>
                  <span>{clock(project.duration)} · {project.status}</span>
                </button>
              )) : <p className="muted">Your local projects will show here.</p>}
            </section>
            <section className="tip">
              <span>✦</span>
              <h3>Hinglish friendly</h3>
              <p>Add names and acronyms in the Custom Glossary so Transcript QC fixes Indian-accent ASR errors before burning captions.</p>
            </section>
            <section className="card">
              <small className="eyebrow">LOCAL WORKFLOW</small>
              <ol className="workflow">
                <li>Inspect source</li>
                <li>Transcribe (cached `int8`)</li>
                <li>Review, edit SRT &amp; preview</li>
                <li>Export HD clips</li>
              </ol>
            </section>
          </aside>
        </div>
      </section>
    </main>
  );
}

export default function Home() {
  return (
    <Suspense fallback={<div className="empty">Loading Clips AI Studio…</div>}>
      <StudioInner />
    </Suspense>
  );
}

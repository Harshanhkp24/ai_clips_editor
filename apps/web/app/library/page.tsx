"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { Sidebar } from "../components/Sidebar";

const API = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://127.0.0.1:8134";
type Project = { id: string; name: string; source_path: string; duration: number; status: string; width?: number | null; height?: number | null; created_at: string };
const clock = (seconds: number) => `${Math.floor(seconds / 60).toString().padStart(2, "0")}:${Math.floor(seconds % 60).toString().padStart(2, "0")}`;

export default function LibraryPage() {
  const [projects, setProjects] = useState<Project[]>([]);
  const [error, setError] = useState("");

  useEffect(() => {
    fetch(`${API}/api/projects`)
      .then((r) => {
        if (!r.ok) throw new Error(`API returned ${r.status}`);
        return r.json();
      })
      .then((data) => setProjects(data.projects ?? []))
      .catch((err) => setError(err instanceof Error ? err.message : "Could not load library."));
  }, []);

  return (
    <main className="shell">
      <Sidebar />
      <section className="content">
        <header className="top">
          <div>
            <small className="eyebrow">YOUR WORKSPACE / LIBRARY</small>
            <h1>Local projects</h1>
            <p>Open any imported video to review candidates, edit captions, or export clips.</p>
          </div>
          <Link className="primary btn-link" href="/">+ Import Video</Link>
        </header>
        {error && <div className="notice">{error}</div>}
        <section className="card">
          {projects.length ? (
            <div className="library-grid">
              {projects.map((p) => (
                <Link key={p.id} href={`/?project=${p.id}`} className="library-card">
                  <div className="clip-head">
                    <span className={`status-badge status-${p.status}`}>{p.status}</span>
                    <span className="clip-time">{clock(p.duration)}</span>
                  </div>
                  <h3>{p.name}</h3>
                  <small className="muted">{p.width && p.height ? `${p.width}×${p.height} · ` : ""}{p.source_path}</small>
                </Link>
              ))}
            </div>
          ) : (
            <div className="empty">No projects yet. Import a local video from Clip Studio to get started.</div>
          )}
        </section>
      </section>
    </main>
  );
}

"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";

const API = process.env.NEXT_PUBLIC_API_BASE_URL ?? "http://127.0.0.1:8134";

type Health = { status: string; ffmpeg: boolean; ffprobe: boolean; llm_ready: boolean; llm_provider: string; llm_model?: string };

export function Sidebar() {
  const pathname = usePathname();
  const [health, setHealth] = useState<Health | null>(null);

  useEffect(() => {
    fetch(`${API}/api/health`).then((r) => r.json()).then(setHealth).catch(() => {});
  }, []);

  return (
    <aside className="sidebar">
      <Link className="brand" href="/">
        <span className="brand-mark">C</span>
        <div>
          <b>clips ai</b>
          <small>LOCAL CLIP STUDIO</small>
        </div>
      </Link>
      <div className="side-label">WORKSPACE</div>
      <Link className={pathname === "/" ? "nav-active" : ""} href="/">▣ &nbsp; Clip studio</Link>
      <Link href="/#logs">≋ &nbsp; Pipeline logs</Link>
      <Link className={pathname === "/library" ? "nav-active" : ""} href="/library">◫ &nbsp; Library</Link>
      <Link className={pathname === "/settings" ? "nav-active" : ""} href="/settings">⚙ &nbsp; Settings</Link>
      <div className="privacy">
        <div><span className={`dot ${health?.ffmpeg ? "" : "dot-warn"}`} /><b>FFmpeg: {health?.ffmpeg ? "Ready" : "Check"}</b></div>
        <div style={{ marginTop: 6 }}><span className={`dot ${health?.llm_ready ? "" : "dot-muted"}`} /><b>LLM: {health?.llm_ready ? health.llm_provider : "Offline"}</b></div>
        <small>Source videos stay on this device.</small>
      </div>
      <div className="mode">LOCAL MODE <span className="dot" /></div>
    </aside>
  );
}

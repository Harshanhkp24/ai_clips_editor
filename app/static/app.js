const pathInput = document.querySelector('#video-path');
const probeButton = document.querySelector('#probe-btn');
const transcriptInput = document.querySelector('#transcript-input');
const transcribeButton = document.querySelector('#transcribe-btn');
const suggestButton = document.querySelector('#suggest-btn');
const openRouterToggle = document.querySelector('#openrouter-enabled');
const message = document.querySelector('#message');
let media = null;

fetch('/api/health').then(response => response.json()).then(status => {
  openRouterToggle.disabled = !status.openrouter_configured;
  openRouterToggle.checked = Boolean(status.openrouter_configured);
  document.querySelector('#openrouter-status').textContent = status.openrouter_configured
    ? `Model: ${status.openrouter_model}. Transcript text is sent for discovery.`
    : 'Add OPENROUTER_API_KEY to local .env; transcript text is sent.';
}).catch(() => {});

function showMessage(text, success = false) {
  message.textContent = text;
  message.className = `message${success ? ' success' : ''}`;
}
function seconds(value) {
  const total = Math.max(0, Math.floor(value));
  return `${String(Math.floor(total / 60)).padStart(2, '0')}:${String(total % 60).padStart(2, '0')}`;
}
async function api(url, body) {
  const response = await fetch(url, { method: 'POST', headers: { 'content-type': 'application/json' }, body: JSON.stringify(body) });
  const data = await response.json();
  if (!response.ok) throw new Error(data.detail || 'Request failed.');
  return data;
}
function parseTimestamp(raw) {
  const [hours = 0, minutes = 0, secondsPart = 0] = raw.trim().replace(',', '.').split(':');
  return Number(hours) * 3600 + Number(minutes) * 60 + Number(secondsPart);
}
function parseTranscript(raw) {
  const blocks = raw.trim().split(/\n\s*\n/);
  const segments = [];
  for (const block of blocks) {
    const lines = block.split(/\r?\n/).map(line => line.trim()).filter(Boolean);
    const timingIndex = lines.findIndex(line => line.includes('-->'));
    if (timingIndex < 0) continue;
    const [start, end] = lines[timingIndex].split('-->').map(part => part.trim().split(/\s+/)[0]);
    const text = lines.slice(timingIndex + 1).join(' ').replace(/<[^>]*>/g, '').trim();
    if (start && end && text) segments.push({ start: parseTimestamp(start), end: parseTimestamp(end), text });
  }
  return segments;
}
probeButton.addEventListener('click', async () => {
  if (!pathInput.value.trim()) return showMessage('Enter the full local path to your video.');
  probeButton.disabled = true; probeButton.textContent = 'Inspecting…'; message.classList.add('hidden');
  try {
    media = await api('/api/probe', { path: pathInput.value.trim() });
    document.querySelector('#video-meta').classList.remove('hidden');
    document.querySelector('#video-meta').textContent = `${media.name}  ·  ${seconds(media.duration)}  ·  ${media.width || '?'} × ${media.height || '?'}  ·  ${media.audio_tracks} audio track${media.audio_tracks === 1 ? '' : 's'}`;
    transcribeButton.disabled = false;
    suggestButton.disabled = false;
    showMessage('Video inspected. Transcribe it locally or paste a timestamped transcript.', true);
  } catch (error) { showMessage(error.message); }
  finally { probeButton.disabled = false; probeButton.innerHTML = 'Inspect video <span>→</span>'; }
});
transcribeButton.addEventListener('click', async () => {
  if (!media) return showMessage('Inspect a video first.');
  const modelName = document.querySelector('#whisper-model').value;
  transcribeButton.disabled = true; transcribeButton.textContent = 'Transcribing locally...';
  showMessage(`Loading the ${modelName} model and transcribing locally. First use may download model weights; keep this page open.`, true);
  try {
    const result = await api('/api/transcribe', { path: media.path, model: modelName });
    transcriptInput.value = result.srt;
    suggestButton.disabled = !result.segments.length;
    document.querySelector('#transcript-status').textContent = `${result.language.toUpperCase()} detected - ${result.word_count} word timestamps - processed locally`;
    showMessage(`Local transcription ready: ${result.segments.length} timed segments. Review the text, then find clip moments.`, true);
  } catch (error) { showMessage(error.message); }
  finally { transcribeButton.disabled = false; transcribeButton.textContent = 'Transcribe locally'; }
});
suggestButton.addEventListener('click', async () => {
  if (!media) return showMessage('Inspect a video first.');
  const segments = parseTranscript(transcriptInput.value);
  if (!segments.length) return showMessage('Paste SRT or WebVTT content with timestamps (00:00:01,000 --> 00:00:04,000).');
  suggestButton.disabled = true; suggestButton.textContent = 'Finding moments…'; message.classList.add('hidden');
  try {
    const result = await api('/api/candidates', { duration: media.duration, segments, target_seconds: Number(document.querySelector('#target').value), use_openrouter: openRouterToggle.checked });
    const list = document.querySelector('#clip-list'); list.replaceChildren();
    document.querySelector('#clip-count').textContent = `${result.candidates.length} found`;
    for (const clip of result.candidates) {
      const article = document.createElement('article'); article.className = 'clip';
      const time = document.createElement('div'); time.className = 'clip-time'; time.textContent = `${seconds(clip.start)} – ${seconds(clip.end)}`;
      const body = document.createElement('div');
      if (clip.title) { const title = document.createElement('h3'); title.textContent = clip.title; body.append(title); }
      if (clip.hook) { const hook = document.createElement('p'); hook.className = 'clip-hook'; hook.textContent = clip.hook; body.append(hook); }
      const text = document.createElement('p'); text.textContent = clip.text; body.append(text);
      if (Number.isInteger(clip.score)) { const score = document.createElement('span'); score.className = 'clip-score'; score.textContent = `Score ${clip.score}/100`; body.append(score); }
      const action = document.createElement('button'); action.textContent = 'Export clip';
      const state = document.createElement('span'); state.className = 'export-state hidden';
      action.addEventListener('click', async () => {
        action.disabled = true; action.textContent = 'Exporting…';
        try { const output = await api('/api/render', { path: media.path, start: clip.start, end: clip.end, name: `clip_${seconds(clip.start).replace(':', '-')}` }); state.textContent = `Saved locally: ${output.path}`; state.classList.remove('hidden'); action.textContent = 'Exported ✓'; }
        catch (error) { state.textContent = error.message; state.classList.remove('hidden'); state.style.color = '#a45d28'; action.textContent = 'Try export again'; action.disabled = false; }
      });
      body.append(state); article.append(time, body, action); list.append(article);
    }
    document.querySelector('#results').classList.remove('hidden');
    showMessage('Suggestions are ready. Review the transcript and export any clip you want.', true);
  } catch (error) { showMessage(error.message); }
  finally { suggestButton.disabled = false; suggestButton.innerHTML = 'Find clip moments <span>✦</span>'; }
});

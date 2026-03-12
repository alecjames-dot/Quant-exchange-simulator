"""
Nexus Risk Sim — Simulation Dashboard Server
Run: python server.py
Then open: http://localhost:5050
"""

from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path

from flask import Flask, Response, jsonify, send_file, send_from_directory

EXPORTS_DIR = Path(__file__).parent / "exports"
PORT = 5050

app = Flask(__name__, static_folder=None)


# ── Filename parser ──────────────────────────────────────────────────────────

def _parse_filename(name: str) -> dict:
    """
    Extract metadata from export filename.
    Formats produced by export.py:
      {scenario}_{block_time}ms_{mm_ratio}mm_{book_depth}.png
      e.g. instant_15.0pct_200ms_6.2mm_1000000.png
           march-2020_200ms_6.2mm_3000000.png
           heatmap.png
           comparison.png
    """
    stem = name.removesuffix(".png")

    # Special cases
    if stem.startswith("heatmap"):
        return {"type": "heatmap", "scenario": stem, "params": {}}
    if stem.startswith("comparison"):
        return {"type": "comparison", "scenario": stem, "params": {}}

    # Try to match trailing pattern: …_{N}ms_{N}mm_{N}
    pattern = r"^(.+?)_(\d+(?:\.\d+)?)ms_(\d+(?:\.\d+)?)mm_(\d+(?:\.\d+)?)$"
    m = re.match(pattern, stem)
    if m:
        scenario, block_time, mm_ratio, book_depth = m.groups()
        return {
            "type": "simulation",
            "scenario": scenario,
            "params": {
                "block_time_ms": float(block_time),
                "mm_ratio_pct": float(mm_ratio),
                "book_depth_usd": float(book_depth),
            },
        }

    return {"type": "other", "scenario": stem, "params": {}}


def _list_runs() -> list[dict]:
    """Return all export PNGs sorted by modification time (newest first)."""
    EXPORTS_DIR.mkdir(exist_ok=True)
    runs = []
    for path in sorted(EXPORTS_DIR.glob("*.png"), key=lambda p: p.stat().st_mtime, reverse=True):
        stat = path.stat()
        meta = _parse_filename(path.name)
        runs.append({
            "filename": path.name,
            "mtime": stat.st_mtime,
            "mtime_iso": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(stat.st_mtime)),
            "size_kb": round(stat.st_size / 1024, 1),
            **meta,
        })
    return runs


# ── API routes ────────────────────────────────────────────────────────────────

@app.get("/api/runs")
def api_runs():
    return jsonify(_list_runs())


@app.get("/api/runs/<path:filename>")
def api_image(filename: str):
    return send_from_directory(EXPORTS_DIR, filename)


@app.get("/api/stream")
def api_stream():
    """Server-Sent Events — pushes an update whenever exports/ changes."""
    def event_generator():
        last_snapshot: set[tuple] = set()
        while True:
            current = {
                (p.name, p.stat().st_mtime)
                for p in EXPORTS_DIR.glob("*.png")
            } if EXPORTS_DIR.exists() else set()

            if current != last_snapshot:
                last_snapshot = current
                data = json.dumps(_list_runs())
                yield f"data: {data}\n\n"
            else:
                yield ": heartbeat\n\n"

            time.sleep(2)

    return Response(event_generator(), mimetype="text/event-stream",
                    headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# ── Dashboard HTML ────────────────────────────────────────────────────────────

DASHBOARD_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Nexus Risk Sim — Dashboard</title>
<style>
  *, *::before, *::after { box-sizing: border-box; margin: 0; padding: 0; }

  :root {
    --bg:       #0d0d1a;
    --surface:  #1a1a2e;
    --border:   #2a2a4a;
    --accent:   #2196F3;
    --danger:   #F44336;
    --success:  #4CAF50;
    --warning:  #FF9800;
    --text:     #e0e0e0;
    --muted:    #888;
    --radius:   8px;
  }

  body {
    background: var(--bg);
    color: var(--text);
    font-family: 'SF Mono', 'Fira Code', monospace;
    min-height: 100vh;
  }

  /* ── Header ── */
  header {
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: 16px 24px;
    border-bottom: 1px solid var(--border);
    background: var(--surface);
    position: sticky;
    top: 0;
    z-index: 100;
  }
  .logo { font-size: 1.1rem; font-weight: 700; color: var(--accent); letter-spacing: 0.05em; }
  .logo span { color: var(--text); font-weight: 400; }
  .header-right { display: flex; align-items: center; gap: 16px; }
  #status-dot {
    width: 8px; height: 8px; border-radius: 50%;
    background: var(--success);
    box-shadow: 0 0 6px var(--success);
    animation: pulse 2s infinite;
  }
  @keyframes pulse { 0%,100%{opacity:1} 50%{opacity:0.4} }
  #run-count { color: var(--muted); font-size: 0.8rem; }

  /* ── Toolbar ── */
  .toolbar {
    display: flex; align-items: center; gap: 12px;
    padding: 12px 24px;
    border-bottom: 1px solid var(--border);
    flex-wrap: wrap;
  }
  .toolbar label { color: var(--muted); font-size: 0.75rem; text-transform: uppercase; letter-spacing: 0.08em; }
  select, input {
    background: var(--surface); color: var(--text);
    border: 1px solid var(--border); border-radius: var(--radius);
    padding: 6px 10px; font-family: inherit; font-size: 0.8rem;
    outline: none; cursor: pointer;
  }
  select:focus, input:focus { border-color: var(--accent); }
  .btn {
    background: var(--accent); color: #fff; border: none;
    border-radius: var(--radius); padding: 6px 14px;
    font-family: inherit; font-size: 0.8rem; cursor: pointer;
    transition: opacity .15s;
  }
  .btn:hover { opacity: .85; }
  .btn.secondary { background: var(--surface); border: 1px solid var(--border); color: var(--text); }
  .btn.danger { background: var(--danger); }
  #compare-btn { display: none; }

  /* ── Grid ── */
  #grid {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(320px, 1fr));
    gap: 16px;
    padding: 20px 24px;
  }

  /* ── Card ── */
  .card {
    background: var(--surface);
    border: 1px solid var(--border);
    border-radius: var(--radius);
    overflow: hidden;
    cursor: pointer;
    transition: border-color .15s, transform .15s;
    position: relative;
  }
  .card:hover { border-color: var(--accent); transform: translateY(-2px); }
  .card.selected { border-color: var(--warning); box-shadow: 0 0 0 2px var(--warning); }
  .card.new-card { border-color: var(--success); animation: flash-border 2s ease-out forwards; }
  @keyframes flash-border {
    0%   { border-color: var(--success); box-shadow: 0 0 12px var(--success); }
    100% { border-color: var(--border); box-shadow: none; }
  }

  .card-thumb {
    width: 100%; aspect-ratio: 16/10;
    background: #111; overflow: hidden;
    display: flex; align-items: center; justify-content: center;
  }
  .card-thumb img { width: 100%; height: 100%; object-fit: cover; }
  .card-thumb .no-img { color: var(--muted); font-size: 0.75rem; }

  .card-body { padding: 12px 14px; }
  .card-scenario {
    font-size: 0.9rem; font-weight: 700; color: var(--text);
    white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
    margin-bottom: 6px;
  }
  .card-params {
    display: flex; flex-wrap: wrap; gap: 6px;
    margin-bottom: 8px;
  }
  .tag {
    background: var(--bg); border: 1px solid var(--border);
    border-radius: 4px; padding: 2px 8px;
    font-size: 0.7rem; color: var(--muted);
  }
  .tag.highlight { border-color: var(--accent); color: var(--accent); }
  .card-meta {
    font-size: 0.7rem; color: var(--muted);
    display: flex; justify-content: space-between;
  }

  .badge-new {
    position: absolute; top: 8px; right: 8px;
    background: var(--success); color: #fff;
    font-size: 0.65rem; font-weight: 700; text-transform: uppercase;
    padding: 2px 8px; border-radius: 20px; letter-spacing: 0.05em;
  }
  .badge-type {
    position: absolute; top: 8px; left: 8px;
    font-size: 0.65rem; font-weight: 700; text-transform: uppercase;
    padding: 2px 8px; border-radius: 20px; letter-spacing: 0.05em;
  }
  .badge-type.simulation { background: rgba(33,150,243,.2); color: var(--accent); }
  .badge-type.heatmap    { background: rgba(156,39,176,.2); color: #CE93D8; }
  .badge-type.comparison { background: rgba(255,152,0,.2);  color: var(--warning); }
  .badge-type.other      { background: rgba(136,136,136,.2); color: var(--muted); }

  /* ── Empty state ── */
  #empty {
    grid-column: 1/-1;
    text-align: center; padding: 80px 20px;
    color: var(--muted);
  }
  #empty .title { font-size: 1.1rem; margin-bottom: 8px; color: var(--text); }
  #empty code {
    background: var(--surface); border: 1px solid var(--border);
    border-radius: 4px; padding: 2px 8px;
    font-size: 0.85rem; color: var(--accent);
  }

  /* ── Toast ── */
  #toast-container {
    position: fixed; bottom: 20px; right: 20px;
    display: flex; flex-direction: column; gap: 8px;
    z-index: 9999; pointer-events: none;
  }
  .toast {
    background: var(--surface); border: 1px solid var(--success);
    border-radius: var(--radius); padding: 10px 16px;
    font-size: 0.8rem; color: var(--text);
    animation: toast-in .2s ease-out, toast-out .3s ease-in 2.7s forwards;
    box-shadow: 0 4px 16px rgba(0,0,0,.4);
  }
  .toast .t-title { color: var(--success); font-weight: 700; margin-bottom: 2px; }
  @keyframes toast-in  { from{opacity:0;transform:translateY(12px)} to{opacity:1;transform:none} }
  @keyframes toast-out { to{opacity:0;transform:translateY(12px)} }

  /* ── Modal ── */
  #modal-overlay {
    display: none; position: fixed; inset: 0;
    background: rgba(0,0,0,.85); z-index: 1000;
    align-items: center; justify-content: center;
    padding: 24px;
  }
  #modal-overlay.open { display: flex; }
  #modal {
    background: var(--surface); border: 1px solid var(--border);
    border-radius: var(--radius); overflow: hidden;
    max-width: 1100px; width: 100%; max-height: 90vh;
    display: flex; flex-direction: column;
  }
  #modal-header {
    display: flex; align-items: center; justify-content: space-between;
    padding: 12px 16px; border-bottom: 1px solid var(--border);
    flex-shrink: 0;
  }
  #modal-title { font-size: 0.9rem; font-weight: 700; }
  #modal-meta  { font-size: 0.75rem; color: var(--muted); }
  #modal-close {
    background: none; border: 1px solid var(--border); color: var(--text);
    border-radius: var(--radius); padding: 4px 10px;
    font-family: inherit; cursor: pointer; font-size: 0.8rem;
  }
  #modal-close:hover { border-color: var(--danger); color: var(--danger); }
  #modal-body { overflow: auto; flex: 1; }
  #modal-body img { width: 100%; display: block; }

  /* ── Compare view ── */
  #compare-view {
    display: none;
    padding: 20px 24px;
  }
  #compare-view.open { display: block; }
  .compare-grid {
    display: grid; grid-template-columns: 1fr 1fr; gap: 16px;
  }
  .compare-panel {
    background: var(--surface); border: 1px solid var(--border);
    border-radius: var(--radius); overflow: hidden;
  }
  .compare-panel-header {
    padding: 10px 14px; border-bottom: 1px solid var(--border);
    font-size: 0.8rem;
  }
  .compare-panel img { width: 100%; display: block; }
</style>
</head>
<body>

<header>
  <div class="logo">NEXUS <span>/ Risk Sim Dashboard</span></div>
  <div class="header-right">
    <span id="run-count">0 runs</span>
    <div id="status-dot" title="Live — watching exports/"></div>
  </div>
</header>

<div class="toolbar">
  <label>Filter</label>
  <select id="filter-type">
    <option value="all">All types</option>
    <option value="simulation">Simulation</option>
    <option value="heatmap">Heatmap</option>
    <option value="comparison">Comparison</option>
  </select>

  <label>Sort</label>
  <select id="sort-by">
    <option value="newest">Newest first</option>
    <option value="oldest">Oldest first</option>
    <option value="scenario">Scenario A→Z</option>
  </select>

  <label>Search</label>
  <input type="text" id="search" placeholder="scenario name…" style="width:160px">

  <button class="btn secondary" id="compare-mode-btn" onclick="toggleCompareMode()">Compare Mode</button>
  <button class="btn warning" id="compare-btn" onclick="openCompare()">Compare Selected (0)</button>
</div>

<div id="grid"></div>
<div id="compare-view">
  <div style="display:flex;align-items:center;justify-content:space-between;margin-bottom:16px;">
    <span style="font-weight:700;">Side-by-side comparison</span>
    <button class="btn secondary" onclick="closeCompare()">← Back to grid</button>
  </div>
  <div class="compare-grid" id="compare-panels"></div>
</div>

<div id="modal-overlay" onclick="closeModal(event)">
  <div id="modal">
    <div id="modal-header">
      <div>
        <div id="modal-title"></div>
        <div id="modal-meta"></div>
      </div>
      <button id="modal-close" onclick="closeModal()">✕ Close</button>
    </div>
    <div id="modal-body"><img id="modal-img" src="" alt="simulation"></div>
  </div>
</div>

<div id="toast-container"></div>

<script>
  let allRuns = [];
  let knownFilenames = new Set();
  let compareMode = false;
  let selected = new Set();

  // ── SSE live updates ──────────────────────────────────────────────────────
  const evtSource = new EventSource('/api/stream');
  evtSource.onmessage = (e) => {
    const runs = JSON.parse(e.data);
    const incoming = new Set(runs.map(r => r.filename));

    if (knownFilenames.size > 0) {
      const newOnes = [...incoming].filter(f => !knownFilenames.has(f));
      newOnes.forEach(f => {
        const run = runs.find(r => r.filename === f);
        if (run) showToast(run);
      });
    }

    knownFilenames = incoming;
    allRuns = runs;
    renderGrid();
  };
  evtSource.onerror = () => {
    document.getElementById('status-dot').style.background = '#F44336';
    document.getElementById('status-dot').style.boxShadow = '0 0 6px #F44336';
  };

  // ── Render ────────────────────────────────────────────────────────────────
  function getFiltered() {
    const type   = document.getElementById('filter-type').value;
    const sortBy = document.getElementById('sort-by').value;
    const search = document.getElementById('search').value.toLowerCase().trim();

    let runs = [...allRuns];
    if (type !== 'all') runs = runs.filter(r => r.type === type);
    if (search) runs = runs.filter(r => r.scenario.toLowerCase().includes(search));

    if (sortBy === 'newest')   runs.sort((a,b) => b.mtime - a.mtime);
    else if (sortBy === 'oldest') runs.sort((a,b) => a.mtime - b.mtime);
    else if (sortBy === 'scenario') runs.sort((a,b) => a.scenario.localeCompare(b.scenario));

    return runs;
  }

  function renderGrid() {
    const runs = getFiltered();
    const grid = document.getElementById('grid');
    document.getElementById('run-count').textContent = `${allRuns.length} run${allRuns.length!==1?'s':''}`;
    document.getElementById('compare-btn').textContent = `Compare Selected (${selected.size})`;

    const now = Date.now() / 1000;
    grid.innerHTML = '';

    if (runs.length === 0) {
      grid.innerHTML = `
        <div id="empty">
          <div class="title">No simulation exports yet</div>
          <p style="margin-top:8px;font-size:.8rem;">
            Run <code>nexus-sim</code> and use the <code>export</code> command,<br>
            or run any simulation — exports are generated automatically.
          </p>
        </div>`;
      return;
    }

    runs.forEach(run => {
      const isNew = (now - run.mtime) < 30;
      const isSelected = selected.has(run.filename);
      const card = document.createElement('div');
      card.className = 'card' + (isNew ? ' new-card' : '') + (isSelected ? ' selected' : '');
      card.dataset.filename = run.filename;
      card.onclick = () => compareMode ? toggleSelect(run, card) : openModal(run);

      let paramsHtml = '';
      if (run.type === 'simulation' && run.params) {
        const p = run.params;
        if (p.block_time_ms !== undefined)
          paramsHtml += `<span class="tag highlight">${p.block_time_ms}ms</span>`;
        if (p.mm_ratio_pct !== undefined)
          paramsHtml += `<span class="tag">${p.mm_ratio_pct}% MM</span>`;
        if (p.book_depth_usd !== undefined)
          paramsHtml += `<span class="tag">$${(p.book_depth_usd/1e6).toFixed(1)}M depth</span>`;
      }

      card.innerHTML = `
        <div class="card-thumb">
          <img src="/api/runs/${encodeURIComponent(run.filename)}"
               alt="${run.scenario}" loading="lazy"
               onerror="this.parentElement.innerHTML='<span class=\\"no-img\\">image not found</span>'">
        </div>
        <span class="badge-type ${run.type}">${run.type}</span>
        ${isNew ? '<span class="badge-new">new</span>' : ''}
        <div class="card-body">
          <div class="card-scenario">${run.scenario}</div>
          ${paramsHtml ? `<div class="card-params">${paramsHtml}</div>` : ''}
          <div class="card-meta">
            <span>${run.mtime_iso}</span>
            <span>${run.size_kb} KB</span>
          </div>
        </div>`;
      grid.appendChild(card);
    });
  }

  document.getElementById('filter-type').onchange = renderGrid;
  document.getElementById('sort-by').onchange    = renderGrid;
  document.getElementById('search').oninput      = renderGrid;

  // ── Modal ─────────────────────────────────────────────────────────────────
  function openModal(run) {
    const p = run.params || {};
    const paramStr = run.type === 'simulation'
      ? `  ·  ${p.block_time_ms}ms  ·  ${p.mm_ratio_pct}% MM  ·  $${(p.book_depth_usd/1e6).toFixed(2)}M book depth`
      : '';

    document.getElementById('modal-title').textContent = run.scenario;
    document.getElementById('modal-meta').textContent  = run.mtime_iso + paramStr;
    document.getElementById('modal-img').src = `/api/runs/${encodeURIComponent(run.filename)}`;
    document.getElementById('modal-overlay').classList.add('open');
  }
  function closeModal(e) {
    if (!e || e.target === document.getElementById('modal-overlay') || e.currentTarget === document.getElementById('modal-close'))
      document.getElementById('modal-overlay').classList.remove('open');
  }
  document.addEventListener('keydown', e => { if (e.key === 'Escape') closeModal(); });

  // ── Compare mode ──────────────────────────────────────────────────────────
  function toggleCompareMode() {
    compareMode = !compareMode;
    selected.clear();
    const btn = document.getElementById('compare-mode-btn');
    const cmpBtn = document.getElementById('compare-btn');
    btn.textContent = compareMode ? 'Exit Compare Mode' : 'Compare Mode';
    btn.className = compareMode ? 'btn danger' : 'btn secondary';
    cmpBtn.style.display = compareMode ? 'inline-block' : 'none';
    renderGrid();
  }

  function toggleSelect(run, card) {
    if (selected.has(run.filename)) {
      selected.delete(run.filename);
      card.classList.remove('selected');
    } else {
      if (selected.size >= 2) { showToastMsg('Max 2 runs for comparison', 'warning'); return; }
      selected.add(run.filename);
      card.classList.add('selected');
    }
    document.getElementById('compare-btn').textContent = `Compare Selected (${selected.size})`;
  }

  function openCompare() {
    if (selected.size < 2) { showToastMsg('Select exactly 2 runs', 'warning'); return; }
    const panels = document.getElementById('compare-panels');
    panels.innerHTML = '';
    [...selected].forEach(filename => {
      const run = allRuns.find(r => r.filename === filename);
      if (!run) return;
      const p = run.params || {};
      const paramStr = run.type === 'simulation'
        ? `${p.block_time_ms}ms · ${p.mm_ratio_pct}% MM · $${(p.book_depth_usd/1e6).toFixed(1)}M depth`
        : run.type;
      panels.innerHTML += `
        <div class="compare-panel">
          <div class="compare-panel-header">
            <strong>${run.scenario}</strong><br>
            <span style="color:var(--muted);font-size:.7rem;">${paramStr} · ${run.mtime_iso}</span>
          </div>
          <img src="/api/runs/${encodeURIComponent(filename)}" alt="${run.scenario}">
        </div>`;
    });
    document.getElementById('grid').style.display = 'none';
    document.querySelector('.toolbar').style.display = 'none';
    document.getElementById('compare-view').classList.add('open');
  }

  function closeCompare() {
    document.getElementById('compare-view').classList.remove('open');
    document.getElementById('grid').style.display = 'grid';
    document.querySelector('.toolbar').style.display = 'flex';
    toggleCompareMode();
  }

  // ── Toast ─────────────────────────────────────────────────────────────────
  function showToast(run) {
    const p = run.params || {};
    const detail = run.type === 'simulation'
      ? `${p.block_time_ms}ms · ${p.mm_ratio_pct}% MM`
      : run.type;
    showToastMsg(`${run.scenario} · ${detail}`, 'new');
  }

  function showToastMsg(msg, kind) {
    const container = document.getElementById('toast-container');
    const toast = document.createElement('div');
    toast.className = 'toast';
    const label = kind === 'new' ? 'New simulation' : kind === 'warning' ? '⚠ Notice' : 'Info';
    const color = kind === 'new' ? 'var(--success)' : kind === 'warning' ? 'var(--warning)' : 'var(--accent)';
    toast.innerHTML = `<div class="t-title" style="color:${color}">${label}</div>${msg}`;
    container.appendChild(toast);
    setTimeout(() => toast.remove(), 3100);
  }
</script>
</body>
</html>"""


@app.get("/")
def index():
    return Response(DASHBOARD_HTML, mimetype="text/html")


# ── Entry point ───────────────────────────────────────────────────────────────

if __name__ == "__main__":
    EXPORTS_DIR.mkdir(exist_ok=True)
    print(f"\n  Nexus Risk Sim — Dashboard")
    print(f"  http://localhost:{PORT}\n")
    print(f"  Watching: {EXPORTS_DIR.resolve()}")
    print(f"  Press Ctrl+C to stop\n")
    app.run(host="0.0.0.0", port=PORT, debug=False, threaded=True)

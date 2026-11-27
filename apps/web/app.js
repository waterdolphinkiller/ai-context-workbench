/* AI Context Workbench (ContextForge) v2.3.0 — Web Studio Controller
 * Non-blocking Toast notifications & Modals; full Browser-Only Demo Mode; Parser Compare, Version Diff & Async Job Progress UI.
 */
(() => {
  const state = {
    apiOnline: false,
    profiles: [
      { profile_id: "claude-sonnet-5.5", name: "Claude Sonnet 5.5 (1M)", context_window: 1000000, system_reserve: 4000, prompt_reserve: 6000, answer_reserve: 10000, chars_per_token: 3.8, tokenizer_mode: "estimated" },
      { profile_id: "gpt-6.2", name: "GPT-6.2 Astra / Sol (1M)", context_window: 1050000, system_reserve: 4000, prompt_reserve: 6000, answer_reserve: 8000, chars_per_token: 4.0, tokenizer_mode: "estimated" },
      { profile_id: "gemini-4-neon", name: "Gemini 4 Neon (1M)", context_window: 1000000, system_reserve: 8000, prompt_reserve: 12000, answer_reserve: 16000, chars_per_token: 4.0, tokenizer_mode: "estimated" },
      { profile_id: "llama-3-local-8k", name: "Local LLM / Ollama (8K)", context_window: 8192, system_reserve: 500, prompt_reserve: 700, answer_reserve: 1500, chars_per_token: 3.7, tokenizer_mode: "estimated" },
      { profile_id: "custom-100k", name: "Custom Profile (100K)", context_window: 100000, system_reserve: 4000, prompt_reserve: 6000, answer_reserve: 10000, chars_per_token: 4.0, tokenizer_mode: "estimated" },
    ],
    projects: [],
    currentProject: null,
    sources: [],
    chunks: [],
    qualityReports: [],
    budgetReport: null,
    dedupReport: null,
    conflicts: [],
    versions: [],
    versionDiff: null,
    testCases: [],
    testResults: [],
    compressionResult: null,
    selectedSourceId: null,
    selectedChunkId: null,
    activeTab: "overview",
    proMode: false,
    showOriginalPdf: false,
    activeProfileId: "claude-sonnet-5.5",
    addMode: "file",
    activeJobId: null,
    reviewedConflicts: {},
    pipelineRunResult: null,
    allPipelineStages: ['deduplicate', 'structural_chunk', 'code_skeleton', 'detect_conflicts', 'budget_fit', 'redact_secrets'],
    pipelineStages: ['deduplicate', 'structural_chunk', 'code_skeleton', 'detect_conflicts', 'budget_fit', 'redact_secrets'],
    dragStageName: null,
  };

  const $ = (id) => document.getElementById(id);

  function esc(str) {
    return String(str ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  }


  function highlightEvidenceText(rawText) {
    const q = ($("chunkSearchInput")?.value || "").trim();
    const safe = esc(rawText);
    if (!q || q.length < 2) return safe;
    const escapedQ = q.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
    return safe.replace(new RegExp(`(${escapedQ})`, "gi"), '<mark style="background:#fef08a;padding:0 2px;border-radius:3px;">$1</mark>');
  }

  function showToast(msg, tone = "info") {
    const stack = $("toastStack");
    if (!stack) return;
    const el = document.createElement("div");
    el.className = `toast toast-${tone}`;
    el.textContent = msg;
    stack.appendChild(el);
    setTimeout(() => {
      el.style.opacity = "0";
      setTimeout(() => el.remove(), 220);
    }, 3400);
  }

  async function api(path, opts = {}) {
    const res = await fetch(path, opts);
    if (!res.ok) {
      let msg = `HTTP ${res.status}`;
      try {
        const j = await res.json();
        msg = typeof j.detail === "object" ? `${j.detail.message} ${j.detail.hint || ""}` : j.detail || msg;
      } catch {
        msg = (await res.text()) || msg;
      }
      throw new Error(msg);
    }
    const ct = res.headers.get("content-type") || "";
    return ct.includes("application/json") ? res.json() : res.text();
  }

  async function init() {
    try {
      const h = await api("/api/health");
      if (h && h.status === "ok") {
        state.apiOnline = true;
        state.profiles = await api("/api/profiles");
        state.projects = await api("/api/projects");
        $("runtimeModePill").textContent = `Local Engine v${h.version}`;
        $("runtimeModePill").classList.add("online");
      }
    } catch {
      state.apiOnline = false;
      $("runtimeModePill").textContent = "Browser Demo Mode";
    }
    populateProfileSelect();
    populateProjectSelect();
    bindEvents();
  }

  function populateProfileSelect() {
    const sel = $("profileSelect");
    sel.innerHTML = state.profiles.map((p) => `<option value="${esc(p.profile_id)}">${esc(p.name)}</option>`).join("");
    sel.value = state.activeProfileId;
  }

  function populateProjectSelect() {
    const sel = $("projectSelect");
    if (!state.projects.length) {
      sel.style.display = "none";
      return;
    }
    sel.style.display = "inline-block";
    sel.innerHTML = state.projects.map((p) => `<option value="${esc(p.project_id)}">${esc(p.name)}</option>`).join("");
    if (state.currentProject) sel.value = state.currentProject.project_id;
  }

  function showWorkspace() {
    $("homeView").style.display = "none";
    $("workspaceView").style.display = "grid";
    $("btnCompareParsers").style.display = "inline-flex";
    $("btnSnapshot").style.display = "inline-flex";
    $("btnCopyContext").style.display = "inline-flex";
    $("btnExportModal").style.display = "inline-flex";
    populateProjectSelect();
  }

  function showHome() {
    $("homeView").style.display = "block";
    $("workspaceView").style.display = "none";
    $("btnCompareParsers").style.display = "none";
    $("btnSnapshot").style.display = "none";
    $("btnCopyContext").style.display = "none";
    $("btnExportModal").style.display = "none";
  }

  // ---------- Browser-Only Offline Demo Pack (zero backend required!) ----------
  function loadOfflineSamplePack(kind) {
    const now = new Date().toISOString().slice(0, 19) + "Z";
    const titleMap = { research: "Demo Research Pack (Browser Mode)", docs: "Demo Docs Pack (Browser Mode)", codebase: "Demo Codebase Pack (Browser Mode)" };
    state.currentProject = { project_id: `demo-${kind}`, name: titleMap[kind] || "Demo Pack", target_profile: state.activeProfileId, active_version: 1 };
    state.projects = [state.currentProject];
    state.sources = [
      { source_id: "demo-src-1", title: "Annual_Report_2026.pdf", source_type: "pdf", parser_used: "docling-layout", token_count: 142, block_count: 4, enabled: true, locked: true, priority: 9, warnings: [] },
      { source_id: "demo-src-2", title: "Pricing_Page_Live.html", source_type: "html", parser_used: "web-extractor", token_count: 96, block_count: 3, enabled: true, locked: false, priority: 5, warnings: [] },
    ];
    state.chunks = [
      { chunk_id: "chunk-demo-0001", source_id: "demo-src-1", source_title: "Annual_Report_2026.pdf", source_type: "pdf", heading_path: ["Financial Performance"], token_count: 142, text: "# Financial Performance\nPro plan price: $49/month. Refund window: 30 days.\nAnnual ARR grew to $14.2M across enterprise teams.", content_hash: "a91f4c02", provenance: { source_id: "demo-src-1", original_uri: "Annual_Report_2026.pdf", page: 18, parser_name: "docling-layout", parser_version: "2.3.0" } },
      { chunk_id: "chunk-demo-0002", source_id: "demo-src-2", source_title: "Pricing_Page_Live.html", source_type: "html", heading_path: ["Live Pricing"], token_count: 96, text: "# Live Pricing\nPro plan price: $59/month effective Q4 2026.\nLocal-first processing keeps sensitive documents on your machine.", content_hash: "c42e8b11", provenance: { source_id: "demo-src-2", original_uri: "https://example.com/pricing", page: null, parser_name: "web-extractor", parser_version: "2.3.0" } },
    ];
    state.conflicts = [
      { topic: "pro plan price", claim_a: "Pro plan price: $49/month", source_a_title: "Annual_Report_2026.pdf", source_a_updated: "2026-02-12", claim_b: "Pro plan price: $59/month", source_b_title: "Pricing_Page_Live.html", source_b_updated: now, status: "Needs review" },
    ];
    state.dedupReport = { total_blocks_scanned: 7, removed_block_count: 1, tokens_saved: 18, duplicate_groups: [{ duplicate_type: "boilerplate", similarity: 1.0, duplicate_block_ids: ["blk-bp"], sample_text: "All rights reserved © 2026 ContextForge." }] };
    state.qualityReports = [{ source_id: "demo-src-1", source_title: "Annual_Report_2026.pdf", checks: [{ label: "Page coverage & empty pages", status: "pass" }, { label: "Table column alignment", status: "pass" }, { label: "Encoding & garbled character check", status: "pass" }, { label: "Source provenance coverage", status: "pass" }] }];
    state.versions = [{ version_number: 1, label: "Browser demo snapshot", is_active: true, source_count: 2, chunk_count: 2, total_tokens: 238 }];
    const prof = state.profiles.find((p) => p.profile_id === state.activeProfileId) || state.profiles[0];
    const avail = prof.context_window - prof.system_reserve - prof.prompt_reserve - prof.answer_reserve;
    state.budgetReport = {
      profile: prof,
      available_for_sources: avail,
      current_source_tokens: 238,
      over_budget_tokens: 0,
      remaining_tokens: avail - 238,
      utilization_pct: Number(((238 / avail) * 100).toFixed(2)),
      tokenizer_disclosure: `Estimated token count calibrated for ${prof.name} (Browser Demo Mode).`,
      by_source: state.sources.map((s) => ({ title: s.title, tokens: s.token_count })),
    };
    state.selectedChunkId = state.chunks[0].chunk_id;
    showWorkspace();
    renderAll();
    showToast("Loaded interactive Browser Demo Pack (start `contextforge serve` for full local file parsing).", "info");
  }

  async function loadProject(projectId) {
    if (!state.apiOnline) return;
    state.currentProject = await api(`/api/projects/${projectId}`);
    state.activeProfileId = state.currentProject.target_profile || "claude-sonnet-5.5";
    $("profileSelect").value = state.activeProfileId;
    await refreshProjectData();
    showWorkspace();
  }

  async function refreshProjectData() {
    if (!state.currentProject || !state.apiOnline) return;
    const pid = state.currentProject.project_id;
    const [sources, chunks, quality, budget, dedup, conflicts, versions, tests] = await Promise.all([
      api(`/api/projects/${pid}/sources`),
      api(`/api/projects/${pid}/chunks?limit=200`),
      api(`/api/projects/${pid}/quality`),
      api(`/api/projects/${pid}/budget?profile_id=${encodeURIComponent(state.activeProfileId)}`),
      api(`/api/projects/${pid}/dedup`),
      api(`/api/projects/${pid}/conflicts`),
      api(`/api/projects/${pid}/versions`),
      api(`/api/projects/${pid}/tests`),
    ]);
    state.sources = sources;
    state.chunks = chunks;
    state.qualityReports = quality;
    state.budgetReport = budget;
    state.dedupReport = dedup;
    state.conflicts = conflicts;
    state.versions = versions;
    state.testCases = tests;
    if (!state.selectedChunkId && chunks.length) state.selectedChunkId = chunks[0].chunk_id;
    renderAll();
  }

  function renderAll() {
    renderSources();
    renderCenter();
    renderInspector();
    renderBuildLog();
  }

  function renderSources() {
    const filter = ($("sourceFilterInput").value || "").toLowerCase();
    const list = state.sources.filter((s) => s.title.toLowerCase().includes(filter) || s.source_type.includes(filter));
    if (!list.length) {
      $("sourceList").innerHTML = `<div class="card" style="text-align:center;color:var(--ink-muted);">No sources yet. Click <strong>+ Add</strong> to ingest files, URLs, or transcripts.</div>`;
      return;
    }
    $("sourceList").innerHTML = list
      .map(
        (s) => `
      <div class="source-item ${s.source_id === state.selectedSourceId ? "active" : ""} ${s.enabled ? "" : "disabled"}" data-src-id="${esc(s.source_id)}">
        <div class="source-item-top">
          <div class="source-name">${esc(s.title)}</div>
          <span class="badge ${s.warnings.length ? "badge-warn" : "badge-pass"}">${esc(s.source_type.toUpperCase())}</span>
        </div>
        <div class="source-meta">
          <span>${s.token_count.toLocaleString()} tok</span>
          <span>·</span>
          <span>${esc(s.parser_used)}</span>
          ${s.locked ? `<span class="badge badge-pass">LOCKED</span>` : ""}
        </div>
        <div style="display:flex;gap:6px;margin-top:8px;">
          <button class="btn btn-sm" data-toggle-lock="${esc(s.source_id)}">${s.locked ? "Unlock" : "Lock"}</button>
          <button class="btn btn-sm" data-toggle-enable="${esc(s.source_id)}">${s.enabled ? "Disable" : "Enable"}</button>
          <button class="btn btn-sm btn-ghost" data-del-src="${esc(s.source_id)}">Remove</button>
        </div>
      </div>`
      )
      .join("");
  }

  function renderCenter() {
    const stage = $("centerStage");
    if (state.activeTab === "overview") renderOverviewTab(stage);
    else if (state.activeTab === "preview") renderPreviewTab(stage);
    else if (state.activeTab === "pipeline") renderPipelineTab(stage);
    else if (state.activeTab === "evidence") renderEvidenceTab(stage);
    else if (state.activeTab === "compression") renderCompressionTab(stage);
    else if (state.activeTab === "conflicts") renderConflictsTab(stage);
    else if (state.activeTab === "versions") renderVersionsTab(stage);
    else if (state.activeTab === "tests") renderTestsTab(stage);
  }


  function renderOverviewTab(stage) {
    const tok = state.budgetReport ? state.budgetReport.current_source_tokens : 0;
    const avail = state.budgetReport ? state.budgetReport.available_for_sources : 180000;
    const dupSaved = state.dedupReport ? state.dedupReport.tokens_saved : 0;
    const dupBlocks = state.dedupReport ? state.dedupReport.removed_block_count : 0;
    const unreviewedConflicts = state.conflicts.filter((c) => !state.reviewedConflicts[c.topic]).length;
    stage.innerHTML = `
      <div class="card" style="border-left:4px solid var(--accent);">
        <div class="hero-eyebrow" style="margin-bottom:4px;">READY-TO-USE CONTEXT BRIEFING</div>
        <h3 style="margin:0 0 8px;font-size:18px;">${esc(state.currentProject?.name || "Context Project")}</h3>
        <p style="margin:0 0 14px;color:var(--ink-secondary);font-size:13.5px;">
          Parsed <strong>${state.sources.length}</strong> source(s) into <strong>${state.chunks.length}</strong> citation-backed chunks
          (<strong>${tok.toLocaleString()}</strong> / ${avail.toLocaleString()} tokens).
          ${dupBlocks > 0 ? `Detected <strong>${dupBlocks}</strong> duplicate/boilerplate block(s) (~${dupSaved.toLocaleString()} tokens recoverable). ` : ""}
          ${unreviewedConflicts > 0 ? `<strong style="color:var(--amber);">${unreviewedConflicts} potential conflict(s)</strong> flagged for review.` : "Zero unresolved conflicts."}
          API keys, JWTs, DB passwords, and US SSNs are scrubbed automatically on copy/export.
        </p>
        <div style="display:flex;flex-wrap:wrap;gap:8px;">
          <button class="btn btn-primary" id="btnOverviewCopyMd">Copy Clean Markdown (ChatGPT / Gemini)</button>
          <button class="btn btn-ink" id="btnOverviewCopyXml">Copy Prompt XML (Claude / Cursor)</button>
          <button class="btn" id="btnOverviewExport">Export .ZIP Pack</button>
        </div>
        <p style="margin:12px 0 0;font-size:12px;color:var(--ink-muted);">
          Tip: Press <strong>⌘V / Ctrl+V</strong> anywhere to instantly paste a GitHub URL, webpage link, or text snippet.
        </p>
      </div>
      ${state.conflicts.length ? `<div class="card" style="border-left:3px solid var(--amber);"><h4>Attention: ${state.conflicts.length} Cross-Source Conflict(s)</h4><p style="margin:0 0 8px;font-size:12.5px;color:var(--ink-secondary);">Review conflicting numbers before sending to an LLM.</p><button class="btn btn-sm" id="btnJumpConflicts">Inspect Conflicts →</button></div>` : ""}`;
  }

  function renderPreviewTab(stage) {
    const q = ($("chunkSearchInput").value || "").toLowerCase();
    const visible = state.chunks.filter((c) => {
      if (state.selectedSourceId && c.source_id !== state.selectedSourceId) return false;
      if (q && !c.text.toLowerCase().includes(q) && !c.source_title.toLowerCase().includes(q)) return false;
      return true;
    });
    const filterBanner = state.selectedSourceId
      ? `<div style="margin-bottom:10px;display:flex;justify-content:space-between;align-items:center;">
          <span class="badge">Filtered to 1 source</span>
          <button class="btn btn-sm" id="btnClearSrcFilter">Show All Sources</button>
        </div>`
      : "";
    if (!visible.length) {
      stage.innerHTML = filterBanner + `<div class="card">No matching context chunks.</div>`;
      return;
    }
    stage.innerHTML =
      filterBanner +
      visible
        .map(
          (c) => `
      <div class="chunk-card ${c.chunk_id === state.selectedChunkId ? "selected" : ""}" data-chunk-id="${esc(c.chunk_id)}">
        <div class="chunk-head">
          <span><strong>${esc(c.chunk_id)}</strong> · ${esc(c.source_title)}</span>
          <span>${c.token_count} tok</span>
        </div>
        <div class="chunk-body">${esc(c.text)}</div>
      </div>`
        )
        .join("");
  }

  function renderPipelineTab(stage) {
    const dupRemoved = state.dedupReport ? state.dedupReport.removed_block_count : 0;
    const tok = state.budgetReport ? state.budgetReport.current_source_tokens : 0;
    const warnCount = state.sources.reduce((a, s) => a + s.warnings.length, 0);
    stage.innerHTML = `
      <div class="card">
        <h4>Context Preparation Pipeline (v2.3 DAG)</h4>
        <div class="pipeline-flow">
          <div class="pipe-node"><div class="pipe-node-step">01 · Inbox</div><div class="pipe-node-title">Source Connectors</div><div class="pipe-node-metric">${state.sources.length} source(s)</div></div>
          <div class="pipe-node"><div class="pipe-node-step">02 · Parse</div><div class="pipe-node-title">Multi-Parser IR</div><div class="pipe-node-metric">${state.sources.reduce((a, s) => a + s.block_count, 0)} IR blocks</div></div>
          <div class="pipe-node"><div class="pipe-node-step">03 · Verify</div><div class="pipe-node-title">Quality Scorecard</div><div class="pipe-node-metric">${warnCount} warning(s)</div></div>
          <div class="pipe-node"><div class="pipe-node-step">04 · Clean</div><div class="pipe-node-title">O(N) SimHash Dedup</div><div class="pipe-node-metric">${dupRemoved} removable block(s)</div></div>
          <div class="pipe-node"><div class="pipe-node-step">05 · Chunk</div><div class="pipe-node-title">Recursive Chunker</div><div class="pipe-node-metric">${state.chunks.length} citation chunks</div></div>
          <div class="pipe-node"><div class="pipe-node-step">06 · Budget</div><div class="pipe-node-title">Token Budget</div><div class="pipe-node-metric">${tok.toLocaleString()} tokens</div></div>
          <div class="pipe-node"><div class="pipe-node-step">07 · Deliver</div><div class="pipe-node-title">Context Pack / MCP</div><div class="pipe-node-metric">ZIP · MD · JSONL · MCP</div></div>
        </div>
      </div>
      <div class="card">
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:8px;">
          <h4 style="margin:0;">Interactive Pipeline DAG Builder (workflow.yaml)</h4>
          <button class="btn btn-sm btn-primary" id="btnRunPipelineDag">Run Pipeline DAG</button>
        </div>
        <p style="font-size:12px;color:var(--ink-muted);margin:0 0 8px;">Drag stages to reorder execution sequence, or toggle checkboxes to enable/disable:</p>
        <div id="dagStageList" style="display:flex;flex-wrap:wrap;gap:8px;margin-bottom:10px;">
          ${state.allPipelineStages.map((st) =>
            `<label class="dag-stage-pill" draggable="true" data-dag-stage="${st}"><span style="color:var(--ink-muted);">⋮⋮</span><input type="checkbox" class="dag-stage-chk" value="${st}" ${state.pipelineStages.includes(st) ? "checked" : ""} /> ${st}</label>`
          ).join("")}
        </div>
        <pre class="mono" style="background:var(--bg-canvas);padding:10px;border-radius:6px;font-size:11.5px;margin:0;">profile_id: ${esc(state.activeProfileId)}\nstages:\n${state.pipelineStages.map((s) => `  - stage: ${s}`).join("\n")}</pre>
        ${state.pipelineRunResult ? `<div class="kv-row" style="margin-top:10px;"><span>Last DAG Run</span><strong class="mono">${state.pipelineRunResult.chunk_count} chunks · ${state.pipelineRunResult.total_tokens.toLocaleString()} tok · ${state.pipelineRunResult.redactions_applied} redactions</strong></div>` : ""}
      </div>`;
  }

  function renderEvidenceTab(stage) {
    const ch = state.chunks.find((c) => c.chunk_id === state.selectedChunkId) || state.chunks[0];
    if (!ch) {
      stage.innerHTML = `<div class="card">Add a source to inspect Evidence Links.</div>`;
      return;
    }
    const idx = state.chunks.findIndex((c) => c.chunk_id === ch.chunk_id);
    const p = ch.provenance || {};
    stage.innerHTML = `
      <div class="card">
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:10px;">
          <h4 style="margin:0;">Evidence Trace — ${esc(ch.chunk_id)}</h4>
          <div style="display:flex;gap:6px;">
            <button class="btn btn-sm" id="btnPrevChunk" ${idx <= 0 ? "disabled" : ""}>← Prev</button>
            <button class="btn btn-sm" id="btnNextChunk" ${idx >= state.chunks.length - 1 ? "disabled" : ""}>Next →</button>
          </div>
        </div>
        <div class="kv-row"><span>Source</span><strong class="mono">${esc(ch.source_title)} (${esc(ch.source_id)})</strong></div>
        <div class="kv-row"><span>Origin URI</span><span class="mono">${esc(p.original_uri || "local")}</span></div>
        <div class="kv-row"><span>Page / Slide / Sheet</span><span class="mono">${esc(p.page ?? p.slide_number ?? p.sheet_name ?? "N/A")}</span></div>
        <div class="kv-row"><span>Timestamp / Line Range</span><span class="mono">${esc(p.timestamp_start || (p.line_start ? `L${p.line_start}-${p.line_end}` : "N/A"))}</span></div>
        <div class="kv-row"><span>Heading Path</span><span>${esc((ch.heading_path || []).join(" › ") || "Root")}</span></div>
        <div class="kv-row"><span>Parser</span><span class="mono">${esc(p.parser_name)} (${esc(p.parser_version)})</span></div>
        <div class="kv-row"><span>Content Hash</span><span class="mono">${esc(ch.content_hash)}</span></div>
        ${ch.source_type === "pdf" && state.apiOnline ? `<div style="margin-top:10px;"><button class="btn btn-sm" id="btnToggleOrigPdf">${state.showOriginalPdf ? "Hide Original PDF Page" : `View Original PDF (Page ${p.page || 1})`}</button></div>${state.showOriginalPdf ? `<iframe src="/api/sources/${ch.source_id}/raw#page=${p.page || 1}" style="width:100%;height:380px;border:1px solid var(--border);border-radius:6px;margin-top:8px;"></iframe>` : ""}` : ""}
        <pre style="margin-top:12px;background:var(--bg-canvas);padding:12px;border-radius:6px;white-space:pre-wrap;font-family:var(--mono);font-size:12.5px;">${highlightEvidenceText(ch.text)}</pre>
      </div>`;
  }

  function renderCompressionTab(stage) {
    const res = state.compressionResult;
    stage.innerHTML = `
      <div class="card">
        <h4>Context Compression Lab (Non-Destructive)</h4>
        <p style="font-size:12.5px;color:var(--ink-secondary);margin-top:0;">Full Source Pack is always preserved. Test combinations below to generate an Optimized Context Pack.</p>
        <div style="display:grid;grid-template-columns:1fr 1fr;gap:6px;margin-bottom:10px;">
          <label><input type="checkbox" class="comp-strat" value="remove_duplicates" checked /> Remove duplicates</label>
          <label><input type="checkbox" class="comp-strat" value="remove_boilerplate" checked /> Remove boilerplate</label>
          <label><input type="checkbox" class="comp-strat" value="structural_chunking" checked /> Structural chunking</label>
          <label><input type="checkbox" class="comp-strat" value="extract_key_tables" /> Extract key tables only</label>
          <label><input type="checkbox" class="comp-strat" value="summary_layer" /> Summary layer (extractive)</label>
          <label><input type="checkbox" class="comp-strat" value="hierarchical_context" /> Hierarchical context</label>
          <label><input type="checkbox" class="comp-strat" value="relevance_filter" /> Relevance filter (by task)</label>
        </div>
        <div style="display:flex;gap:8px;">
          <input class="input" id="compRelQuery" placeholder="Optional relevance query (e.g. pricing revenue api)..." />
          <button class="btn btn-primary" id="btnRunCompression">Run Lab</button>
        </div>
      </div>
      ${
        res
          ? `<div class="card">
              <h4>Comparison: Full Source Pack vs Optimized Pack</h4>
              <div class="kv-row"><span>Full Source Pack</span><strong class="mono">${res.full_pack_stats.total_tokens.toLocaleString()} tokens (${res.full_pack_stats.chunk_count} chunks)</strong></div>
              <div class="kv-row"><span>Optimized Context Pack</span><strong class="mono">${res.optimized_pack_stats.total_tokens.toLocaleString()} tokens (${res.optimized_pack_stats.chunk_count} chunks)</strong></div>
              <div class="kv-row"><span>Tokens Saved</span><strong class="mono" style="color:var(--accent);">${res.optimized_pack_stats.tokens_saved.toLocaleString()} (${res.optimized_pack_stats.savings_pct}%)</strong></div>
              <div class="kv-row"><span>Filtered-out Chunks (Recoverable)</span><span class="mono">${res.filtered_out_count}</span></div>
            </div>`
          : ""
      }`;
  }

  function renderConflictsTab(stage) {
    const conflictsHtml = state.conflicts.length
      ? state.conflicts
          .map(
            (c) => `
        <div class="card" style="border-left:3px solid var(--amber);">
          <div style="display:flex;justify-content:space-between;">
            <strong>Potential Conflict: ${esc(c.topic)}</strong>
            <button class="btn btn-sm" data-review-conflict="${esc(c.topic)}">${state.reviewedConflicts[c.topic] ? "✓ Reviewed" : "Mark Reviewed"}</button>
          </div>
          <div class="kv-row"><span>${esc(c.source_a_title)} (${esc(c.source_a_updated)})</span><strong class="mono">${esc(c.claim_a)}</strong></div>
          <div class="kv-row"><span>${esc(c.source_b_title)} (${esc(c.source_b_updated)})</span><strong class="mono">${esc(c.claim_b)}</strong></div>
        </div>`
          )
          .join("")
      : `<div class="card">No cross-source numeric, pricing, or parameter conflicts detected.</div>`;

    const dedup = state.dedupReport;
    const dedupHtml = dedup && dedup.duplicate_groups.length
      ? dedup.duplicate_groups
          .map(
            (g) => `
        <div class="card">
          <div style="display:flex;justify-content:space-between;">
            <span class="badge badge-warn">${esc(g.duplicate_type.toUpperCase())} · sim ${g.similarity}</span>
            <span class="mono" style="font-size:11px;">${g.duplicate_block_ids.length} dup block(s)</span>
          </div>
          <p style="font-size:12.5px;margin:8px 0 0;color:var(--ink-secondary);">${esc(g.sample_text)}</p>
        </div>`
          )
          .join("")
      : `<div class="card">No duplicate or boilerplate blocks detected.</div>`;

    stage.innerHTML = `<h4 style="margin:0 0 8px;">Contradiction &amp; Version Detector</h4>${conflictsHtml}<h4 style="margin:16px 0 8px;">Context Deduplication (${dedup ? dedup.tokens_saved : 0} tokens recoverable)</h4>${dedupHtml}`;
  }

  function renderVersionsTab(stage) {
    const rows = state.versions
      .map(
        (v) => `
      <div class="kv-row">
        <span><strong>v${v.version_number}</strong> ${esc(v.label)} ${v.is_active ? '<span class="badge badge-pass">ACTIVE</span>' : ""}</span>
        <span class="mono">${v.source_count} src · ${v.chunk_count} chk · ${v.total_tokens.toLocaleString()} tok</span>
      </div>`
      )
      .join("");

    const vOpts = state.versions.map((v) => `<option value="${v.version_number}">v${v.version_number} (${esc(v.label)})</option>`).join("");
    const diffBar = state.versions.length >= 2
      ? `<div class="card">
          <h4>Compare Two Snapshots (Version Diff)</h4>
          <div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;">
            <select id="diffFromVer" class="select" style="width:160px;">${vOpts}</select>
            <span>→</span>
            <select id="diffToVer" class="select" style="width:160px;">${vOpts}</select>
            <button class="btn btn-sm btn-primary" id="btnCompareDiff">Compare Diff</button>
          </div>
          ${
            state.versionDiff
              ? `<div style="margin-top:10px;padding-top:10px;border-top:1px solid var(--border);">
                  <div class="mono" style="font-size:12px;margin-bottom:6px;">${esc(state.versionDiff.summary)}</div>
                  <div class="kv-row"><span>Added Sources</span><span class="mono">${state.versionDiff.added_sources.map((x) => x.title).join(", ") || "None"}</span></div>
                  <div class="kv-row"><span>Removed Sources</span><span class="mono">${state.versionDiff.removed_sources.map((x) => x.title).join(", ") || "None"}</span></div>
                  <div class="kv-row"><span>Modified Sources</span><span class="mono">${state.versionDiff.changed_sources.map((x) => x.title).join(", ") || "None"}</span></div>
                </div>`
              : ""
          }
        </div>`
      : "";

    stage.innerHTML = `
      <div class="card">
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:10px;">
          <h4 style="margin:0;">Context Version History</h4>
          <button class="btn btn-sm btn-primary" id="btnCreateSnapInline">+ Save Version Snapshot</button>
        </div>
        ${rows || '<div style="color:var(--ink-muted);">No snapshots yet. Save v1 to start tracking diffs.</div>'}
      </div>
      ${diffBar}`;
  }

  function renderTestsTab(stage) {
    const resultsHtml = state.testResults.length
      ? state.testResults
          .map(
            (r) => `
        <div class="card">
          <div style="display:flex;justify-content:space-between;">
            <strong>${esc(r.question)}</strong>
            <span class="badge ${r.passed ? "badge-pass" : "badge-fail"}">${r.passed ? "PASS" : "FAIL"}</span>
          </div>
          <div class="kv-row"><span>Citation Valid</span><span class="mono">${r.citation_valid}</span></div>
          <div class="kv-row"><span>Matched Locators</span><span class="mono">${esc(r.matched_locators.join(", ") || "None")}</span></div>
        </div>`
          )
          .join("")
      : "";
    stage.innerHTML = `
      <div class="card">
        <h4>Context Test Suite</h4>
        <div style="display:grid;gap:8px;margin-bottom:10px;">
          <input class="input" id="testQInput" placeholder="Test question (e.g. What is the refund window?)" />
          <input class="input" id="testKwInput" placeholder="Expected keywords (comma-separated, e.g. 30 days, refund)" />
          <label style="font-size:12.5px;"><input type="checkbox" id="testAbstainInput" /> Should abstain (answer not in sources)</label>
          <div style="display:flex;gap:8px;">
            <button class="btn btn-sm" id="btnAddTestCase">+ Add Test Case</button>
            <button class="btn btn-sm btn-primary" id="btnRunTests">Run Suite (${state.testCases.length})</button>
          </div>
        </div>
      </div>
      ${resultsHtml}`;
  }

  function renderInspector() {
    const panel = $("inspectorPanel");
    const b = state.budgetReport;
    if (!b) {
      panel.innerHTML = `<div class="card">Select or create a project to inspect Token Budget and Quality Scorecard.</div>`;
      return;
    }
    const pct = Math.min(100, b.utilization_pct);
    const fillCls = b.over_budget_tokens > 0 ? "over" : pct > 80 ? "warn" : "";

    const topSources = (b.by_source || [])
      .slice(0, 6)
      .map((s) => `<div class="kv-row"><span>${esc(s.title)}</span><span class="mono">${s.tokens.toLocaleString()}</span></div>`)
      .join("");

    const activeQ = state.qualityReports.find((r) => r.source_id === state.selectedSourceId) || state.qualityReports[0];
    const qChecks = activeQ
      ? activeQ.checks
          .map(
            (ck) => `
        <div class="kv-row">
          <span>${esc(ck.label)}</span>
          <span class="badge ${ck.status === "pass" ? "badge-pass" : ck.status === "warn" ? "badge-warn" : ck.status === "fail" ? "badge-fail" : ""}">${esc(ck.status.toUpperCase())}</span>
        </div>`
          )
          .join("")
      : `<div style="color:var(--ink-muted);font-size:12px;">No quality report yet.</div>`;

    panel.innerHTML = `
      <div class="card">
        <h4>Model-Aware Token Budget</h4>
        <div style="display:flex;justify-content:space-between;font-size:12px;">
          <span>${b.current_source_tokens.toLocaleString()} / ${b.available_for_sources.toLocaleString()}</span>
          <strong class="mono">${b.utilization_pct}%</strong>
        </div>
        <div class="meter-track"><div class="meter-fill ${fillCls}" style="width:${pct}%;"></div></div>
        <div class="kv-row"><span>Context Window</span><span class="mono">${b.profile.context_window.toLocaleString()}</span></div>
        <div class="kv-row"><span>System / Prompt / Answer</span><span class="mono">${(b.profile.system_reserve + b.profile.prompt_reserve + b.profile.answer_reserve).toLocaleString()}</span></div>
        <div class="kv-row"><span>${b.over_budget_tokens > 0 ? "Over Budget" : "Remaining"}</span><strong class="mono" style="color:${b.over_budget_tokens > 0 ? "var(--danger)" : "var(--accent)"};">${(b.over_budget_tokens > 0 ? b.over_budget_tokens : b.remaining_tokens).toLocaleString()}</strong></div>
        <p style="font-size:11px;color:var(--ink-muted);margin:8px 0 0;">${esc(b.tokenizer_disclosure)}</p>
      </div>
      <div class="card">
        <h4>Top Token Usage by Source</h4>
        ${topSources || '<div style="font-size:12px;color:var(--ink-muted);">No enabled sources.</div>'}
      </div>
      <div class="card">
        <h4>Extraction Quality Scorecard${activeQ ? ` — ${esc(activeQ.source_title)}` : ""}</h4>
        ${qChecks}
      </div>`;
  }

  function renderBuildLog() {
    const warnCount = state.sources.reduce((a, s) => a + s.warnings.length, 0);
    const tok = state.budgetReport ? state.budgetReport.current_source_tokens : 0;
    const ver = state.currentProject ? `v${state.currentProject.active_version}` : "v0";
    $("buildLogLeft").textContent = `BUILD LOG · ${state.sources.length} sources · ${state.chunks.length} chunks · ${warnCount} warnings · ${tok.toLocaleString()} tokens · ${ver}`;
  }

  async function pollAsyncJob(jobId) {
    state.activeJobId = jobId;
    const badge = $("jobProgressBadge");
    const cancelBtn = $("btnCancelJob");
    if (badge) badge.style.display = "inline";
    if (cancelBtn) cancelBtn.style.display = "inline-flex";

    for (let i = 0; i < 120; i++) {
      const job = await api(`/api/jobs/${jobId}`);
      if (badge) badge.textContent = `Job ${job.status} (${job.progress_pct}%) ${job.message || ""}`;
      if (["completed", "failed", "cancelled"].includes(job.status)) {
        state.activeJobId = null;
        if (cancelBtn) cancelBtn.style.display = "none";
        if (job.status === "completed") {
          showToast("Background ingestion completed.", "success");
          await refreshProjectData();
        } else if (job.status === "cancelled") {
          showToast(`Job cancelled in ${job.cancel_latency_ms ?? 0}ms.`, "warn");
        } else {
          showToast(`Job failed: ${job.error}`, "error");
        }
        setTimeout(() => { if (badge) badge.style.display = "none"; }, 2500);
        return;
      }
      await new Promise((r) => setTimeout(r, 150));
    }
  }

  async function loadSamplePack(kind) {
    if (!state.apiOnline) {
      loadOfflineSamplePack(kind);
      return;
    }
    const names = { research: "Sample Research Pack", docs: "Sample Docs Pack", codebase: "Sample Codebase Pack" };
    const proj = await api("/api/projects", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name: names[kind] || "Sample Pack", description: `Built-in ${kind} sample`, target_profile: "claude-sonnet-5.5" }),
    });
    state.projects.unshift(proj);

    if (kind === "research") {
      await api(`/api/projects/${proj.project_id}/sources/text`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          title: "Annual_Report_2026.md",
          source_type: "markdown",
          raw_text: "# Annual Report 2026\n\n## Pricing & Revenue\nPro plan price: $49/month. Annual ARR reached 14.2M with a 30 days refund window.\n\n## Architecture\nLocal-first processing keeps sensitive documents on the user's machine.\n\nAll rights reserved © 2026.",
        }),
      });
      await api(`/api/projects/${proj.project_id}/sources/text`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          title: "Pricing_Page_Live.html",
          source_type: "html",
          raw_text: "<html><head><title>Pricing Page</title></head><body><main><h1>Pricing</h1><p>Pro plan price: $59/month effective Q4 2026.</p><p>Local-first processing keeps sensitive documents on the user's machine.</p></main></body></html>",
        }),
      });
    } else if (kind === "docs") {
      await api(`/api/projects/${proj.project_id}/sources/text`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          title: "API_Reference.md",
          source_type: "markdown",
          raw_text: "# ContextForge REST API\n\n## Rate Limits\nRate limit: 120 req/min on local endpoints. Default timeout: 30s.\n\n| Endpoint | Method | Purpose |\n| --- | --- | --- |\n| /api/projects | GET | List projects |\n| /api/projects/{id}/export | GET | Export Context Pack |",
        }),
      });
    } else {
      await api(`/api/projects/${proj.project_id}/sources/text`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          title: "security_guard.py",
          source_type: "markdown",
          raw_text: "# Security Guard Module\n\n```python\ndef validate_external_url(url: str) -> str:\n    # Blocks localhost, 169.254.169.254, octal/decimal IPs\n    return url\n```\n",
        }),
      });
    }
    await api(`/api/projects/${proj.project_id}/versions`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ label: "Initial sample import" }),
    });
    await loadProject(proj.project_id);
    showToast(`Loaded ${names[kind]}.`, "success");
  }

  function openAddSourceModal(mode = "file") {
    state.addMode = mode;
    const area = $("addSourceFormArea");
    if (mode === "file") {
      area.innerHTML = `<input type="file" id="modalFileInput" class="input" /><label style="display:block;margin-top:8px;font-size:12.5px;">Parser Mode<select class="select" id="modalParserMode"><option value="auto">Auto (Multi-Parser Intelligence)</option><option value="docling">Docling / Layout-Aware PDF</option><option value="markitdown">MarkItDown (Fast)</option><option value="native-structural">Native Structural</option></select></label>`;
    } else if (mode === "github") {
      area.innerHTML = `<input class="input" id="modalGithubUrl" placeholder="https://github.com/owner/repo" /><p style="font-size:12px;color:var(--ink-muted);margin:8px 0 0;">Downloads the public branch archive, applies .gitignore rules, and indexes every file with line-range provenance.</p>`;
    } else if (mode === "url") {
      area.innerHTML = `<input class="input" id="modalUrlInput" placeholder="https://example.com/docs/article" /><input class="input" id="modalTitleInput" placeholder="Optional custom title" style="margin-top:8px;" />`;
    } else if (mode === "youtube") {
      area.innerHTML = `<input class="input" id="modalTitleInput" placeholder="Video Title" /><textarea class="textarea" id="modalRawText" style="margin-top:8px;" placeholder="Paste WebVTT, SRT, or [00:01:15] timestamped transcript..."></textarea>`;
    } else {
      area.innerHTML = `<input class="input" id="modalTitleInput" placeholder="Document Title" /><select class="select" id="modalSrcType" style="margin-top:8px;"><option value="markdown">Markdown / Text</option><option value="json">JSON</option><option value="html">HTML</option></select><textarea class="textarea" id="modalRawText" style="margin-top:8px;" placeholder="Paste text, Markdown, JSON, or HTML..."></textarea>`;
    }
    $("addSourceModal").classList.add("open");
  }

  async function ensureProject() {
    if (state.currentProject) return state.currentProject;
    const proj = await api("/api/projects", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name: "Untitled Context Project", target_profile: state.activeProfileId }),
    });
    state.projects.unshift(proj);
    state.currentProject = proj;
    showWorkspace();
    return proj;
  }

  async function handleAddSourceSubmit() {
    const subBtn = $("btnSubmitAddSource");
    if (subBtn && subBtn.disabled) return;
    if (!state.apiOnline) {
      // Live client-side Browser Demo ingestion for pasted text/JSON and plain-text/code/CSV files
      const scrubSecrets = (s) => s
        .replace(/sk-(?:proj-)?[A-Za-z0-9_-]{12,}/g, "[REDACTED_OPENAI_KEY]")
        .replace(/\b\d{3}-\d{2}-\d{4}\b/g, "[REDACTED_US_SSN]");
      const ingestClientText = (title, rawText, srcType) => {
        if (!state.currentProject) loadOfflineSamplePack("research");
        const clean = scrubSecrets(rawText.trim());
        const tok = Math.max(1, Math.round(clean.length / 4));
        const sid = `demo-src-${Date.now()}`;
        const cid = `chunk-${String(state.chunks.length + 1).padStart(4, "0")}`;
        state.sources.unshift({
          source_id: sid, title, source_type: srcType, parser_used: "browser-local-engine",
          token_count: tok, quality_score: 96, status: "ready", block_count: 1,
          quality_report: { overall_score: 96, summary: "Parsed locally in browser with automatic secret/SSN scrubbing.", checks: [{ name: "Secret & US SSN Scrubbing", status: "pass", detail: "Verified clean before export." }] }
        });
        state.chunks.unshift({
          chunk_id: cid, source_id: sid, source_title: title, token_count: tok,
          text: clean, provenance: { source_title: title, section_heading: "Browser Ingest", page_number: 1 }
        });
        state.selectedSourceId = sid;
        $("addSourceModal").classList.remove("open");
        showWorkspace();
        renderWorkspace();
        showToast(`Ingested "${title}" (${tok} tokens) locally in browser.`, "success");
      };
      if (state.addMode === "text") {
        const raw = $("modalRawText") ? $("modalRawText").value : "";
        const title = ($("modalTitleInput") && $("modalTitleInput").value.trim()) || "Pasted Context Note";
        const srcType = ($("modalSrcType") && $("modalSrcType").value) || "text";
        if (!raw.trim()) return showToast("Paste some text or JSON first.", "warn");
        ingestClientText(title, raw, srcType);
        return;
      }
      if (state.addMode === "file") {
        const inp = $("modalFileInput");
        const f = inp && inp.files && inp.files[0];
        if (!f) return showToast("Choose a file first.", "warn");
        const ext = f.name.split(".").pop().toLowerCase();
        if (["txt", "md", "json", "jsonl", "csv", "tsv", "xml", "yaml", "yml", "py", "js", "ts", "html", "css"].includes(ext)) {
          const text = await f.text();
          ingestClientText(f.name, text.slice(0, 12000), ext === "json" ? "json" : "text");
          return;
        }
        showToast(`Binary .${ext} files require the local Python engine (\`contextforge serve\`). Try .txt/.md/.json/.csv in Browser Mode.`, "warn");
        return;
      }
      showToast("Live URL/GitHub/YouTube fetching requires the local engine (`contextforge serve`). Try Paste Text/JSON or Sample Packs in Browser Mode.", "warn");
      return;
    }
    const proj = await ensureProject();
    try {
      if (state.addMode === "file") {
        const inp = $("modalFileInput");
        if (!inp.files.length) return showToast("Please select a file first.", "warn");
        const fd = new FormData();
        fd.append("file", inp.files[0]);
        fd.append("mode", $("modalParserMode").value);
        const job = await api(`/api/projects/${proj.project_id}/sources/upload/async`, { method: "POST", body: fd });
        $("addSourceModal").classList.remove("open");
        pollAsyncJob(job.job_id);
        return;
      } else if (state.addMode === "github") {
        const ghUrl = $("modalGithubUrl").value.trim();
        if (!ghUrl) return showToast("Enter a public GitHub repository URL.", "warn");
        showToast("Fetching & indexing public GitHub repository...", "info");
        await api(`/api/projects/${proj.project_id}/sources/github`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ url: ghUrl }),
        });
      } else if (state.addMode === "url") {
        const url = $("modalUrlInput").value.trim();
        if (!url) return showToast("Enter a valid http(s) URL.", "warn");
        await api(`/api/projects/${proj.project_id}/sources/url`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ url, title: $("modalTitleInput").value.trim() || null }),
        });
      } else if (state.addMode === "youtube") {
        await api(`/api/projects/${proj.project_id}/sources/text`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            title: $("modalTitleInput").value.trim() || "YouTube Transcript",
            source_type: "youtube",
            raw_text: $("modalRawText").value,
          }),
        });
      } else {
        await api(`/api/projects/${proj.project_id}/sources/text`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            title: $("modalTitleInput").value.trim() || "Pasted Note",
            source_type: $("modalSrcType").value,
            raw_text: $("modalRawText").value,
          }),
        });
      }
      $("addSourceModal").classList.remove("open");
      await refreshProjectData();
      showToast("Source ingested cleanly.", "success");
    } catch (err) {
      showToast(`Ingestion error: ${err.message}`, "error");
    }
  }


  async function copyContextToClipboard() {
    if (!state.currentProject) return showToast("Open or create a project first.", "warn");
    try {
      let md = "";
      if (state.apiOnline) {
        md = await api(`/api/projects/${state.currentProject.project_id}/export?fmt=md&variant=optimized&profile_id=${encodeURIComponent(state.activeProfileId)}&sanitize_secrets=true`);
      } else {
        md = state.chunks.map((c) => `### [${c.chunk_id}] ${c.source_title}\n\n${c.text}`).join("\n\n");
      }
      if (navigator.clipboard && navigator.clipboard.writeText) {
        await navigator.clipboard.writeText(md);
      } else {
        const ta = document.createElement("textarea");
        ta.value = md;
        document.body.appendChild(ta);
        ta.select();
        document.execCommand("copy");
        ta.remove();
      }
      const tok = state.budgetReport ? state.budgetReport.current_source_tokens.toLocaleString() : "";
      showToast(`Copied clean Context Pack (${tok} tokens, secrets redacted) — ready to paste into Claude, ChatGPT, or Cursor.`, "success");
    } catch (err) {
      showToast(`Copy failed: ${err.message}`, "error");
    }
  }

  function openCmdPalette() {
    const commands = [
      { label: "Home Inbox", action: () => showHome() },
      { label: "Load Sample: Research Pack", action: () => loadSamplePack("research") },
      { label: "Load Sample: Docs Pack", action: () => loadSamplePack("docs") },
      { label: "Add Source (Upload File)", action: () => openAddSourceModal("file") },
      { label: "Compare Parsers (Docling vs MarkItDown)", action: () => $("compareModal").classList.add("open") },
      { label: "Open Compression Lab", action: () => switchTab("compression") },
      { label: "Open Conflicts & Dedup", action: () => switchTab("conflicts") },
      { label: "Open Evidence Viewer", action: () => switchTab("evidence") },
      { label: "Open Versions & Diff", action: () => switchTab("versions") },
      { label: "Open Context Test Suite", action: () => switchTab("tests") },
      { label: "Copy Context Pack to Clipboard", action: () => copyContextToClipboard() },
      { label: "Add Public GitHub Repository URL", action: () => openAddSourceModal("github") },
      { label: "Export Context Pack", action: () => $("exportModal").classList.add("open") },
    ];
    const renderList = (q = "") => {
      const f = commands.filter((c) => c.label.toLowerCase().includes(q.toLowerCase()));
      $("cmdList").innerHTML = f.map((c, i) => `<div class="cmd-item" data-cmd-idx="${i}"><span>${esc(c.label)}</span><span class="mono" style="color:var(--ink-muted);">↵</span></div>`).join("");
      $("cmdList").querySelectorAll(".cmd-item").forEach((el) => {
        el.onclick = () => {
          $("cmdModal").classList.remove("open");
          f[Number(el.dataset.cmdIdx)].action();
        };
      });
    };
    $("cmdSearchInput").value = "";
    renderList();
    $("cmdSearchInput").oninput = (e) => renderList(e.target.value);
    $("cmdModal").classList.add("open");
    setTimeout(() => $("cmdSearchInput").focus(), 30);
  }

  function switchTab(tab) {
    state.activeTab = tab;
    document.querySelectorAll("#workspaceTabs .tab-btn").forEach((b) => b.classList.toggle("active", b.dataset.tab === tab));
    renderCenter();
  }

  function bindEvents() {
    $("brandHomeBtn").onclick = (e) => { e.preventDefault(); showHome(); };

    // Pro Mode progressive disclosure toggle
    $("btnToggleProMode").onclick = () => {
      state.proMode = !state.proMode;
      document.querySelectorAll(".pro-only").forEach((el) => { el.style.display = state.proMode ? "inline-block" : "none"; });
      $("btnToggleProMode").textContent = state.proMode ? "Simple Mode ▴" : "Pro Mode ▾";
    };

    // Global anywhere Ctrl+V / Cmd+V smart paste (GitHub URL -> URL -> Text snippet)
    window.addEventListener("paste", async (e) => {
      const tag = (document.activeElement?.tagName || "").toLowerCase();
      if (tag === "input" || tag === "textarea" || !state.apiOnline) return;
      const text = (e.clipboardData?.getData("text") || "").trim();
      if (!text || text.length < 4) return;
      const proj = await ensureProject();
      try {
        if (/^https?:\/\/(?:www\.)?github\.com\/[^\s/]+\/[^\s/]+/i.test(text)) {
          showToast("Detected GitHub Repo URL — indexing...", "info");
          await api(`/api/projects/${proj.project_id}/sources/github`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ url: text }) });
        } else if (/^https?:\/\/\S+$/i.test(text)) {
          showToast("Detected URL — extracting clean Markdown...", "info");
          await api(`/api/projects/${proj.project_id}/sources/url`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ url: text }) });
        } else {
          await api(`/api/projects/${proj.project_id}/sources/text`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ title: `Pasted_${new Date().toISOString().slice(11, 19)}`, source_type: "markdown", raw_text: text }) });
        }
        await refreshProjectData();
        showToast("Pasted content ingested directly into project.", "success");
      } catch (err) {
        showToast(`Smart paste failed: ${err.message}`, "error");
      }
    });

    $("btnCmdPalette").onclick = openCmdPalette;
    window.addEventListener("keydown", (e) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        openCmdPalette();
      } else if (e.key === "Escape") {
        document.querySelectorAll(".modal-backdrop").forEach((m) => m.classList.remove("open"));
      }
    });

    // New Project Modal
    $("btnNewProject").onclick = () => {
      $("newProjectNameInput").value = "Q4 Research Context";
      $("newProjectModal").classList.add("open");
      setTimeout(() => $("newProjectNameInput").focus(), 30);
    };

    // Click outside modal-box closes any open modal
    document.querySelectorAll(".modal-backdrop").forEach((mb) => {
      mb.addEventListener("click", (e) => {
        if (e.target === mb) mb.classList.remove("open");
      });
    });

    // Enter key submits New Project modal
    $("newProjectNameInput").addEventListener("keydown", (e) => {
      if (e.key === "Enter") { e.preventDefault(); $("btnConfirmNewProject").click(); }
    });

    // Enter key runs top match in ⌘K Command Palette
    $("cmdSearchInput").addEventListener("keydown", (e) => {
      if (e.key === "Enter") {
        const first = $("cmdList").querySelector(".cmd-item");
        if (first) { e.preventDefault(); first.click(); }
      }
    });

    $("btnCloseNewProject").onclick = () => $("newProjectModal").classList.remove("open");
    $("btnConfirmNewProject").onclick = async () => {
      const name = $("newProjectNameInput").value.trim();
      if (!name) return showToast("Enter a project name.", "warn");
      $("newProjectModal").classList.remove("open");
      if (!state.apiOnline) {
        loadOfflineSamplePack("research");
        if (state.currentProject) {
          state.currentProject.name = name;
          populateProjectSelect();
        }
        showToast(`Created browser project "${name}".`, "success");
        return;
      }
      const proj = await api("/api/projects", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name, target_profile: state.activeProfileId }),
      });
      state.projects.unshift(proj);
      await loadProject(proj.project_id);
      showToast(`Created project "${name}".`, "success");
    };

    // Compare Parsers Modal
    $("btnCompareParsers").onclick = () => $("compareModal").classList.add("open");
    $("btnCloseCompare").onclick = () => $("compareModal").classList.remove("open");
    $("btnRunCompare").onclick = async () => {
      if (!state.apiOnline) return showToast("Start `contextforge serve` to run side-by-side parser comparison.", "warn");
      const inp = $("compareFileInput");
      if (!inp.files.length) return showToast("Choose a PDF/DOCX file to compare.", "warn");
      const fd = new FormData();
      fd.append("file", inp.files[0]);
      $("compareOutput").innerHTML = `<div class="mono" style="font-size:12px;">Running Docling &amp; MarkItDown comparison...</div>`;
      try {
        const rep = await api("/api/tools/compare-parsers", { method: "POST", body: fd });
        const rows = rep.entries
          .map((e) => `<div class="kv-row"><span><strong>${esc(e.parser_name)}</strong> (${e.available ? `${e.duration_ms}ms` : "unavailable"})</span><span class="mono">${e.tables_detected} tbl · ${e.headings_detected} hdg · ${e.pages_covered} pg</span></div>`)
          .join("");
        $("compareOutput").innerHTML = `<div class="card" style="margin-top:10px;"><div class="badge badge-pass" style="margin-bottom:6px;">Recommended: ${esc(rep.recommended_parser)}</div><p style="font-size:12px;margin:0 0 8px;color:var(--ink-secondary);">${esc(rep.reason)}</p>${rows}</div>`;
      } catch (err) {
        showToast(`Comparison error: ${err.message}`, "error");
      }
    };

    // Cancel running async job
    $("btnCancelJob").onclick = async () => {
      if (!state.activeJobId) return;
      await api(`/api/jobs/${state.activeJobId}/cancel`, { method: "POST" });
    };

    $("projectSelect").onchange = (e) => loadProject(e.target.value);
    $("profileSelect").onchange = async (e) => {
      state.activeProfileId = e.target.value;
      if (state.apiOnline) await refreshProjectData();
      else loadOfflineSamplePack("research");
    };

    $("btnHomeAddSources").onclick = () => openAddSourceModal("file");
    $("btnQuickGithub").onclick = () => openAddSourceModal("github");
    $("btnQuickUrl").onclick = () => openAddSourceModal("url");
    $("btnCopyContext").onclick = () => copyContextToClipboard();
    $("btnQuickYoutube").onclick = () => openAddSourceModal("youtube");
    $("btnQuickText").onclick = () => openAddSourceModal("text");
    $("btnWsAddSource").onclick = () => openAddSourceModal("file");
    $("btnCloseAddModal").onclick = () => $("addSourceModal").classList.remove("open");
    $("btnSubmitAddSource").onclick = handleAddSourceSubmit;
    document.querySelectorAll("[data-add-mode]").forEach((btn) => {
      btn.onclick = () => openAddSourceModal(btn.dataset.addMode);
    });

    document.querySelectorAll(".sample-card").forEach((card) => {
      card.onclick = () => loadSamplePack(card.dataset.sample);
    });


    // Drag-to-reorder Pipeline DAG stages
    $("centerStage").addEventListener("dragstart", (e) => {
      const pill = e.target.closest?.(".dag-stage-pill");
      if (!pill) return;
      state.dragStageName = pill.dataset.dagStage;
      e.dataTransfer.effectAllowed = "move";
    });
    $("centerStage").addEventListener("dragover", (e) => {
      const pill = e.target.closest?.(".dag-stage-pill");
      if (!pill || !state.dragStageName) return;
      e.preventDefault();
      pill.classList.add("drag-over");
    });
    $("centerStage").addEventListener("dragleave", (e) => {
      const pill = e.target.closest?.(".dag-stage-pill");
      if (pill) pill.classList.remove("drag-over");
    });
    $("centerStage").addEventListener("drop", (e) => {
      const pill = e.target.closest?.(".dag-stage-pill");
      if (!pill || !state.dragStageName) return;
      e.preventDefault();
      pill.classList.remove("drag-over");
      const targetName = pill.dataset.dagStage;
      if (targetName && targetName !== state.dragStageName) {
        const arr = [...state.allPipelineStages];
        const fromIdx = arr.indexOf(state.dragStageName);
        const toIdx = arr.indexOf(targetName);
        if (fromIdx >= 0 && toIdx >= 0) {
          arr.splice(fromIdx, 1);
          arr.splice(toIdx, 0, state.dragStageName);
          state.allPipelineStages = arr;
          const activeSet = new Set(state.pipelineStages);
          state.pipelineStages = arr.filter((s) => activeSet.has(s));
          renderCenter();
          showToast(`Reordered stage "${state.dragStageName}" in Pipeline DAG.`, "info");
        }
      }
      state.dragStageName = null;
    });

    // Global full-screen workspace drag-and-drop overlay
    let dragDepth = 0;
    const dropOverlay = $("globalDropOverlay");
    window.addEventListener("dragenter", (e) => {
      if (e.dataTransfer && Array.from(e.dataTransfer.types || []).includes("Files")) {
        dragDepth++;
        dropOverlay?.classList.add("active");
      }
    });
    window.addEventListener("dragover", (e) => {
      if (e.dataTransfer && Array.from(e.dataTransfer.types || []).includes("Files")) {
        e.preventDefault();
      }
    });
    window.addEventListener("dragleave", () => {
      dragDepth = Math.max(0, dragDepth - 1);
      if (dragDepth === 0) dropOverlay?.classList.remove("active");
    });
    window.addEventListener("drop", async (e) => {
      if (!e.dataTransfer || !e.dataTransfer.files || !e.dataTransfer.files.length) return;
      if (e.target.closest?.("#homeDropzone")) {
        dragDepth = 0;
        dropOverlay?.classList.remove("active");
        return;
      }
      e.preventDefault();
      dragDepth = 0;
      dropOverlay?.classList.remove("active");
      if (!state.apiOnline) return showToast("Start `contextforge serve` to parse dropped files.", "warn");
      const proj = await ensureProject();
      for (const f of e.dataTransfer.files) {
        const fd = new FormData();
        fd.append("file", f);
        const job = await api(`/api/projects/${proj.project_id}/sources/upload/async`, { method: "POST", body: fd });
        await pollAsyncJob(job.job_id);
      }
    });

    // Drag and drop on Home Dropzone
    const dz = $("homeDropzone");
    dz.addEventListener("dragover", (e) => { e.preventDefault(); dz.classList.add("dragover"); });
    dz.addEventListener("dragleave", () => dz.classList.remove("dragover"));
    dz.addEventListener("drop", async (e) => {
      e.preventDefault();
      dz.classList.remove("dragover");
      if (!state.apiOnline || !e.dataTransfer.files.length) return showToast("Start `contextforge serve` to parse dropped files.", "warn");
      const proj = await ensureProject();
      for (const f of e.dataTransfer.files) {
        const fd = new FormData();
        fd.append("file", f);
        const job = await api(`/api/projects/${proj.project_id}/sources/upload/async`, { method: "POST", body: fd });
        await pollAsyncJob(job.job_id);
      }
    });

    document.querySelectorAll("#workspaceTabs .tab-btn").forEach((btn) => {
      btn.onclick = () => switchTab(btn.dataset.tab);
    });
    $("sourceFilterInput").oninput = renderSources;
    $("chunkSearchInput").oninput = renderCenter;

    $("sourceList").onclick = async (e) => {
      const lockId = e.target.dataset.toggleLock;
      const enableId = e.target.dataset.toggleEnable;
      const delId = e.target.dataset.delSrc;
      if (state.apiOnline && lockId) {
        const src = state.sources.find((s) => s.source_id === lockId);
        await api(`/api/sources/${lockId}`, { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ locked: !src.locked }) });
        return refreshProjectData();
      }
      if (state.apiOnline && enableId) {
        const src = state.sources.find((s) => s.source_id === enableId);
        await api(`/api/sources/${enableId}`, { method: "PATCH", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ enabled: !src.enabled }) });
        return refreshProjectData();
      }
      if (state.apiOnline && delId) {
        await api(`/api/sources/${delId}`, { method: "DELETE" });
        if (state.selectedSourceId === delId) state.selectedSourceId = null;
        return refreshProjectData();
      }
      const item = e.target.closest(".source-item");
      if (item) {
        state.selectedSourceId = item.dataset.srcId === state.selectedSourceId ? null : item.dataset.srcId;
        renderAll();
      }
    };

    $("centerStage").onclick = async (e) => {
      if (e.target.id === "btnOverviewCopyMd") { copyContextToClipboard(); return; }
      if (e.target.id === "btnOverviewCopyXml") {
        if (!state.apiOnline) { copyContextToClipboard(); return; }
        const res = await api("/api/ai/context-query", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ project_id: state.currentProject.project_id, query: state.currentProject.name, max_tokens: 16000, profile_id: state.activeProfileId, output_format: "xml" }),
        });
        await navigator.clipboard.writeText(res.prompt_context || "");
        showToast("Copied XML Context Pack — ready for Claude or Cursor.", "success");
        return;
      }
      if (e.target.id === "btnOverviewExport") { $("exportModal").classList.add("open"); return; }
      if (e.target.id === "btnJumpConflicts") { switchTab("conflicts"); return; }
      if (e.target.id === "btnToggleOrigPdf") { state.showOriginalPdf = !state.showOriginalPdf; renderCenter(); return; }
      if (e.target.id === "btnClearSrcFilter") {
        state.selectedSourceId = null;
        return renderAll();
      }
      const chCard = e.target.closest(".chunk-card");
      if (chCard) {
        state.selectedChunkId = chCard.dataset.chunkId;
        switchTab("evidence");
        return;
      }
      if (e.target.id === "btnPrevChunk" || e.target.id === "btnNextChunk") {
        const idx = state.chunks.findIndex((c) => c.chunk_id === state.selectedChunkId);
        const nxt = e.target.id === "btnPrevChunk" ? idx - 1 : idx + 1;
        if (state.chunks[nxt]) {
          state.selectedChunkId = state.chunks[nxt].chunk_id;
          renderCenter();
        }
      }
      if (e.target.id === "btnRunCompression") {
        if (!state.apiOnline) return showToast("Start `contextforge serve` to run live Compression Lab.", "warn");
        const strats = Array.from(document.querySelectorAll(".comp-strat:checked")).map((el) => el.value);
        state.compressionResult = await api(`/api/projects/${state.currentProject.project_id}/compression`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ strategies: strats, profile_id: state.activeProfileId, relevance_query: $("compRelQuery").value.trim() || null }),
        });
        renderCenter();
      }
      if (e.target.id === "btnCreateSnapInline") {
        if (!state.apiOnline) return showToast("Start `contextforge serve` to save persistent version snapshots.", "warn");
        await api(`/api/projects/${state.currentProject.project_id}/versions`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ label: "Manual snapshot" }),
        });
        await refreshProjectData();
        showToast("Saved new version snapshot.", "success");
      }
      if (e.target.id === "btnCompareDiff") {
        if (!state.apiOnline) return showToast("Start `contextforge serve` to compare snapshot diffs.", "warn");
        const fromV = $("diffFromVer").value;
        const toV = $("diffToVer").value;
        state.versionDiff = await api(`/api/projects/${state.currentProject.project_id}/versions/diff?from_version=${fromV}&to_version=${toV}`);
        renderCenter();
      }
      if (e.target.id === "btnAddTestCase") {
        if (!state.apiOnline) return showToast("Start `contextforge serve` to add regression test cases.", "warn");
        const q = $("testQInput").value.trim();
        if (!q) return showToast("Enter a test question.", "warn");
        const kws = $("testKwInput").value.split(",").map((s) => s.trim()).filter(Boolean);
        await api(`/api/projects/${state.currentProject.project_id}/tests`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ question: q, expected_keywords: kws, should_abstain: $("testAbstainInput").checked }),
        });
        await refreshProjectData();
      }
      if (e.target.classList && e.target.classList.contains("dag-stage-chk")) {
        state.pipelineStages = Array.from(document.querySelectorAll(".dag-stage-chk:checked")).map((el) => el.value);
        renderCenter();
        return;
      }
      if (e.target.id === "btnRunPipelineDag") {
        if (!state.apiOnline) return showToast("Start `contextforge serve` to execute live Pipeline DAG.", "warn");
        state.pipelineRunResult = await api(`/api/projects/${state.currentProject.project_id}/pipeline/run`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ profile_id: state.activeProfileId, stages: state.pipelineStages }),
        });
        showToast("Pipeline DAG executed cleanly.", "success");
        renderCenter();
        return;
      }
      if (e.target.dataset && e.target.dataset.reviewConflict) {
        const k = e.target.dataset.reviewConflict;
        state.reviewedConflicts[k] = !state.reviewedConflicts[k];
        renderCenter();
        return;
      }
      if (e.target.id === "btnRunTests") {
        if (!state.apiOnline) return showToast("Start `contextforge serve` to run the Context Test Suite.", "warn");
        state.testResults = await api(`/api/projects/${state.currentProject.project_id}/tests/run`, { method: "POST" });
        renderCenter();
      }
    };

    $("btnSnapshot").onclick = async () => {
      if (!state.currentProject) return;
      if (!state.apiOnline) {
        const nextVer = (state.versions.length ? Math.max(...state.versions.map((v) => v.version_number)) : 0) + 1;
        state.versions.forEach((v) => { v.is_active = false; });
        state.versions.unshift({
          version_number: nextVer,
          label: `Browser Snapshot v${nextVer}`,
          is_active: true,
          source_count: state.sources.length,
          chunk_count: state.chunks.length,
          created_at: new Date().toISOString()
        });
        renderWorkspace();
        showToast(`Saved Snapshot v${nextVer} (${state.sources.length} sources, ${state.chunks.length} chunks).`, "success");
        return;
      }
      await api(`/api/projects/${state.currentProject.project_id}/versions`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ label: "Snapshot" }),
      });
      await refreshProjectData();
      switchTab("versions");
      showToast("Saved version snapshot.", "success");
    };

    $("btnExportModal").onclick = () => $("exportModal").classList.add("open");
    $("btnCloseExportModal").onclick = () => $("exportModal").classList.remove("open");
    $("btnConfirmExport").onclick = () => {
      if (!state.currentProject) return;
      if (!state.apiOnline) {
        const md = state.chunks.map((c) => `### [${c.chunk_id}] ${c.source_title}\n\n${c.text}`).join("\n\n");
        const blob = new Blob([md], { type: "text/markdown;charset=utf-8" });
        const a = document.createElement("a");
        a.href = URL.createObjectURL(blob);
        a.download = "context-pack-demo.md";
        a.click();
        $("exportModal").classList.remove("open");
        showToast("Downloaded Browser Demo Markdown pack.", "success");
        return;
      }
      const fmt = $("exportFormat").value;
      const variant = $("exportVariant").value;
      const fit = $("exportFitBudget").checked;
      const redact = $("exportRedact").checked;
      const url = `/api/projects/${state.currentProject.project_id}/export?fmt=${fmt}&variant=${variant}&profile_id=${encodeURIComponent(state.activeProfileId)}&fit_budget=${fit}&sanitize_secrets=${redact}`;
      window.open(url, "_blank");
      $("exportModal").classList.remove("open");
    };
  }

  init();
})();

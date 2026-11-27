/* Shared Local-First Interactive Engine for ContextForge Standalone SEO Tool Pages */
window.ContextForgeTool = (() => {
  const PROFILES = {
    "claude-sonnet-5.5": { name: "Claude Sonnet 5.5 (1M)", window: 1000000, cpt: 3.8 },
    "gpt-6.2": { name: "GPT-6.2 Astra / Sol (1M)", window: 1050000, cpt: 4.0 },
    "gemini-4-neon": { name: "Gemini 4 Neon (1M)", window: 1000000, cpt: 4.0 },
    "llama-3-local-8k": { name: "Local Ollama / Llama 3 (8K)", window: 8192, cpt: 3.7 },
  };

  function estimateTokens(text, profileId = "claude-sonnet-5.5") {
    if (!text) return 0;
    const p = PROFILES[profileId] || PROFILES["claude-sonnet-5.5"];
    const cjk = (text.match(/[\u4e00-\u9fff\u3040-\u30ff\uac00-\ud7af]/g) || []).length;
    const other = Math.max(0, text.length - cjk);
    return Math.max(1, Math.ceil(cjk * 1.45 + other / p.cpt));
  }

  function downloadText(filename, content, mime = "text/plain;charset=utf-8") {
    const blob = new Blob([content], { type: mime });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob);
    a.download = filename;
    a.click();
    URL.revokeObjectURL(a.href);
  }

  function chunkText(text, maxTokens = 400) {
    const paras = text.split(/\n{2,}/).map((s) => s.trim()).filter(Boolean);
    const chunks = [];
    let cur = [];
    let curTok = 0;
    for (const p of paras) {
      const t = estimateTokens(p);
      if (cur.length && curTok + t > maxTokens) {
        chunks.push({ index: chunks.length + 1, tokens: curTok, text: cur.join("\n\n") });
        cur = [];
        curTok = 0;
      }
      cur.push(p);
      curTok += t;
    }
    if (cur.length) chunks.push({ index: chunks.length + 1, tokens: curTok, text: cur.join("\n\n") });
    return chunks;
  }

  function parseVttSrt(raw) {
    const lines = raw.replace(/\r\n/g, "\n").split("\n");
    const out = [];
    const cueRe = /^(\d{1,2}:\d{2}(?::\d{2})?(?:[.,]\d{1,3})?)\s*-->\s*(\d{1,2}:\d{2}(?::\d{2})?(?:[.,]\d{1,3})?)/;
    for (let i = 0; i < lines.length; i++) {
      const m = lines[i].trim().match(cueRe);
      if (m) {
        const start = m[1].replace(",", ".");
        const body = [];
        i++;
        while (i < lines.length && lines[i].trim()) {
          body.push(lines[i].trim().replace(/<[^>]+>/g, ""));
          i++;
        }
        if (body.length) out.push(`- **[${start}]** ${body.join(" ")}`);
      }
    }
    return out.length ? out.join("\n") : raw;
  }

  async function convertFileViaLocalApi(file, mode = "auto") {
    const projRes = await fetch("/api/projects", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name: `QuickTool: ${file.name}` }),
    });
    if (!projRes.ok) throw new Error("Local server not running. Run `contextforge serve` for full PDF/DOCX parsing.");
    const proj = await projRes.json();
    const fd = new FormData();
    fd.append("file", file);
    fd.append("mode", mode);
    const up = await fetch(`/api/projects/${proj.project_id}/sources/upload`, { method: "POST", body: fd });
    if (!up.ok) throw new Error(await up.text());
    const md = await fetch(`/api/projects/${proj.project_id}/export?fmt=md`).then((r) => r.text());
    const q = await fetch(`/api/projects/${proj.project_id}/quality`).then((r) => r.json());
    return { projectId: proj.project_id, markdown: md, quality: q[0] || null };
  }

  async function convertUrlViaLocalApi(url) {
    const projRes = await fetch("/api/projects", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name: `URL: ${url}` }),
    });
    if (!projRes.ok) throw new Error("Local server not running. Start `contextforge serve` to fetch live URLs safely.");
    const proj = await projRes.json();
    const res = await fetch(`/api/projects/${proj.project_id}/sources/url`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ url }),
    });
    if (!res.ok) throw new Error(await res.text());
    const md = await fetch(`/api/projects/${proj.project_id}/export?fmt=md`).then((r) => r.text());
    return { projectId: proj.project_id, markdown: md };
  }

  return { PROFILES, estimateTokens, downloadText, chunkText, parseVttSrt, convertFileViaLocalApi, convertUrlViaLocalApi };
})();

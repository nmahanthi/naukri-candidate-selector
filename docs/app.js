/* Browser-only controller with localStorage persistence and client-side PDF/DOCX/XLSX/CSV parsing */
(function () {
  "use strict";

  const E = window.NaukriEngine;
  const STORAGE_KEY = "naukri_selector_pages_v1";

  const state = {
    jobs: [],
    activeJob: null,
    mustSkills: [],
    niceSkills: [],
    candidates: [],
    evaluations: [],
    decisionFilter: "all",
    checkedIds: new Set(),
    drawerCandidateId: null,
    settings: { llm_provider: "gemini", llm_model: "gemini-2.5-flash", llm_api_key: "" },
  };

  const $ = (id) => document.getElementById(id);

  function showToast(msg, type = "info") {
    const area = $("toastArea");
    const el = document.createElement("div");
    el.className = `toast ${type === "error" ? "toast-error" : type === "success" ? "toast-success" : ""}`;
    el.textContent = msg;
    area.appendChild(el);
    setTimeout(() => el.remove(), 4200);
  }

  function escapeHtml(str) {
    return String(str ?? "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;");
  }

  function persist() {
    try {
      localStorage.setItem(
        STORAGE_KEY,
        JSON.stringify({
          jobs: state.jobs,
          activeJobId: state.activeJob?.id || null,
          candidates: state.candidates,
          evaluationsByJob: state._evalCache || {},
          settings: state.settings,
        })
      );
    } catch (_) {}
  }

  function loadPersisted() {
    try {
      const raw = localStorage.getItem(STORAGE_KEY);
      if (!raw) return;
      const data = JSON.parse(raw);
      state.jobs = data.jobs || [];
      state.candidates = data.candidates || [];
      state._evalCache = data.evaluationsByJob || {};
      if (data.settings) state.settings = { ...state.settings, ...data.settings };
      if (data.activeJobId) {
        state.activeJob = state.jobs.find((j) => j.id === data.activeJobId) || state.jobs[0] || null;
      } else {
        state.activeJob = state.jobs[0] || null;
      }
    } catch (_) {}
  }

  function switchTab(tabId) {
    document.querySelectorAll(".step-tab").forEach((b) => b.classList.toggle("active", b.dataset.tab === tabId));
    document.querySelectorAll(".tab-panel").forEach((p) => p.classList.toggle("active", p.id === tabId));
  }

  // ---------- Document Extractors (Browser) ----------
  async function extractTextFromFile(file) {
    const name = file.name.toLowerCase();
    if (name.endsWith(".txt") || name.endsWith(".md") || name.endsWith(".csv")) {
      return await file.text();
    }
    if (name.endsWith(".docx")) {
      if (!window.mammoth) throw new Error("DOCX parser library failed to load. Check internet connection or upload .txt/.pdf.");
      const buf = await file.arrayBuffer();
      const res = await window.mammoth.extractRawText({ arrayBuffer: buf });
      return res.value || "";
    }
    if (name.endsWith(".pdf")) {
      if (!window.pdfjsLib) throw new Error("PDF.js library failed to load. Check internet connection or upload .docx/.txt.");
      window.pdfjsLib.GlobalWorkerOptions.workerSrc = "https://cdnjs.cloudflare.com/ajax/libs/pdf.js/3.11.174/pdf.worker.min.js";
      const buf = await file.arrayBuffer();
      const pdf = await window.pdfjsLib.getDocument({ data: buf }).promise;
      const pages = [];
      for (let i = 1; i <= pdf.numPages; i++) {
        const page = await pdf.getPage(i);
        const content = await page.getTextContent();
        let lastY = null, line = "", lines = [];
        for (const item of content.items) {
          const y = item.transform ? Math.round(item.transform[5]) : null;
          if (lastY !== null && y !== null && Math.abs(y - lastY) > 4) {
            lines.push(line.trim());
            line = "";
          }
          line += (item.str || "") + " ";
          lastY = y;
        }
        if (line.trim()) lines.push(line.trim());
        pages.push(lines.join("\n"));
      }
      return pages.join("\n");
    }
    throw new Error(`Unsupported format for ${file.name}. Use .pdf, .docx, or .txt.`);
  }

  function parseCsvText(csvText) {
    const rows = [];
    let row = [], cell = "", inQuotes = false;
    for (let i = 0; i < csvText.length; i++) {
      const ch = csvText[i];
      if (inQuotes) {
        if (ch === '"' && csvText[i + 1] === '"') { cell += '"'; i++; }
        else if (ch === '"') inQuotes = false;
        else cell += ch;
      } else {
        if (ch === '"') inQuotes = true;
        else if (ch === ",") { row.push(cell); cell = ""; }
        else if (ch === "\n" || ch === "\r") {
          if (ch === "\r" && csvText[i + 1] === "\n") i++;
          row.push(cell);
          if (row.some((c) => c.trim())) rows.push(row);
          row = []; cell = "";
        } else cell += ch;
      }
    }
    if (cell.length || row.length) { row.push(cell); if (row.some((c) => c.trim())) rows.push(row); }
    if (rows.length < 2) return [];
    const headers = rows[0].map((h) => h.trim());
    return rows.slice(1).map((vals) => {
      const obj = {};
      headers.forEach((h, idx) => { obj[h] = vals[idx] ?? ""; });
      return obj;
    });
  }

  async function parseNaukriSpreadsheet(file) {
    const name = file.name.toLowerCase();
    let rows = [];
    if (name.endsWith(".csv")) {
      rows = parseCsvText(await file.text());
    } else if (name.endsWith(".xlsx") || name.endsWith(".xlsm")) {
      if (!window.XLSX) throw new Error("SheetJS XLSX library failed to load.");
      const wb = window.XLSX.read(await file.arrayBuffer(), { type: "array" });
      const ws = wb.Sheets[wb.SheetNames[0]];
      rows = window.XLSX.utils.sheet_to_json(ws, { defval: "" });
    } else {
      throw new Error("Upload .csv or .xlsx Naukri export.");
    }
    return rows.map((r, idx) => E.mapNaukriRowToCandidate(r, idx));
  }

  // ---------- Tag Editors ----------
  function renderTagEditor(containerId, list, onRemove) {
    const el = $(containerId);
    el.innerHTML = "";
    if (!list.length) { el.innerHTML = `<span class="muted small">No skills added yet</span>`; return; }
    list.forEach((s, idx) => {
      const tag = document.createElement("span");
      tag.className = "skill-tag";
      tag.innerHTML = `${escapeHtml(s)} <button type="button">&times;</button>`;
      tag.querySelector("button").addEventListener("click", () => onRemove(idx));
      el.appendChild(tag);
    });
  }

  function renderSkillEditors() {
    renderTagEditor("mustSkillsEditor", state.mustSkills, (i) => { state.mustSkills.splice(i, 1); renderSkillEditors(); });
    renderTagEditor("niceSkillsEditor", state.niceSkills, (i) => { state.niceSkills.splice(i, 1); renderSkillEditors(); });
  }

  function addSkill(list, inputEl) {
    const raw = inputEl.value.trim().toLowerCase();
    if (!raw) return;
    raw.split(",").map((s) => s.trim()).filter(Boolean).forEach((s) => { if (!list.includes(s)) list.push(s); });
    inputEl.value = "";
    renderSkillEditors();
  }

  // ---------- Jobs ----------
  function populateJobForm(job) {
    state.activeJob = job;
    $("jdTitleInput").value = job.title || "";
    $("jdRawInput").value = job.raw_jd || "";
    state.mustSkills = [...(job.must_have_skills || [])];
    state.niceSkills = [...(job.nice_to_have_skills || [])];
    $("minExpInput").value = job.min_experience_years ?? 0;
    $("maxExpInput").value = job.max_experience_years ?? 15;
    $("maxNoticeInput").value = job.max_notice_days ?? "";
    $("maxCtcInput").value = job.max_ctc_lpa ?? "";
    $("locationsInput").value = (job.preferred_locations || []).join(", ");
    $("remoteAllowedInput").checked = Boolean(job.remote_allowed);
    $("selectThresholdInput").value = job.select_threshold ?? 70;
    $("considerThresholdInput").value = job.consider_threshold ?? 48;
    renderSkillEditors();
    $("activeJobBadge").textContent = job.id ? `Active JD: ${job.title}` : `Draft JD: ${job.title || "Untitled"}`;
  }

  function readJobFromForm() {
    const rawJd = $("jdRawInput").value.trim();
    const title = $("jdTitleInput").value.trim() || "Untitled Role";
    const parsedTemp = rawJd ? E.parseJobDescription(rawJd, title) : null;
    const maxNoticeRaw = $("maxNoticeInput").value.trim();
    const maxCtcRaw = $("maxCtcInput").value.trim();
    return {
      id: state.activeJob?.id || "job_" + Math.random().toString(36).slice(2, 10),
      title,
      raw_jd: rawJd,
      must_have_skills: [...state.mustSkills],
      nice_to_have_skills: [...state.niceSkills],
      responsibilities: parsedTemp?.responsibilities || state.activeJob?.responsibilities || [],
      min_experience_years: parseFloat($("minExpInput").value || "0"),
      max_experience_years: parseFloat($("maxExpInput").value || "15"),
      preferred_locations: $("locationsInput").value.split(",").map((s) => s.trim()).filter(Boolean),
      remote_allowed: $("remoteAllowedInput").checked,
      max_notice_days: maxNoticeRaw === "" ? null : parseInt(maxNoticeRaw, 10),
      max_ctc_lpa: maxCtcRaw === "" ? null : parseFloat(maxCtcRaw),
      select_threshold: parseFloat($("selectThresholdInput").value || "70"),
      consider_threshold: parseFloat($("considerThresholdInput").value || "48"),
    };
  }

  function refreshJobsDropdown() {
    const sel = $("savedJobsSelect");
    sel.innerHTML = `<option value="">-- Saved Roles (${state.jobs.length}) --</option>`;
    state.jobs.forEach((j) => {
      const opt = document.createElement("option");
      opt.value = j.id;
      opt.textContent = j.title;
      if (state.activeJob?.id === j.id) opt.selected = true;
      sel.appendChild(opt);
    });
  }

  function saveJob(moveNext) {
    const job = readJobFromForm();
    if (!job.must_have_skills.length && !job.nice_to_have_skills.length) {
      showToast("Add at least one Must-Have or Nice-to-Have skill (or click 'Extract Criteria from JD') before scoring.", "error");
      switchTab("jdTab");
      return null;
    }
    const idx = state.jobs.findIndex((j) => j.id === job.id);
    if (idx >= 0) state.jobs[idx] = job;
    else state.jobs.unshift(job);
    populateJobForm(job);
    refreshJobsDropdown();
    persist();
    showToast(`Saved role "${job.title}"`, "success");
    if (moveNext) switchTab("candidatesTab");
    return job;
  }

  // ---------- Candidates ----------
  function addCandidates(newOnes) {
    for (const c of newOnes) {
      const idx = state.candidates.findIndex(
        (x) => (c.email && x.email && x.email.toLowerCase() === c.email.toLowerCase()) || x.name.toLowerCase() === c.name.toLowerCase()
      );
      if (idx >= 0) state.candidates[idx] = { ...c, id: state.candidates[idx].id };
      else state.candidates.unshift(c);
    }
    persist();
    renderCandidatePool();
  }

  function renderCandidatePool() {
    $("poolCountBadge").textContent = state.candidates.length;
    $("poolCountHeading").textContent = state.candidates.length;
    const tbody = $("poolTableBody");
    if (!state.candidates.length) {
      tbody.innerHTML = `<tr><td colspan="9" class="empty-cell">No candidates loaded yet. Upload a Naukri export, CVs, or click "Load Sample Naukri Profiles".</td></tr>`;
      return;
    }
    tbody.innerHTML = state.candidates.map((c) => {
      const exp = c.experience_years != null ? `${c.experience_years} yrs` : "-";
      const ctc = (c.current_ctc_lpa != null || c.expected_ctc_lpa != null) ? `${c.current_ctc_lpa ?? "?"} &rarr; ${c.expected_ctc_lpa ?? "?"} LPA` : "-";
      const notice = c.notice_period_days != null ? (c.notice_period_days === 0 ? "Immediate" : `${c.notice_period_days}d`) : "-";
      const skillsHtml = (c.skills || []).slice(0, 6).map((s) => `<span class="chip chip-neutral">${escapeHtml(s)}</span>`).join("") +
        ((c.skills || []).length > 6 ? `<span class="muted small">+${c.skills.length - 6}</span>` : "");
      return `
        <tr>
          <td><strong>${escapeHtml(c.name)}</strong><div class="muted small">${escapeHtml(c.email || c.phone || "")}</div></td>
          <td>${escapeHtml(c.current_designation || "-")}<div class="muted small">${escapeHtml(c.current_company || "")}</div></td>
          <td>${escapeHtml(exp)}</td>
          <td>${ctc}</td>
          <td>${escapeHtml(notice)}</td>
          <td>${escapeHtml(c.current_location || "-")}</td>
          <td>${skillsHtml}</td>
          <td><span class="chip chip-nice">${escapeHtml(c.source)}</span></td>
          <td><button class="btn btn-secondary btn-xs del-cand" data-id="${c.id}" type="button">Remove</button></td>
        </tr>`;
    }).join("");

    tbody.querySelectorAll(".del-cand").forEach((b) => {
      b.addEventListener("click", () => {
        state.candidates = state.candidates.filter((c) => c.id !== b.dataset.id);
        persist();
        renderCandidatePool();
      });
    });
  }

  // ---------- Evaluation ----------
  function runSelection() {
    if (!state.mustSkills.length && !state.niceSkills.length) {
      showToast("Add at least one Must-Have or Nice-to-Have skill (or click 'Extract Criteria from JD') before scoring.", "error");
      switchTab("jdTab");
      return;
    }
    const job = saveJob(false);
    if (!job) return;
    if (!state.candidates.length) { showToast("Load or upload candidates first.", "error"); return; }

    // Preserve previous recruiter overrides & notes
    state._evalCache = state._evalCache || {};
    const prevMap = {};
    (state._evalCache[job.id] || []).forEach((ev) => { prevMap[ev.candidate_id] = ev; });

    const scored = E.scoreCandidates(job, state.candidates).map((ev) => {
      const prev = prevMap[ev.candidate_id];
      if (prev) {
        if (prev.recruiter_decision) { ev.recruiter_decision = prev.recruiter_decision; ev.effective_decision = prev.recruiter_decision; }
        if (prev.recruiter_notes) ev.recruiter_notes = prev.recruiter_notes;
        if (prev.ai_evaluation) {
          ev.ai_evaluation = prev.ai_evaluation;
          ev.final_score = Math.round((0.6 * ev.deterministic_score + 0.4 * prev.ai_evaluation.ai_score) * 10) / 10;
        }
      }
      return ev;
    }).sort((a, b) => b.final_score - a.final_score);

    state.evaluations = scored;
    state._evalCache[job.id] = scored;
    state.checkedIds.clear();
    persist();
    renderEvaluations();
    switchTab("resultsTab");
    const selCount = scored.filter((e) => e.effective_decision === "selected").length;
    showToast(`Evaluated ${scored.length} candidates — ${selCount} selected!`, "success");
  }

  function scoreColor(score) { return score >= 70 ? "#059669" : score >= 48 ? "#d97706" : "#dc2626"; }

  function getFilteredEvaluations() {
    const q = $("resultSearchInput").value.trim().toLowerCase();
    const minScore = parseFloat($("minScoreFilter").value || "0");
    const maxNoticeRaw = $("maxNoticeFilter").value.trim();
    const maxNotice = maxNoticeRaw === "" ? null : parseInt(maxNoticeRaw, 10);
    return state.evaluations.filter((ev) => {
      if (state.decisionFilter !== "all" && ev.effective_decision !== state.decisionFilter) return false;
      if (!Number.isNaN(minScore) && ev.final_score < minScore) return false;
      if (maxNotice !== null && (ev.candidate.notice_period_days == null || ev.candidate.notice_period_days > maxNotice)) return false;
      if (q) {
        const c = ev.candidate;
        const hay = [c.name, c.current_designation, c.current_company, c.current_location, ...(c.skills || [])].join(" ").toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }

  function renderEvaluations() {
    const total = state.evaluations.length;
    const selected = state.evaluations.filter((e) => e.effective_decision === "selected").length;
    const consider = state.evaluations.filter((e) => e.effective_decision === "consider").length;
    const rejected = state.evaluations.filter((e) => e.effective_decision === "rejected").length;
    const avg = total ? Math.round((state.evaluations.reduce((a, e) => a + e.final_score, 0) / total) * 10) / 10 : 0;

    $("kpiTotal").textContent = total;
    $("kpiSelected").textContent = selected;
    $("kpiConsider").textContent = consider;
    $("kpiRejected").textContent = rejected;
    $("kpiAvgScore").textContent = `${avg}%`;
    $("selectedCountBadge").textContent = selected;

    const filtered = getFilteredEvaluations();
    const tbody = $("resultsTableBody");
    if (!filtered.length) {
      tbody.innerHTML = `<tr><td colspan="9" class="empty-cell">No evaluated candidates match current filters.</td></tr>`;
      updateBulkBar();
      return;
    }

    tbody.innerHTML = filtered.map((ev, idx) => {
      const c = ev.candidate;
      const color = scoreColor(ev.final_score);
      const mustMatched = (ev.matched_must_have || []).slice(0, 4).map((s) => `<span class="chip chip-match">${escapeHtml(s)}</span>`).join("");
      const mustMissing = (ev.missing_must_have || []).slice(0, 3).map((s) => `<span class="chip chip-miss">- ${escapeHtml(s)}</span>`).join("");
      const expStr = c.experience_years != null ? `${c.experience_years}y` : "-";
      const ctcStr = c.expected_ctc_lpa != null ? `${c.expected_ctc_lpa}L` : (c.current_ctc_lpa != null ? `${c.current_ctc_lpa}L*` : "-");
      const noticeStr = c.notice_period_days != null ? (c.notice_period_days === 0 ? "Imm." : `${c.notice_period_days}d`) : "-";
      const checked = state.checkedIds.has(ev.candidate_id) ? "checked" : "";
      return `
        <tr>
          <td><input type="checkbox" class="row-check" data-id="${ev.candidate_id}" ${checked} /></td>
          <td><strong>#${idx + 1}</strong></td>
          <td><strong>${escapeHtml(c.name)}</strong><div class="muted small">${escapeHtml(c.current_designation || "-")} ${c.current_company ? "@ " + escapeHtml(c.current_company) : ""}</div></td>
          <td class="score-cell"><span class="score-num" style="color:${color}">${ev.final_score}%</span><div class="score-bar-track"><div class="score-bar-fill" style="width:${ev.final_score}%;background:${color}"></div></div></td>
          <td>${mustMatched}${mustMissing || '<span class="muted small">All core matched</span>'}</td>
          <td>${expStr} / ${ctcStr} / ${noticeStr}</td>
          <td>${escapeHtml(c.current_location || "-")}</td>
          <td><span class="status-pill status-${ev.effective_decision}">${ev.effective_decision}</span></td>
          <td>
            <div class="stack-btns">
              <button class="btn btn-success btn-xs qdec" data-id="${ev.candidate_id}" data-dec="selected" type="button">Select</button>
              <button class="btn btn-warning btn-xs qdec" data-id="${ev.candidate_id}" data-dec="consider" type="button">Hold</button>
              <button class="btn btn-danger btn-xs qdec" data-id="${ev.candidate_id}" data-dec="rejected" type="button">Reject</button>
              <button class="btn btn-secondary btn-xs inspect" data-id="${ev.candidate_id}" type="button">Inspect</button>
            </div>
          </td>
        </tr>`;
    }).join("");

    tbody.querySelectorAll(".row-check").forEach((cb) => {
      cb.addEventListener("change", () => {
        if (cb.checked) state.checkedIds.add(cb.dataset.id);
        else state.checkedIds.delete(cb.dataset.id);
        updateBulkBar();
      });
    });
    tbody.querySelectorAll(".qdec").forEach((b) => b.addEventListener("click", () => updateDecision(b.dataset.id, b.dataset.dec)));
    tbody.querySelectorAll(".inspect").forEach((b) => b.addEventListener("click", () => openDrawer(b.dataset.id)));
    updateBulkBar();
  }

  function updateBulkBar() {
    $("bulkSelectedCount").textContent = state.checkedIds.size;
    $("bulkActionBar").classList.toggle("hidden", state.checkedIds.size === 0);
  }

  function updateDecision(candidateId, decision, notes = null) {
    const ev = state.evaluations.find((e) => e.candidate_id === candidateId);
    if (!ev) return;
    if (decision !== null) { ev.recruiter_decision = decision; ev.effective_decision = decision; }
    if (notes !== null) ev.recruiter_notes = notes;
    if (state.activeJob?.id) {
      state._evalCache = state._evalCache || {};
      state._evalCache[state.activeJob.id] = state.evaluations;
    }
    persist();
    renderEvaluations();
    if (state.drawerCandidateId === candidateId) openDrawer(candidateId);
  }

  async function runBrowserAI(ev) {
    const key = (state.settings.llm_api_key || "").trim();
    if (!key) throw new Error("Add a Gemini or OpenAI API key in AI Key Settings first.");
    const job = state.activeJob;
    const c = ev.candidate;
    const prompt =
      "You are an expert technical recruiter. Read the COMPLETE CV and evaluate it strictly against EVERY requirement in the JD.\n" +
      "Return ONLY valid JSON with keys: ai_score (0-100), summary, strengths (array), gaps (array), interview_questions (array of 3), outreach_message.\n\n" +
      "JOB:\n" + JSON.stringify({ title: job.title, must_have_skills: job.must_have_skills, responsibilities: job.responsibilities, raw_jd: (job.raw_jd || "").slice(0, 10000) }) +
      "\n\nCANDIDATE:\n" + JSON.stringify({ name: c.name, designation: c.current_designation, exp: c.experience_years, skills: c.skills, complete_cv: (c.resume_text || c.resume_headline || "").slice(0, 24000) });

    let raw = "";
    const provider = state.settings.llm_provider || "gemini";
    if (provider === "gemini") {
      const model = state.settings.llm_model || "gemini-2.5-flash";
      const resp = await fetch(`https://generativelanguage.googleapis.com/v1beta/models/${model}:generateContent?key=${encodeURIComponent(key)}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ contents: [{ parts: [{ text: prompt }] }], generationConfig: { temperature: 0.2, responseMimeType: "application/json" } }),
      });
      if (!resp.ok) throw new Error(`Gemini API HTTP ${resp.status}`);
      const data = await resp.json();
      raw = data.candidates?.[0]?.content?.parts?.[0]?.text || "";
    } else {
      const model = state.settings.llm_model || "gpt-4o-mini";
      const resp = await fetch("https://api.openai.com/v1/chat/completions", {
        method: "POST",
        headers: { "Content-Type": "application/json", Authorization: `Bearer ${key}` },
        body: JSON.stringify({ model, temperature: 0.2, response_format: { type: "json_object" }, messages: [{ role: "user", content: prompt }] }),
      });
      if (!resp.ok) throw new Error(`OpenAI API HTTP ${resp.status}`);
      const data = await resp.json();
      raw = data.choices?.[0]?.message?.content || "";
    }

    const parsed = JSON.parse(raw.replace(/^```(?:json)?|```$/g, "").trim());
    const aiScore = Math.max(0, Math.min(100, Number(parsed.ai_score ?? ev.deterministic_score)));
    ev.ai_evaluation = {
      provider,
      model: state.settings.llm_model,
      ai_score: Math.round(aiScore * 10) / 10,
      summary: parsed.summary || "AI evaluation completed.",
      strengths: parsed.strengths || [],
      gaps: parsed.gaps || [],
      interview_questions: parsed.interview_questions || [],
      outreach_message: parsed.outreach_message || "",
    };
    ev.final_score = Math.round((0.6 * ev.deterministic_score + 0.4 * ev.ai_evaluation.ai_score) * 10) / 10;
    persist();
    renderEvaluations();
    openDrawer(ev.candidate_id);
  }

  function openDrawer(candidateId) {
    const ev = state.evaluations.find((e) => e.candidate_id === candidateId);
    if (!ev) return;
    state.drawerCandidateId = candidateId;
    const c = ev.candidate;
    const b = ev.breakdown;
    $("drawerName").textContent = c.name;
    $("drawerSubtitle").textContent = `${c.current_designation || "Candidate"} ${c.current_company ? "at " + c.current_company : ""} • Score ${ev.final_score}%`;

    const breakdownRows = [
      ["Must-Have Skills", b.must_have_score ?? 0],
      ["Nice-to-Have", b.nice_to_have_score ?? 0],
      ["JD Responsibilities", b.responsibility_score ?? 0],
      ["Experience Fit", b.experience_score ?? 0],
      ["Semantic (TF-IDF)", b.semantic_score ?? 0],
      ["Location Fit", b.location_score ?? 0],
      ["Notice Period", b.notice_period_score ?? 0],
      ["CTC Budget Fit", b.ctc_score ?? 0],
    ].map(([label, val]) => `
      <div class="breakdown-row">
        <span>${label}</span>
        <div class="score-bar-track"><div class="score-bar-fill" style="width:${val}%;background:${scoreColor(val)}"></div></div>
        <strong>${val}%</strong>
      </div>`).join("");

    const evidenceHtml = (ev.jd_evidence || []).map((item) => {
      const badgeCls = item.status === "matched" ? "chip-match" : item.status === "partial" ? "status-consider" : "chip-miss";
      const proof = (item.evidence || []).length
        ? `<ul class="evidence-lines">${item.evidence.map((ln) => `<li>${escapeHtml(ln)}</li>`).join("")}</ul>`
        : `<div class="muted small">No direct line match found in CV</div>`;
      return `<div class="evidence-card"><div class="evidence-head"><span class="chip ${badgeCls}">${item.status.toUpperCase()} (${item.score}%)</span><span class="small"><strong>${item.category === "skill" ? "Skill" : "JD Req"}:</strong> ${escapeHtml(item.requirement)}</span></div>${proof}</div>`;
    }).join("");

    const fullCvText = c.resume_text || c.resume_headline || "No full CV text stored.";
    const ai = ev.ai_evaluation;
    const aiBlock = ai ? `
      <div class="card" style="background:#f8fafc;margin-top:10px;">
        <p><strong>AI Score: ${ai.ai_score}%</strong> (${escapeHtml(ai.provider)} / ${escapeHtml(ai.model)})</p>
        <p class="small">${escapeHtml(ai.summary)}</p>
        <p class="small"><strong>Strengths:</strong> ${(ai.strengths || []).map(escapeHtml).join("; ")}</p>
        <p class="small"><strong>Gaps:</strong> ${(ai.gaps || []).map(escapeHtml).join("; ")}</p>
        <p class="small"><strong>Interview Questions:</strong></p>
        <ol class="small">${(ai.interview_questions || []).map((q) => `<li>${escapeHtml(q)}</li>`).join("")}</ol>
      </div>` : `<p class="muted small">Optionally add an API key in AI Key Settings to run Gemini/OpenAI deep evaluation.</p>`;

    $("drawerBody").innerHTML = `
      <div class="drawer-section">
        <h4>Contact &amp; Profile</h4>
        <p class="small"><strong>Email:</strong> ${escapeHtml(c.email || "-")} | <strong>Phone:</strong> ${escapeHtml(c.phone || "-")}<br/>
        <strong>Location:</strong> ${escapeHtml(c.current_location || "-")} | <strong>Exp:</strong> ${c.experience_years ?? "-"} yrs | <strong>Notice:</strong> ${c.notice_period_days != null ? c.notice_period_days + "d" : "-"}</p>
      </div>
      <div class="drawer-section"><h4>Score Breakdown (Deterministic: ${ev.deterministic_score}%)</h4>${breakdownRows}</div>
      <div class="drawer-section">
        <h4>Full-CV Evidence Against JD Requirements</h4>
        <div class="evidence-list">${evidenceHtml}</div>
        <details class="cv-details">
          <summary class="link-btn">View Complete CV Text Read by Scorer (${fullCvText.length.toLocaleString()} chars)</summary>
          <pre class="cv-full-text">${escapeHtml(fullCvText)}</pre>
        </details>
      </div>
      <div class="drawer-section">
        <h4>Recruiter Decision &amp; Notes</h4>
        <div class="stack-btns" style="margin-bottom:10px;">
          <button class="btn btn-success btn-sm" id="dSelBtn" type="button">Select</button>
          <button class="btn btn-warning btn-sm" id="dHoldBtn" type="button">Consider</button>
          <button class="btn btn-danger btn-sm" id="dRejBtn" type="button">Reject</button>
        </div>
        <textarea id="dNotes" rows="3" placeholder="Add notes...">${escapeHtml(ev.recruiter_notes || "")}</textarea>
        <button class="btn btn-secondary btn-sm" id="dSaveNotesBtn" type="button" style="margin-top:8px;">Save Notes</button>
      </div>
      <div class="drawer-section" style="border-bottom:none;">
        <h4>AI Deep Evaluation</h4>
        <button class="btn btn-primary btn-sm" id="dAiBtn" type="button">Run AI Evaluation (Gemini / OpenAI)</button>
        ${aiBlock}
      </div>`;

    $("dSelBtn").addEventListener("click", () => updateDecision(candidateId, "selected"));
    $("dHoldBtn").addEventListener("click", () => updateDecision(candidateId, "consider"));
    $("dRejBtn").addEventListener("click", () => updateDecision(candidateId, "rejected"));
    $("dSaveNotesBtn").addEventListener("click", () => { updateDecision(candidateId, null, $("dNotes").value); showToast("Notes saved.", "success"); });
    $("dAiBtn").addEventListener("click", async () => {
      $("dAiBtn").disabled = true; $("dAiBtn").textContent = "Running AI...";
      try { await runBrowserAI(ev); showToast("AI evaluation complete!", "success"); }
      catch (err) { showToast(err.message, "error"); }
      finally { if ($("dAiBtn")) { $("dAiBtn").disabled = false; $("dAiBtn").textContent = "Run AI Evaluation (Gemini / OpenAI)"; } }
    });

    $("drawerBackdrop").classList.remove("hidden");
    $("candidateDrawer").classList.remove("hidden");
  }

  function closeDrawer() {
    state.drawerCandidateId = null;
    $("drawerBackdrop").classList.add("hidden");
    $("candidateDrawer").classList.add("hidden");
  }

  // ---------- Exports ----------
  function downloadBlob(blob, filename) {
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url; a.download = filename; a.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  }

  function exportCsv(rowsOnlySelected) {
    const list = rowsOnlySelected ? state.evaluations.filter((e) => e.effective_decision === "selected") : state.evaluations;
    const headers = ["Rank", "Decision", "Score", "Name", "Email", "Phone", "Designation", "Company", "Exp (Yrs)", "Notice (Days)", "Location", "Matched Skills", "Missing Skills", "Notes"];
    const lines = [headers.join(",")];
    list.forEach((ev, idx) => {
      const c = ev.candidate;
      const vals = [idx + 1, ev.effective_decision.toUpperCase(), ev.final_score, c.name, c.email || "", c.phone || "", c.current_designation || "", c.current_company || "", c.experience_years ?? "", c.notice_period_days ?? "", c.current_location || "", (ev.matched_must_have || []).join("; "), (ev.missing_must_have || []).join("; "), ev.recruiter_notes || ""];
      lines.push(vals.map((v) => `"${String(v).replaceAll('"', '""')}"`).join(","));
    });
    downloadBlob(new Blob([lines.join("\n")], { type: "text/csv;charset=utf-8;" }), "shortlisted_candidates.csv");
  }

  function exportXlsxSelected() {
    const list = state.evaluations.filter((e) => e.effective_decision === "selected");
    if (!window.XLSX) { exportCsv(true); return; }
    const rows = list.map((ev, idx) => ({
      Rank: idx + 1,
      Decision: ev.effective_decision.toUpperCase(),
      Score: ev.final_score,
      Name: ev.candidate.name,
      Email: ev.candidate.email || "",
      Phone: ev.candidate.phone || "",
      Role: ev.candidate.current_designation || "",
      Company: ev.candidate.current_company || "",
      Experience_Yrs: ev.candidate.experience_years ?? "",
      Notice_Days: ev.candidate.notice_period_days ?? "",
      Location: ev.candidate.current_location || "",
      Matched_Skills: (ev.matched_must_have || []).join(", "),
      Missing_Skills: (ev.missing_must_have || []).join(", "),
      Notes: ev.recruiter_notes || "",
    }));
    const wb = window.XLSX.utils.book_new();
    const ws = window.XLSX.utils.json_to_sheet(rows);
    window.XLSX.utils.book_append_sheet(wb, ws, "Shortlisted");
    window.XLSX.writeFile(wb, "naukri_shortlisted_candidates.xlsx");
  }

  function setupDropzone(zoneId, inputId, handler) {
    const zone = $(zoneId), input = $(inputId);
    zone.addEventListener("click", () => input.click());
    input.addEventListener("change", async () => { await handler(input.files); input.value = ""; });
    zone.addEventListener("dragover", (e) => { e.preventDefault(); zone.classList.add("dragover"); });
    zone.addEventListener("dragleave", () => zone.classList.remove("dragover"));
    zone.addEventListener("drop", async (e) => { e.preventDefault(); zone.classList.remove("dragover"); await handler(e.dataTransfer.files); });
  }

  function init() {
    loadPersisted();
    const tplBox = $("jdTemplatesContainer");
    E.SAMPLE_JD_TEMPLATES.forEach((t) => {
      const b = document.createElement("button");
      b.type = "button"; b.className = "template-pill"; b.textContent = t.title;
      b.addEventListener("click", () => {
        const parsed = E.parseJobDescription(t.raw_jd, t.title);
        parsed.id = state.activeJob?.id || null;
        populateJobForm(parsed);
        showToast(`Loaded "${t.title}" template`, "success");
      });
      tplBox.appendChild(b);
    });

    if (state.activeJob) {
      populateJobForm(state.activeJob);
      state.evaluations = (state._evalCache && state._evalCache[state.activeJob.id]) || [];
    }
    refreshJobsDropdown();
    renderSkillEditors();
    renderCandidatePool();
    renderEvaluations();

    document.querySelectorAll(".step-tab").forEach((b) => b.addEventListener("click", () => switchTab(b.dataset.tab)));
    $("savedJobsSelect").addEventListener("change", (e) => {
      const job = state.jobs.find((j) => j.id === e.target.value);
      if (job) {
        populateJobForm(job);
        state.evaluations = (state._evalCache && state._evalCache[job.id]) || [];
        renderEvaluations();
      }
    });

    $("addMustSkillBtn").addEventListener("click", () => addSkill(state.mustSkills, $("addMustSkillInput")));
    $("addNiceSkillBtn").addEventListener("click", () => addSkill(state.niceSkills, $("addNiceSkillInput")));
    $("addMustSkillInput").addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); addSkill(state.mustSkills, $("addMustSkillInput")); } });
    $("addNiceSkillInput").addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); addSkill(state.niceSkills, $("addNiceSkillInput")); } });

    $("parseJdBtn").addEventListener("click", () => {
      const raw = $("jdRawInput").value.trim();
      if (!raw) return showToast("Paste a Job Description first.", "error");
      const parsed = E.parseJobDescription(raw, $("jdTitleInput").value.trim() || null);
      parsed.id = state.activeJob?.id || null;
      populateJobForm(parsed);
      showToast("Extracted criteria from JD!", "success");
    });

    $("clearJdBtn").addEventListener("click", () => populateJobForm({ title: "", raw_jd: "", must_have_skills: [], nice_to_have_skills: [], min_experience_years: 2, max_experience_years: 12, preferred_locations: [], remote_allowed: false, select_threshold: 70, consider_threshold: 48 }));
    $("saveJobBtn").addEventListener("click", () => saveJob(true));

    $("jdFileInput").addEventListener("change", async (e) => {
      const file = e.target.files?.[0];
      if (!file) return;
      try {
        const text = await extractTextFromFile(file);
        const parsed = E.parseJobDescription(text);
        populateJobForm(parsed);
        showToast(`Parsed JD from ${file.name}`, "success");
      } catch (err) { showToast(err.message, "error"); }
      e.target.value = "";
    });

    setupDropzone("naukriDropzone", "naukriExportInput", async (files) => {
      try {
        let count = 0;
        for (const f of files) {
          const list = await parseNaukriSpreadsheet(f);
          addCandidates(list);
          count += list.length;
        }
        showToast(`Imported ${count} candidate(s) from Naukri export.`, "success");
      } catch (err) { showToast(err.message, "error"); }
    });

    setupDropzone("resumeDropzone", "resumeFilesInput", async (files) => {
      try {
        const parsed = [];
        for (const f of files) {
          const text = await extractTextFromFile(f);
          if (!text.trim()) throw new Error(`Could not extract text from ${f.name}`);
          parsed.push(E.parseResumeText(text, f.name));
        }
        addCandidates(parsed);
        showToast(`Parsed ${parsed.length} complete CV(s).`, "success");
      } catch (err) { showToast(err.message, "error"); }
    });

    $("downloadSampleCsvBtn").addEventListener("click", () => {
      const csv = 'Candidate Name,Email,Mobile,Current Designation,Current Company,Total Experience,Current CTC,Expected CTC,Notice Period,Current Location,Preferred Location,Key Skills,Resume Headline\n' +
        '"Vivek Khurana","vivek@samplemail.in","+91-9800011122","Lead M365 Migration Consultant","Genpact","10 Years","24 LPA","29 LPA","30 Days","Gurugram","Gurugram, Remote","Microsoft 365, Quest Migration Manager, Quest ODM, Tenant-to-Tenant Migration, Exchange Online, SharePoint, OneDrive, Microsoft Teams, Active Directory, Entra ID, PowerShell","10+ yrs M365 tenant-to-tenant migration & AD cross-forest specialist"';
      downloadBlob(new Blob([csv], { type: "text/csv;charset=utf-8;" }), "naukri_resdex_template.csv");
    });

    $("loadSampleNaukriBtn").addEventListener("click", () => {
      const kw = $("naukriSearchKeywords").value.trim().toLowerCase().split(",").map((s) => s.trim()).filter(Boolean);
      const list = E.SAMPLE_NAUKRI_PROFILES.filter((p) => !kw.length || kw.some((k) => p.skills.join(" ").includes(k) || p.resume_headline.toLowerCase().includes(k)));
      addCandidates(list);
      showToast(`Loaded ${list.length} sample Naukri profiles.`, "success");
    });

    $("clearPoolBtn").addEventListener("click", () => {
      state.candidates = [];
      state.evaluations = [];
      persist();
      renderCandidatePool();
      renderEvaluations();
      showToast("Cleared candidate pool.");
    });

    $("runSelectionBtn").addEventListener("click", runSelection);
    $("reRunEvalBtn").addEventListener("click", runSelection);

    document.querySelectorAll("#decisionFilterPills .filter-pill").forEach((p) => {
      p.addEventListener("click", () => {
        document.querySelectorAll("#decisionFilterPills .filter-pill").forEach((x) => x.classList.remove("active"));
        p.classList.add("active");
        state.decisionFilter = p.dataset.filter;
        renderEvaluations();
      });
    });

    ["resultSearchInput", "minScoreFilter", "maxNoticeFilter"].forEach((id) => $(id).addEventListener("input", renderEvaluations));
    $("selectAllResultsCheckbox").addEventListener("change", (e) => {
      if (e.target.checked) getFilteredEvaluations().forEach((ev) => state.checkedIds.add(ev.candidate_id));
      else state.checkedIds.clear();
      renderEvaluations();
    });
    document.querySelectorAll("#bulkActionBar [data-bulk]").forEach((b) => {
      b.addEventListener("click", () => {
        state.checkedIds.forEach((cid) => updateDecision(cid, b.dataset.bulk));
        state.checkedIds.clear();
        renderEvaluations();
      });
    });

    $("exportSelectedXlsxBtn").addEventListener("click", exportXlsxSelected);
    $("exportAllCsvBtn").addEventListener("click", () => exportCsv(false));
    $("closeDrawerBtn").addEventListener("click", closeDrawer);
    $("drawerBackdrop").addEventListener("click", closeDrawer);

    $("openSettingsBtn").addEventListener("click", () => {
      $("settingLlmProvider").value = state.settings.llm_provider || "gemini";
      $("settingLlmModel").value = state.settings.llm_model || "gemini-2.5-flash";
      $("settingLlmKey").value = state.settings.llm_api_key || "";
      $("settingsModalBackdrop").classList.remove("hidden");
    });
    $("closeSettingsBtn").addEventListener("click", () => $("settingsModalBackdrop").classList.add("hidden"));
    $("saveSettingsBtn").addEventListener("click", () => {
      state.settings = {
        llm_provider: $("settingLlmProvider").value,
        llm_model: $("settingLlmModel").value.trim(),
        llm_api_key: $("settingLlmKey").value.trim(),
      };
      persist();
      $("settingsModalBackdrop").classList.add("hidden");
      showToast("AI key settings saved to browser localStorage.", "success");
    });
  }

  init();
})();

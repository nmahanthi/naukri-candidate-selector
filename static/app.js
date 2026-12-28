const state = {
  jobs: [],
  activeJob: null,
  mustSkills: [],
  niceSkills: [],
  candidates: [],
  evaluations: [],
  summary: { total: 0, selected: 0, consider: 0, rejected: 0, avg_score: 0 },
  decisionFilter: "all",
  checkedIds: new Set(),
  settings: null,
  drawerCandidateId: null,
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

async function apiFetch(url, options = {}) {
  const resp = await fetch(url, options);
  if (!resp.ok) {
    let detail = `Request failed (${resp.status})`;
    try {
      const err = await resp.json();
      detail = err.detail || detail;
    } catch (_) {}
    throw new Error(detail);
  }
  const ct = resp.headers.get("content-type") || "";
  if (ct.includes("application/json")) return resp.json();
  return resp;
}

function escapeHtml(str) {
  return String(str ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function switchTab(tabId) {
  document.querySelectorAll(".step-tab").forEach((btn) => {
    btn.classList.toggle("active", btn.dataset.tab === tabId);
  });
  document.querySelectorAll(".tab-panel").forEach((panel) => {
    panel.classList.toggle("active", panel.id === tabId);
  });
}

// ---------- Tag Editors ----------
function renderTagEditor(containerId, skills, onRemove) {
  const el = $(containerId);
  el.innerHTML = "";
  if (!skills.length) {
    el.innerHTML = `<span class="muted small">No skills added yet</span>`;
    return;
  }
  skills.forEach((skill, idx) => {
    const tag = document.createElement("span");
    tag.className = "skill-tag";
    tag.innerHTML = `${escapeHtml(skill)} <button type="button" aria-label="Remove">&times;</button>`;
    tag.querySelector("button").addEventListener("click", () => onRemove(idx));
    el.appendChild(tag);
  });
}

function renderSkillEditors() {
  renderTagEditor("mustSkillsEditor", state.mustSkills, (idx) => {
    state.mustSkills.splice(idx, 1);
    renderSkillEditors();
  });
  renderTagEditor("niceSkillsEditor", state.niceSkills, (idx) => {
    state.niceSkills.splice(idx, 1);
    renderSkillEditors();
  });
}

function addSkill(list, inputEl) {
  const raw = inputEl.value.trim().toLowerCase();
  if (!raw) return;
  raw.split(",").map((s) => s.trim()).filter(Boolean).forEach((s) => {
    if (!list.includes(s)) list.push(s);
  });
  inputEl.value = "";
  renderSkillEditors();
}

// ---------- Jobs & JD ----------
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
  $("activeJobBadge").textContent = job.id ? `Active JD: ${job.title}` : `Draft JD: ${job.title}`;
}

function readJobFromForm() {
  const locs = $("locationsInput").value
    .split(",")
    .map((s) => s.trim())
    .filter(Boolean);
  const maxNoticeRaw = $("maxNoticeInput").value.trim();
  const maxCtcRaw = $("maxCtcInput").value.trim();

  return {
    id: state.activeJob?.id || null,
    title: $("jdTitleInput").value.trim() || "Untitled Role",
    raw_jd: $("jdRawInput").value.trim(),
    must_have_skills: [...state.mustSkills],
    nice_to_have_skills: [...state.niceSkills],
    min_experience_years: parseFloat($("minExpInput").value || "0"),
    max_experience_years: parseFloat($("maxExpInput").value || "15"),
    preferred_locations: locs,
    remote_allowed: $("remoteAllowedInput").checked,
    max_notice_days: maxNoticeRaw === "" ? null : parseInt(maxNoticeRaw, 10),
    max_ctc_lpa: maxCtcRaw === "" ? null : parseFloat(maxCtcRaw),
    select_threshold: parseFloat($("selectThresholdInput").value || "70"),
    consider_threshold: parseFloat($("considerThresholdInput").value || "48"),
  };
}

async function loadTemplatesAndJobs() {
  const [tplData, jobs] = await Promise.all([
    apiFetch("/api/templates/jd"),
    apiFetch("/api/jobs"),
  ]);
  const tplBox = $("jdTemplatesContainer");
  tplBox.innerHTML = "";
  (tplData.templates || []).forEach((t) => {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "template-pill";
    btn.textContent = t.title;
    btn.addEventListener("click", async () => {
      $("jdTitleInput").value = t.title;
      $("jdRawInput").value = t.raw_jd;
      await parseCurrentJD();
    });
    tplBox.appendChild(btn);
  });

  state.jobs = jobs;
  refreshJobsDropdown();
  if (jobs.length && !state.activeJob) {
    populateJobForm(jobs[0]);
    await loadEvaluationsForJob(jobs[0].id);
  }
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

async function parseCurrentJD() {
  const raw_jd = $("jdRawInput").value.trim();
  if (!raw_jd) {
    showToast("Paste a Job Description first.", "error");
    return;
  }
  const parsed = await apiFetch("/api/jd/parse", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ raw_jd, title: $("jdTitleInput").value.trim() || null }),
  });
  parsed.id = state.activeJob?.id || null;
  populateJobForm(parsed);
  showToast("Extracted skills and criteria from Job Description!", "success");
}

async function saveJobAndNext(moveNext = true) {
  const payload = readJobFromForm();
  if (!payload.must_have_skills.length && !payload.nice_to_have_skills.length) {
    showToast("Add at least one Must-Have or Nice-to-Have skill (or click 'Extract Criteria from JD') before scoring.", "error");
    switchTab("jdTab");
    return null;
  }
  const saved = await apiFetch("/api/jobs", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  state.activeJob = saved;
  const existingIdx = state.jobs.findIndex((j) => j.id === saved.id);
  if (existingIdx >= 0) state.jobs[existingIdx] = saved;
  else state.jobs.unshift(saved);
  refreshJobsDropdown();
  populateJobForm(saved);
  showToast(`Saved role "${saved.title}"`, "success");
  if (moveNext) switchTab("candidatesTab");
  return saved;
}

// ---------- Candidates ----------
async function loadCandidates() {
  state.candidates = await apiFetch("/api/candidates");
  renderCandidatePool();
}

function renderCandidatePool() {
  $("poolCountBadge").textContent = state.candidates.length;
  $("poolCountHeading").textContent = state.candidates.length;
  const tbody = $("poolTableBody");
  if (!state.candidates.length) {
    tbody.innerHTML = `<tr><td colspan="9" class="empty-cell">No candidates loaded yet. Upload a Naukri export, resumes, or click "Load Sample Naukri Profiles".</td></tr>`;
    return;
  }
  tbody.innerHTML = state.candidates.map((c) => {
    const exp = c.experience_years != null ? `${c.experience_years} yrs` : (c.experience_raw || "-");
    const ctc = (c.current_ctc_lpa != null || c.expected_ctc_lpa != null)
      ? `${c.current_ctc_lpa ?? "?"} &rarr; ${c.expected_ctc_lpa ?? "?"} LPA`
      : (c.ctc_raw || "-");
    const notice = c.notice_period_days != null
      ? (c.notice_period_days === 0 ? "Immediate" : `${c.notice_period_days}d`)
      : (c.notice_period_raw || "-");
    const skillsHtml = (c.skills || []).slice(0, 6).map((s) => `<span class="chip chip-neutral">${escapeHtml(s)}</span>`).join("")
      + ((c.skills || []).length > 6 ? `<span class="muted small">+${c.skills.length - 6}</span>` : "");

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
        <td><button class="btn btn-secondary btn-xs delete-cand-btn" data-id="${c.id}" type="button">Remove</button></td>
      </tr>
    `;
  }).join("");

  tbody.querySelectorAll(".delete-cand-btn").forEach((btn) => {
    btn.addEventListener("click", async () => {
      await apiFetch(`/api/candidates/${btn.dataset.id}`, { method: "DELETE" });
      await loadCandidates();
      showToast("Candidate removed.");
    });
  });
}

async function uploadFiles(endpoint, files) {
  if (!files || !files.length) return;
  const fd = new FormData();
  Array.from(files).forEach((f) => fd.append("files", f));
  const res = await apiFetch(endpoint, { method: "POST", body: fd });
  await loadCandidates();
  showToast(`Imported ${res.imported_count} candidate(s).`, "success");
  if (res.warnings?.length) showToast(res.warnings[0], "error");
}

async function fetchNaukri(useSample) {
  const kwRaw = $("naukriSearchKeywords").value.trim();
  const keywords = kwRaw ? kwRaw.split(",").map((s) => s.trim()).filter(Boolean) : [];
  const res = await apiFetch("/api/candidates/fetch-naukri", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      keywords,
      limit: 50,
      use_sample_if_unconfigured: useSample,
    }),
  });
  await loadCandidates();
  showToast(`Loaded ${res.imported_count} candidates from ${res.connector}.`, "success");
}

// ---------- Evaluation & Selection ----------
async function runSelection() {
  let job = state.activeJob;
  if (!job?.id) {
    job = await saveJobAndNext(false);
    if (!job) return;
  } else {
    job = await saveJobAndNext(false);
  }
  if (!state.candidates.length) {
    showToast("Load or upload candidates first.", "error");
    return;
  }
  const useAi = $("runAiTopNCheckbox").checked ? 3 : 0;
  const btn = $("runSelectionBtn");
  btn.disabled = true;
  btn.textContent = "Scoring candidates...";
  try {
    const res = await apiFetch("/api/evaluate", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ job_id: job.id, use_ai_for_top_n: useAi }),
    });
    state.evaluations = res.evaluations || [];
    state.summary = res.summary || state.summary;
    state.checkedIds.clear();
    renderEvaluations();
    switchTab("resultsTab");
    showToast(`Evaluated ${state.summary.total} candidates — ${state.summary.selected} selected!`, "success");
    if (res.ai_warnings?.length) showToast(res.ai_warnings[0], "error");
  } finally {
    btn.disabled = false;
    btn.textContent = "Select & Rank Candidates \u2192";
  }
}

async function loadEvaluationsForJob(jobId) {
  if (!jobId) return;
  const res = await apiFetch(`/api/evaluations/${jobId}`);
  state.evaluations = res.evaluations || [];
  state.summary = res.summary || state.summary;
  renderEvaluations();
}

function getFilteredEvaluations() {
  const q = $("resultSearchInput").value.trim().toLowerCase();
  const minScore = parseFloat($("minScoreFilter").value || "0");
  const maxNoticeVal = $("maxNoticeFilter").value.trim();
  const maxNotice = maxNoticeVal === "" ? null : parseInt(maxNoticeVal, 10);

  return state.evaluations.filter((ev) => {
    if (state.decisionFilter !== "all" && ev.effective_decision !== state.decisionFilter) return false;
    if (!Number.isNaN(minScore) && ev.final_score < minScore) return false;
    if (maxNotice !== null && (ev.candidate.notice_period_days == null || ev.candidate.notice_period_days > maxNotice)) return false;
    if (q) {
      const c = ev.candidate;
      const hay = [c.name, c.current_designation, c.current_company, c.current_location, ...(c.skills || [])]
        .join(" ")
        .toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });
}

function scoreColor(score) {
  if (score >= 70) return "#059669";
  if (score >= 48) return "#d97706";
  return "#dc2626";
}

function renderEvaluations() {
  $("kpiTotal").textContent = state.summary.total ?? 0;
  $("kpiSelected").textContent = state.summary.selected ?? 0;
  $("kpiConsider").textContent = state.summary.consider ?? 0;
  $("kpiRejected").textContent = state.summary.rejected ?? 0;
  $("kpiAvgScore").textContent = `${state.summary.avg_score ?? 0}%`;
  $("selectedCountBadge").textContent = state.summary.selected ?? 0;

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
    const aiTag = ev.ai_evaluation ? `<div class="muted small">AI: ${ev.ai_evaluation.ai_score}%</div>` : "";

    return `
      <tr>
        <td><input type="checkbox" class="row-check" data-id="${ev.candidate_id}" ${checked} /></td>
        <td><strong>#${idx + 1}</strong></td>
        <td>
          <strong>${escapeHtml(c.name)}</strong>
          <div class="muted small">${escapeHtml(c.current_designation || "-")} ${c.current_company ? "@ " + escapeHtml(c.current_company) : ""}</div>
        </td>
        <td class="score-cell">
          <span class="score-num" style="color:${color}">${ev.final_score}%</span>
          ${aiTag}
          <div class="score-bar-track"><div class="score-bar-fill" style="width:${ev.final_score}%;background:${color}"></div></div>
        </td>
        <td>${mustMatched}${mustMissing || '<span class="muted small">All core matched</span>'}</td>
        <td>${expStr} / ${ctcStr} / ${noticeStr}</td>
        <td>${escapeHtml(c.current_location || "-")}</td>
        <td><span class="status-pill status-${ev.effective_decision}">${ev.effective_decision}</span></td>
        <td>
          <div class="stack-btns">
            <button class="btn btn-success btn-xs quick-dec-btn" data-id="${ev.candidate_id}" data-dec="selected" type="button">Select</button>
            <button class="btn btn-warning btn-xs quick-dec-btn" data-id="${ev.candidate_id}" data-dec="consider" type="button">Hold</button>
            <button class="btn btn-danger btn-xs quick-dec-btn" data-id="${ev.candidate_id}" data-dec="rejected" type="button">Reject</button>
            <button class="btn btn-secondary btn-xs inspect-btn" data-id="${ev.candidate_id}" type="button">Inspect</button>
          </div>
        </td>
      </tr>
    `;
  }).join("");

  tbody.querySelectorAll(".row-check").forEach((cb) => {
    cb.addEventListener("change", () => {
      if (cb.checked) state.checkedIds.add(cb.dataset.id);
      else state.checkedIds.delete(cb.dataset.id);
      updateBulkBar();
    });
  });

  tbody.querySelectorAll(".quick-dec-btn").forEach((btn) => {
    btn.addEventListener("click", () => updateDecision(btn.dataset.id, btn.dataset.dec));
  });

  tbody.querySelectorAll(".inspect-btn").forEach((btn) => {
    btn.addEventListener("click", () => openDrawer(btn.dataset.id));
  });

  updateBulkBar();
}

function updateBulkBar() {
  const count = state.checkedIds.size;
  $("bulkSelectedCount").textContent = count;
  $("bulkActionBar").classList.toggle("hidden", count === 0);
}

async function updateDecision(candidateId, decision, notes = null) {
  if (!state.activeJob?.id) return;
  const body = {};
  if (decision !== null) body.decision = decision;
  if (notes !== null) body.notes = notes;
  await apiFetch(`/api/evaluations/${state.activeJob.id}/${candidateId}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  await loadEvaluationsForJob(state.activeJob.id);
  if (state.drawerCandidateId === candidateId) openDrawer(candidateId);
}

async function bulkDecision(decision) {
  if (!state.activeJob?.id || !state.checkedIds.size) return;
  const res = await apiFetch(`/api/evaluations/${state.activeJob.id}/bulk-decision`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ candidate_ids: Array.from(state.checkedIds), decision }),
  });
  state.evaluations = res.evaluations || [];
  state.summary = res.summary || state.summary;
  state.checkedIds.clear();
  renderEvaluations();
  showToast(`Updated ${res.updated_count} candidates to "${decision}".`, "success");
}

// ---------- Candidate Deep-Dive Drawer ----------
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
    </div>
  `).join("");

  const evidenceItems = ev.jd_evidence || [];
  const evidenceHtml = evidenceItems.length
    ? evidenceItems.map((item) => {
        const badgeCls = item.status === "matched" ? "chip-match" : item.status === "partial" ? "status-consider" : "chip-miss";
        const proofLines = (item.evidence || []).length
          ? `<ul class="evidence-lines">${item.evidence.map((ln) => `<li>${escapeHtml(ln)}</li>`).join("")}</ul>`
          : `<div class="muted small">No direct line match found in CV</div>`;
        return `
          <div class="evidence-card">
            <div class="evidence-head">
              <span class="chip ${badgeCls}">${escapeHtml(item.status.toUpperCase())} (${item.score}%)</span>
              <span class="small"><strong>${escapeHtml(item.category === "skill" ? "Skill" : "JD Req")}:</strong> ${escapeHtml(item.requirement)}</span>
            </div>
            ${proofLines}
          </div>
        `;
      }).join("")
    : `<p class="muted small">Re-score to generate requirement-by-requirement CV evidence.</p>`;

  const fullCvText = c.resume_text || c.resume_headline || "No full CV text stored (imported from structured profile).";

  const ai = ev.ai_evaluation;
  const aiBlock = ai ? `
    <div class="card" style="background:#f8fafc;margin-top:10px;">
      <p><strong>AI Score: ${ai.ai_score}%</strong> (${escapeHtml(ai.provider)} / ${escapeHtml(ai.model)})</p>
      <p class="small">${escapeHtml(ai.summary)}</p>
      <p class="small"><strong>Strengths:</strong> ${(ai.strengths || []).map(escapeHtml).join("; ")}</p>
      <p class="small"><strong>Gaps:</strong> ${(ai.gaps || []).map(escapeHtml).join("; ")}</p>
      <p class="small"><strong>Suggested Interview Questions:</strong></p>
      <ol class="small">${(ai.interview_questions || []).map((q) => `<li>${escapeHtml(q)}</li>`).join("")}</ol>
      ${ai.outreach_message ? `<p class="small"><strong>Draft Outreach:</strong><br/><em>${escapeHtml(ai.outreach_message)}</em></p>` : ""}
    </div>
  ` : `<p class="muted small">Click below to run optional Gemini/OpenAI semantic evaluation &amp; generate tailored interview questions.</p>`;

  $("drawerBody").innerHTML = `
    <div class="drawer-section">
      <h4>Contact &amp; Naukri Profile</h4>
      <p class="small">
        <strong>Email:</strong> ${escapeHtml(c.email || "-")} &nbsp;|&nbsp;
        <strong>Phone:</strong> ${escapeHtml(c.phone || "-")}<br/>
        <strong>Location:</strong> ${escapeHtml(c.current_location || "-")}
        ${c.preferred_locations?.length ? `(Pref: ${escapeHtml(c.preferred_locations.join(", "))})` : ""}<br/>
        <strong>Exp:</strong> ${c.experience_years ?? "-"} yrs &nbsp;|&nbsp;
        <strong>CTC:</strong> ${c.current_ctc_lpa ?? "-"} &rarr; ${c.expected_ctc_lpa ?? "-"} LPA &nbsp;|&nbsp;
        <strong>Notice:</strong> ${c.notice_period_days != null ? c.notice_period_days + " days" : "-"}
      </p>
      ${c.naukri_profile_url ? `<a href="${escapeHtml(c.naukri_profile_url)}" target="_blank" rel="noopener" class="link-btn">Open Naukri Profile &rarr;</a>` : ""}
      ${c.resume_headline ? `<p class="small" style="margin-top:8px;"><em>"${escapeHtml(c.resume_headline)}"</em></p>` : ""}
    </div>

    <div class="drawer-section">
      <h4>Score Breakdown (Deterministic: ${ev.deterministic_score}%)</h4>
      ${breakdownRows}
    </div>

    <div class="drawer-section">
      <h4>Why Matched &amp; Risk Flags</h4>
      <ul class="small">${(ev.match_reasons || []).map((r) => `<li>${escapeHtml(r)}</li>`).join("") || "<li>No match highlights</li>"}</ul>
      ${(ev.risk_flags || []).length ? `<ul class="small" style="color:#991b1b;">${ev.risk_flags.map((rk) => `<li>${escapeHtml(rk)}</li>`).join("")}</ul>` : ""}
    </div>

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
        <button class="btn btn-success btn-sm" id="drawerSelectBtn" type="button">Select</button>
        <button class="btn btn-warning btn-sm" id="drawerConsiderBtn" type="button">Consider</button>
        <button class="btn btn-danger btn-sm" id="drawerRejectBtn" type="button">Reject</button>
      </div>
      <textarea id="drawerNotesInput" rows="3" placeholder="Add recruiter interview feedback or screening notes...">${escapeHtml(ev.recruiter_notes || "")}</textarea>
      <button class="btn btn-secondary btn-sm" id="saveNotesBtn" type="button" style="margin-top:8px;">Save Notes</button>
    </div>

    <div class="drawer-section" style="border-bottom:none;">
      <h4>AI Deep Evaluation &amp; Interview Prep</h4>
      <button class="btn btn-primary btn-sm" id="runSingleAiBtn" type="button">Run AI Evaluation (Gemini / OpenAI)</button>
      ${aiBlock}
    </div>
  `;

  $("drawerSelectBtn").addEventListener("click", () => updateDecision(candidateId, "selected"));
  $("drawerConsiderBtn").addEventListener("click", () => updateDecision(candidateId, "consider"));
  $("drawerRejectBtn").addEventListener("click", () => updateDecision(candidateId, "rejected"));
  $("saveNotesBtn").addEventListener("click", async () => {
    await updateDecision(candidateId, null, $("drawerNotesInput").value);
    showToast("Notes saved.", "success");
  });
  $("runSingleAiBtn").addEventListener("click", async () => {
    const btn = $("runSingleAiBtn");
    btn.disabled = true;
    btn.textContent = "Running AI Evaluation...";
    try {
      await apiFetch(`/api/evaluations/${state.activeJob.id}/${candidateId}/ai-evaluate`, { method: "POST" });
      await loadEvaluationsForJob(state.activeJob.id);
      openDrawer(candidateId);
      showToast("AI evaluation complete!", "success");
    } catch (err) {
      showToast(err.message, "error");
    } finally {
      btn.disabled = false;
    }
  });

  $("drawerBackdrop").classList.remove("hidden");
  $("candidateDrawer").classList.remove("hidden");
}

function closeDrawer() {
  state.drawerCandidateId = null;
  $("drawerBackdrop").classList.add("hidden");
  $("candidateDrawer").classList.add("hidden");
}

// ---------- Settings ----------
async function loadSettings() {
  const s = await apiFetch("/api/settings");
  state.settings = s;
  $("settingLlmProvider").value = s.llm_provider || "gemini";
  $("settingLlmModel").value = s.llm_model || "gemini-2.5-flash";
  $("settingLlmKey").value = s.llm_api_key_masked || "";
  $("settingNaukriUrl").value = s.naukri_api_base_url || "";
  $("settingNaukriClientId").value = s.naukri_client_id || "";
  $("settingNaukriSecret").value = s.naukri_client_secret_masked || "";
  $("settingNaukriToken").value = s.naukri_access_token_masked || "";

  const conn = await apiFetch("/api/naukri/test-connection", { method: "POST" });
  $("connectorStatusText").textContent = conn.configured
    ? conn.message
    : "Live Naukri Resdex API not configured — use Sample Naukri Profiles or CSV/XLSX upload.";
}

async function saveSettings() {
  const payload = {
    llm_provider: $("settingLlmProvider").value,
    llm_model: $("settingLlmModel").value.trim(),
    llm_api_key: $("settingLlmKey").value.trim(),
    naukri_api_base_url: $("settingNaukriUrl").value.trim(),
    naukri_client_id: $("settingNaukriClientId").value.trim(),
    naukri_client_secret: $("settingNaukriSecret").value.trim(),
    naukri_access_token: $("settingNaukriToken").value.trim(),
  };
  await apiFetch("/api/settings", {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  await loadSettings();
  $("settingsModalBackdrop").classList.add("hidden");
  showToast("Settings saved.", "success");
}

// ---------- Wire Dropzones & Events ----------
function setupDropzone(zoneId, inputId, endpoint) {
  const zone = $(zoneId);
  const input = $(inputId);
  zone.addEventListener("click", () => input.click());
  input.addEventListener("change", async () => {
    try {
      await uploadFiles(endpoint, input.files);
    } catch (err) {
      showToast(err.message, "error");
    }
    input.value = "";
  });
  zone.addEventListener("dragover", (e) => {
    e.preventDefault();
    zone.classList.add("dragover");
  });
  zone.addEventListener("dragleave", () => zone.classList.remove("dragover"));
  zone.addEventListener("drop", async (e) => {
    e.preventDefault();
    zone.classList.remove("dragover");
    try {
      await uploadFiles(endpoint, e.dataTransfer.files);
    } catch (err) {
      showToast(err.message, "error");
    }
  });
}

function initEvents() {
  document.querySelectorAll(".step-tab").forEach((btn) => {
    btn.addEventListener("click", () => switchTab(btn.dataset.tab));
  });

  $("savedJobsSelect").addEventListener("change", async (e) => {
    const job = state.jobs.find((j) => j.id === e.target.value);
    if (job) {
      populateJobForm(job);
      await loadEvaluationsForJob(job.id);
    }
  });

  $("addMustSkillBtn").addEventListener("click", () => addSkill(state.mustSkills, $("addMustSkillInput")));
  $("addNiceSkillBtn").addEventListener("click", () => addSkill(state.niceSkills, $("addNiceSkillInput")));
  $("addMustSkillInput").addEventListener("keydown", (e) => {
    if (e.key === "Enter") { e.preventDefault(); addSkill(state.mustSkills, $("addMustSkillInput")); }
  });
  $("addNiceSkillInput").addEventListener("keydown", (e) => {
    if (e.key === "Enter") { e.preventDefault(); addSkill(state.niceSkills, $("addNiceSkillInput")); }
  });

  $("parseJdBtn").addEventListener("click", () => parseCurrentJD().catch((e) => showToast(e.message, "error")));
  $("clearJdBtn").addEventListener("click", () => {
    populateJobForm({ title: "", raw_jd: "", must_have_skills: [], nice_to_have_skills: [], min_experience_years: 2, max_experience_years: 8, preferred_locations: [], remote_allowed: false, select_threshold: 70, consider_threshold: 48 });
  });
  $("saveJobBtn").addEventListener("click", () => saveJobAndNext(true).catch((e) => showToast(e.message, "error")));

  $("jdFileInput").addEventListener("change", async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const fd = new FormData();
    fd.append("file", file);
    try {
      const parsed = await apiFetch("/api/jd/parse-file", { method: "POST", body: fd });
      populateJobForm(parsed);
      showToast(`Parsed JD from ${file.name}`, "success");
    } catch (err) {
      showToast(err.message, "error");
    }
    e.target.value = "";
  });

  setupDropzone("naukriDropzone", "naukriExportInput", "/api/candidates/upload-naukri");
  setupDropzone("resumeDropzone", "resumeFilesInput", "/api/candidates/upload-resumes");

  $("loadSampleNaukriBtn").addEventListener("click", () => fetchNaukri(true).catch((e) => showToast(e.message, "error")));
  $("fetchLiveNaukriBtn").addEventListener("click", () => fetchNaukri(false).catch((e) => showToast(e.message, "error")));

  $("clearPoolBtn").addEventListener("click", async () => {
    await apiFetch("/api/candidates", { method: "DELETE" });
    state.evaluations = [];
    await loadCandidates();
    renderEvaluations();
    showToast("Cleared candidate pool.");
  });

  $("runSelectionBtn").addEventListener("click", () => runSelection().catch((e) => showToast(e.message, "error")));
  $("reRunEvalBtn").addEventListener("click", () => runSelection().catch((e) => showToast(e.message, "error")));

  document.querySelectorAll("#decisionFilterPills .filter-pill").forEach((pill) => {
    pill.addEventListener("click", () => {
      document.querySelectorAll("#decisionFilterPills .filter-pill").forEach((p) => p.classList.remove("active"));
      pill.classList.add("active");
      state.decisionFilter = pill.dataset.filter;
      renderEvaluations();
    });
  });

  ["resultSearchInput", "minScoreFilter", "maxNoticeFilter"].forEach((id) => {
    $(id).addEventListener("input", renderEvaluations);
  });

  $("selectAllResultsCheckbox").addEventListener("change", (e) => {
    const filtered = getFilteredEvaluations();
    if (e.target.checked) filtered.forEach((ev) => state.checkedIds.add(ev.candidate_id));
    else state.checkedIds.clear();
    renderEvaluations();
  });

  document.querySelectorAll("#bulkActionBar [data-bulk]").forEach((btn) => {
    btn.addEventListener("click", () => bulkDecision(btn.dataset.bulk).catch((e) => showToast(e.message, "error")));
  });

  $("exportSelectedXlsxBtn").addEventListener("click", () => {
    if (!state.activeJob?.id) return showToast("Save and evaluate a role first.", "error");
    window.location.href = `/api/export/${state.activeJob.id}/xlsx?decision=selected`;
  });
  $("exportAllCsvBtn").addEventListener("click", () => {
    if (!state.activeJob?.id) return showToast("Save and evaluate a role first.", "error");
    window.location.href = `/api/export/${state.activeJob.id}/csv`;
  });

  $("closeDrawerBtn").addEventListener("click", closeDrawer);
  $("drawerBackdrop").addEventListener("click", closeDrawer);

  $("openSettingsBtn").addEventListener("click", () => $("settingsModalBackdrop").classList.remove("hidden"));
  $("closeSettingsBtn").addEventListener("click", () => $("settingsModalBackdrop").classList.add("hidden"));
  $("saveSettingsBtn").addEventListener("click", () => saveSettings().catch((e) => showToast(e.message, "error")));
  $("testNaukriConnBtn").addEventListener("click", async () => {
    const res = await apiFetch("/api/naukri/test-connection", { method: "POST" });
    showToast(res.message, res.connected ? "success" : "error");
  });
}

(async function bootstrap() {
  initEvents();
  renderSkillEditors();
  try {
    await Promise.all([loadTemplatesAndJobs(), loadCandidates(), loadSettings()]);
  } catch (err) {
    showToast(err.message, "error");
  }
})();

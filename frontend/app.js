/* Smart Study Planner: frontend (vanilla JS, no build step). */
"use strict";

const WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const DIFF = { 1: "Easy", 2: "Medium", 3: "Hard" };
const DEFAULT_HOURS = { 1: 1.5, 2: 2.5, 3: 4 };
const PRIORITY = { 5: "5 · Very high", 4: "4 · High", 3: "3 · Normal", 2: "2 · Low", 1: "1 · Very low" };
const STATUS = { pending: "Pending", in_progress: "In progress", done: "Done" };
const PALETTE = ["#4f46e5", "#0891b2", "#16a34a", "#ea580c", "#db2777", "#7c3aed", "#ca8a04", "#dc2626"];

const S = { profile: null, plan: null, tab: "daily", weekIdx: null };
const $ = (sel) => document.querySelector(sel);
const $$ = (sel) => [...document.querySelectorAll(sel)];

// ------------------------------------------------------------ utils
const pad = (n) => String(n).padStart(2, "0");
const iso = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
const parseISO = (s) => { const [y, m, d] = s.split("-").map(Number); return new Date(y, m - 1, d); };
const addDays = (s, n) => { const d = parseISO(s); d.setDate(d.getDate() + n); return iso(d); };
const todayISO = () => iso(new Date());
const daysBetween = (a, b) => Math.round((parseISO(b) - parseISO(a)) / 86400000);
const fmtDay = (s, opts = { weekday: "short", day: "numeric", month: "short" }) => parseISO(s).toLocaleDateString(undefined, opts);
const fmtH = (h) => `${+(+h).toFixed(2)}h`;
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const uid = () => Math.random().toString(16).slice(2, 12);
const options = (map, sel) => Object.entries(map).map(([v, l]) => `<option value="${v}" ${String(v) === String(sel) ? "selected" : ""}>${l}</option>`).join("");

function toast(msg, isErr = false) {
  const t = $("#toast");
  t.textContent = msg;
  t.className = "toast show" + (isErr ? " err" : "");
  clearTimeout(toast._t);
  toast._t = setTimeout(() => (t.className = "toast"), isErr ? 5000 : 3000);
}

async function api(path, opts = {}) {
  const r = await fetch(path, { headers: { "Content-Type": "application/json" }, ...opts });
  const data = await r.json().catch(() => ({}));
  if (!r.ok) {
    const d = data.detail;
    const msg = Array.isArray(d) ? d.map((e) => `${(e.loc || []).slice(1).join(".")}: ${e.msg}`).join("; ") : d || `Request failed (${r.status})`;
    throw new Error(msg);
  }
  return data;
}

async function withBusy(btn, label, fn) {
  const old = btn.innerHTML;
  btn.disabled = true;
  btn.innerHTML = `<span class="spinner"></span>${label}`;
  try { return await fn(); }
  catch (e) { toast(e.message, true); }
  finally { btn.disabled = false; btn.innerHTML = old; }
}

const sourceNote = (res) => (res.source === "groq" ? `AI (${res.model})` : "offline fallback (AI unavailable)");

// ------------------------------------------------------------ model
function blankProfile() {
  return {
    student_name: "", course: "", start_date: todayISO(), start_time: "17:00", session_hours: 1.5,
    availability: { weekday_hours: [3, 3, 3, 3, 3, 5, 5], overrides: {} }, subjects: [],
  };
}
const blankTopic = (name = "") => ({ id: uid(), name, difficulty: 2, status: "pending", est_hours: null, done_hours: 0 });
const blankSubject = () => ({
  id: uid(), name: "", exam_date: addDays(S.profile.start_date || todayISO(), 14), priority: 3,
  color: PALETTE[S.profile.subjects.length % PALETTE.length], topics: [blankTopic()], revision_done_hours: 0,
});

function sampleProfile() {
  const t = todayISO();
  const T = (name, difficulty, status = "pending", est_hours = null) => ({ ...blankTopic(name), difficulty, status, est_hours });
  return {
    student_name: "Riya Sharma", course: "Class 12 · Science", start_date: t, start_time: "17:00", session_hours: 1.5,
    availability: { weekday_hours: [3, 3, 3, 2, 3, 6, 5], overrides: { [addDays(t, 5)]: 0 } },
    subjects: [
      { id: uid(), name: "Mathematics", exam_date: addDays(t, 8), priority: 5, color: PALETTE[0], revision_done_hours: 0,
        topics: [T("Calculus: Integration", 3), T("Matrices & Determinants", 2), T("Probability", 2, "in_progress"),
                 T("Vectors", 2), T("Relations & Functions", 1, "done")] },
      { id: uid(), name: "Physics", exam_date: addDays(t, 13), priority: 4, color: PALETTE[1], revision_done_hours: 0,
        topics: [T("Electrostatics", 3), T("Current Electricity", 2), T("Magnetism", 3), T("Ray Optics", 2), T("Modern Physics", 1)] },
      { id: uid(), name: "Computer Science", exam_date: addDays(t, 19), priority: 2, color: PALETTE[2], revision_done_hours: 0,
        topics: [T("Python Functions", 1), T("File Handling", 2), T("SQL Queries", 2), T("Networking Basics", 1), T("Data Structures: Stack", 2)] },
    ],
  };
}

// ------------------------------------------------------------ views
function showView(name) {
  $$(".view").forEach((v) => v.classList.toggle("active", v.id === `view-${name}`));
  $$(".step").forEach((b) => b.classList.toggle("active", b.dataset.view === name));
  window.scrollTo({ top: 0 });
}

// ------------------------------------------------------------ setup: render
function renderSetup() {
  const p = S.profile;
  $("#studentName").value = p.student_name || "";
  $("#course").value = p.course || "";
  $("#startDate").value = p.start_date;
  $("#startTime").value = p.start_time;
  $("#sessionHours").value = String(p.session_hours);
  renderHours();
  renderOverrides();
  renderSubjects();
}

function renderHours() {
  const h = S.profile.availability.weekday_hours;
  $("#hoursGrid").innerHTML = WEEKDAYS.map((d, i) =>
    `<label>${d}<input type="number" min="0" max="16" step="0.5" data-day="${i}" value="${h[i]}" /></label>`).join("");
  updateWeeklyTotal();
}
function updateWeeklyTotal() {
  const tot = S.profile.availability.weekday_hours.reduce((a, b) => a + (+b || 0), 0);
  $("#weeklyTotal").textContent = `${+tot.toFixed(1)} h / week`;
}

function renderOverrides() {
  const ov = S.profile.availability.overrides;
  const keys = Object.keys(ov).sort();
  $("#overrideList").innerHTML = keys.length
    ? keys.map((k) => `<div class="override-item">📅 ${esc(fmtDay(k, { weekday: "short", day: "numeric", month: "short", year: "numeric" }))}: <b>${ov[k]} h</b>
        <button class="icon-btn" data-ov="${k}" title="Remove">✕</button></div>`).join("")
    : `<p class="muted">No exceptions. Add days when you can't study (e.g. a family event).</p>`;
}

function topicRow(t, si, ti) {
  const progress = t.done_hours > 0 ? `<div class="progress-note">✓ ${fmtH(t.done_hours)} completed in sessions</div>` : "";
  return `<div class="topic-row" data-t="${ti}">
    <input data-f="name" value="${esc(t.name)}" placeholder="Topic name" />
    <select data-f="difficulty">${options(DIFF, t.difficulty)}</select>
    <input data-f="est_hours" type="number" min="0.5" max="100" step="0.5" value="${t.est_hours ?? ""}" placeholder="auto ${DEFAULT_HOURS[t.difficulty]}" title="Estimated study hours (leave blank to estimate from difficulty)" />
    <select data-f="status">${options(STATUS, t.status)}</select>
    <button class="icon-btn" data-act="del-topic" title="Remove topic">✕</button>
    ${progress}
  </div>`;
}

function renderSubjects() {
  const subs = S.profile.subjects;
  $("#noSubjects").style.display = subs.length ? "none" : "block";
  $("#subjects").innerHTML = subs.map((s, si) => `
    <div class="subject" style="--c:${s.color || PALETTE[si % PALETTE.length]}" data-s="${si}">
      <div class="subject-head">
        <label>Subject<input data-f="name" value="${esc(s.name)}" placeholder="e.g. Mathematics" /></label>
        <label>Exam date<input data-f="exam_date" type="date" value="${s.exam_date}" /></label>
        <label>Priority<select data-f="priority">${options(PRIORITY, s.priority)}</select></label>
        <button class="icon-btn" data-act="del-subject" title="Remove subject">✕</button>
      </div>
      <div class="topics">
        <div class="topic-row topic-head"><span>Topic</span><span>Difficulty</span><span>Est. hours</span><span>Status</span><span></span></div>
        ${s.topics.map((t, ti) => topicRow(t, si, ti)).join("")}
      </div>
      <div class="row-actions small">
        <button class="btn ghost sm" data-act="add-topic">+ Topic</button>
        <button class="btn ghost sm" data-act="ai-topics">✨ Suggest topics (AI)</button>
        <button class="btn ghost sm" data-act="toggle-syl">Paste syllabus</button>
      </div>
      <div class="syllabus ${s._syllabus ? "open" : ""}">
        <textarea data-f="_syllabus" rows="2" placeholder="Optional: paste the syllabus or chapter list. 'Suggest topics' will use it.">${esc(s._syllabus || "")}</textarea>
      </div>
    </div>`).join("");
}

// ------------------------------------------------------------ setup: events
function bindSetup() {
  $("#studentName").addEventListener("input", (e) => (S.profile.student_name = e.target.value));
  $("#course").addEventListener("input", (e) => (S.profile.course = e.target.value));
  $("#startDate").addEventListener("change", (e) => (S.profile.start_date = e.target.value || todayISO()));
  $("#startTime").addEventListener("change", (e) => (S.profile.start_time = e.target.value || "17:00"));
  $("#sessionHours").addEventListener("change", (e) => (S.profile.session_hours = +e.target.value));

  $("#hoursGrid").addEventListener("input", (e) => {
    const i = e.target.dataset.day;
    if (i === undefined) return;
    S.profile.availability.weekday_hours[i] = Math.max(0, Math.min(16, +e.target.value || 0));
    updateWeeklyTotal();
  });
  $("#applyHours").addEventListener("click", () => {
    const wd = +$("#allWeekdays").value || 0, we = +$("#allWeekends").value || 0;
    S.profile.availability.weekday_hours = [wd, wd, wd, wd, wd, we, we];
    renderHours();
  });
  $("#addOverride").addEventListener("click", () => {
    const d = $("#ovDate").value;
    if (!d) return toast("Pick a date first", true);
    S.profile.availability.overrides[d] = Math.max(0, +$("#ovHours").value || 0);
    renderOverrides();
  });
  $("#overrideList").addEventListener("click", (e) => {
    const k = e.target.dataset.ov;
    if (k) { delete S.profile.availability.overrides[k]; renderOverrides(); }
  });

  $("#addSubject").addEventListener("click", () => { S.profile.subjects.push(blankSubject()); renderSubjects(); });

  // Field edits: update the model in place (no re-render, so focus is kept).
  const onField = (e) => {
    const f = e.target.dataset.f;
    if (!f) return;
    const sEl = e.target.closest("[data-s]");
    const subj = S.profile.subjects[+sEl.dataset.s];
    const tEl = e.target.closest("[data-t]");
    const obj = tEl ? subj.topics[+tEl.dataset.t] : subj;
    let v = e.target.value;
    if (["priority", "difficulty"].includes(f)) v = +v;
    if (f === "est_hours") v = v === "" ? null : Math.max(0.5, +v);
    obj[f] = v;
    if (f === "difficulty") tEl.querySelector('[data-f="est_hours"]').placeholder = `auto ${DEFAULT_HOURS[v]}`;
  };
  $("#subjects").addEventListener("input", onField);
  $("#subjects").addEventListener("change", onField);

  $("#subjects").addEventListener("click", async (e) => {
    const act = e.target.closest("[data-act]")?.dataset.act;
    if (!act) return;
    const sEl = e.target.closest("[data-s]");
    const si = +sEl.dataset.s;
    const subj = S.profile.subjects[si];
    if (act === "del-subject") {
      if (subj.name && !confirm(`Remove ${subj.name}?`)) return;
      S.profile.subjects.splice(si, 1);
      renderSubjects();
    } else if (act === "add-topic") {
      subj.topics.push(blankTopic());
      renderSubjects();
      $$(`[data-s="${si}"] .topic-row:last-of-type input`)[0]?.focus();
    } else if (act === "del-topic") {
      subj.topics.splice(+e.target.closest("[data-t]").dataset.t, 1);
      renderSubjects();
    } else if (act === "toggle-syl") {
      sEl.querySelector(".syllabus").classList.toggle("open");
    } else if (act === "ai-topics") {
      if (!subj.name.trim()) return toast("Enter the subject name first", true);
      await withBusy(e.target, "Thinking…", async () => {
        const res = await api("/api/ai/topics", {
          method: "POST",
          body: JSON.stringify({ subject: subj.name, syllabus: subj._syllabus || "", level: S.profile.course || "" }),
        });
        const existing = new Set(subj.topics.map((t) => t.name.trim().toLowerCase()).filter(Boolean));
        subj.topics = subj.topics.filter((t) => t.name.trim());
        let added = 0;
        for (const t of res.data.topics) {
          if (existing.has(t.name.trim().toLowerCase())) continue;
          subj.topics.push({ ...blankTopic(t.name), difficulty: t.difficulty, est_hours: t.est_hours });
          added++;
        }
        if (!subj.topics.length) subj.topics.push(blankTopic());
        renderSubjects();
        toast(`Added ${added} topic(s) to ${subj.name} via ${sourceNote(res)}`);
      });
    }
  });

  $("#quickBtn").addEventListener("click", (e) => quickSetup(e.currentTarget));
  $("#sampleBtn").addEventListener("click", () => {
    if (S.profile.subjects.length && !confirm("Replace the current setup with the sample student?")) return;
    S.profile = sampleProfile();
    renderSetup();
    toast("Sample student loaded. Press Generate to build the timetable.");
  });
  $("#resetBtn").addEventListener("click", async () => {
    if (!confirm("Clear the setup and the saved timetable?")) return;
    await api("/api/state", { method: "DELETE" });
    S.profile = blankProfile(); S.plan = null;
    $("#planTabBtn").disabled = true;
    renderSetup();
    toast("Cleared");
  });
  $("#generateBtn").addEventListener("click", (e) => generate(e.currentTarget));
}

async function quickSetup(btn) {
  const text = $("#quickText").value.trim();
  if (text.length < 10) return toast("Describe your exams first (subjects, dates, topics, free hours)", true);
  await withBusy(btn, "Reading…", async () => {
    const res = await api("/api/ai/parse", { method: "POST", body: JSON.stringify({ text, today: todayISO() }) });
    const d = res.data;
    if (!d.subjects.length && !d.weekday_hours) {
      toast("Couldn't find exams in that text. Try including subject names and dates.", true);
      return;
    }
    if (d.subjects.length && S.profile.subjects.some((s) => s.name) &&
        !confirm(`Replace your current ${S.profile.subjects.length} subject(s) with the ${d.subjects.length} found in the text?`)) return;
    const p = S.profile;
    if (d.student_name) p.student_name = d.student_name;
    if (d.course) p.course = d.course;
    if (d.weekday_hours) p.availability.weekday_hours = d.weekday_hours;
    if (d.start_time) p.start_time = d.start_time;
    if (d.subjects.length) {
      p.subjects = d.subjects.map((s, i) => ({
        id: uid(), name: s.name, exam_date: s.exam_date, priority: s.priority, color: PALETTE[i % PALETTE.length],
        revision_done_hours: 0,
        topics: s.topics.length ? s.topics.map((t) => ({ ...blankTopic(t.name), difficulty: t.difficulty, est_hours: t.est_hours })) : [blankTopic()],
      }));
    }
    renderSetup();
    const missing = p.subjects.filter((s) => !s.topics.some((t) => t.name)).map((s) => s.name);
    toast(`Filled ${d.subjects.length} subject(s) via ${sourceNote(res)}.` +
      (missing.length ? ` Add topics for: ${missing.join(", ")} (try ✨ Suggest topics).` : ""));
  });
}

function validateSetup() {
  const p = S.profile;
  if (!p.subjects.length) return "Add at least one subject.";
  for (const s of p.subjects) {
    if (!s.name.trim()) return "Every subject needs a name.";
    if (!s.exam_date) return `Set the exam date for ${s.name}.`;
    if (s.exam_date <= p.start_date) return `${s.name}: the exam date must be after the plan start date.`;
    if (!s.topics.some((t) => t.name.trim())) return `Add at least one topic to ${s.name}.`;
  }
  const names = p.subjects.map((s) => s.name.trim().toLowerCase());
  if (new Set(names).size !== names.length) return "Subject names must be unique.";
  if (!p.availability.weekday_hours.some((h) => h > 0)) return "Enter your available study hours.";
  return "";
}

async function generate(btn) {
  const err = validateSetup();
  $("#setupError").textContent = err;
  if (err) return;
  const payload = structuredClone(S.profile);
  payload.student_name = payload.student_name.trim() || "Student";
  payload.subjects.forEach((s) => { s.topics = s.topics.filter((t) => t.name.trim()); delete s._syllabus; });
  await withBusy(btn, "Planning…", async () => {
    const state = await api("/api/plan", { method: "POST", body: JSON.stringify(payload) });
    applyState(state);
    S.weekIdx = null;
    showView("plan");
    toast(`Timetable ready: ${fmtH(state.plan.total_planned_hours)} across ${state.plan.days.filter((d) => d.sessions.length).length} study days`);
  });
}

function applyState(state) {
  const syl = Object.fromEntries((S.profile?.subjects || []).map((s) => [s.id, s._syllabus]));
  S.profile = state.profile;
  S.profile.subjects.forEach((s) => { if (syl[s.id]) s._syllabus = syl[s.id]; });
  S.plan = state.plan;
  $("#planTabBtn").disabled = !S.plan;
  if (S.plan) renderPlan();
}

// ------------------------------------------------------------ plan: render
function colorOf(subjectId) {
  return S.profile.subjects.find((s) => s.id === subjectId)?.color || "#4f46e5";
}

function renderPlan() {
  renderSummary();
  $("#warnings").innerHTML = S.plan.warnings.map((w) => `<div class="warning">⚠️ ${esc(w)}</div>`).join("");
  renderTab();
}

function renderSummary() {
  const p = S.profile, plan = S.plan, today = todayISO();
  const weekly = p.availability.weekday_hours.reduce((a, b) => a + b, 0);
  const allSessions = plan.days.flatMap((d) => d.sessions);
  const upcoming = plan.subject_stats.filter((s) => s.exam_date >= today).sort((a, b) => a.exam_date.localeCompare(b.exam_date));
  const next = upcoming[0];
  const total = plan.subject_stats.reduce((a, s) => a + s.total_hours, 0);
  const done = plan.subject_stats.reduce((a, s) => a + s.completed_hours, 0);
  const pct = total ? Math.round((100 * done) / total) : 0;
  $("#summary").innerHTML = `
    <div class="summary-top">
      <div>
        <h2>${esc(p.student_name)}'s study plan</h2>
        <div class="muted">${p.course ? esc(p.course) + " · " : ""}${esc(fmtDay(plan.start_date))} → ${esc(fmtDay(plan.end_date))}
          · ${+weekly.toFixed(1)} h available / week · starts ${esc(p.start_time)} daily · ${p.session_hours}h sessions</div>
      </div>
      <div class="muted">Generated ${esc(new Date(plan.generated_at).toLocaleString())}</div>
    </div>
    <div class="stats">
      <div class="stat"><div class="v">${fmtH(plan.total_planned_hours)}</div><div class="k">Study time planned</div></div>
      <div class="stat"><div class="v">${allSessions.length}</div><div class="k">Sessions</div></div>
      <div class="stat"><div class="v">${next ? daysBetween(today, next.exam_date) : "–"}</div><div class="k">${next ? `Days to ${esc(next.name)} exam` : "No upcoming exams"}</div></div>
      <div class="stat"><div class="v">${pct}%</div><div class="k">Syllabus completed (${fmtH(done)} of ${fmtH(total)})</div></div>
    </div>
    <div class="chips">
      ${p.subjects.map((s) => `<span class="chip" style="--c:${s.color}"><span class="dot"></span><b>${esc(s.name)}</b>
        · exam ${esc(fmtDay(s.exam_date))} · priority ${s.priority} · ${s.topics.length} topics</span>`).join("")}
    </div>`;
}

function renderTab() {
  $$(".tab").forEach((t) => t.classList.toggle("active", t.dataset.tab === S.tab));
  $$(".tab-pane").forEach((p) => p.classList.toggle("active", p.id === `tab-${S.tab}`));
  if (S.tab === "daily") renderDaily();
  if (S.tab === "weekly") renderWeekly();
  if (S.tab === "subjects") renderSubjectsTab();
}

function sessionRow(s, today) {
  const missed = s.status === "planned" && s.date < today;
  const kind = s.kind === "revision" ? `<span class="badge rev">Revision</span>` : "";
  return `<div class="session ${s.status}" style="--c:${colorOf(s.subject_id)}">
    <input type="checkbox" data-sid="${s.id}" ${s.status === "done" ? "checked" : ""} title="Mark as done" />
    <span class="time">${s.start}–${s.end}</span>
    <span class="bar"></span>
    <div class="what"><b>${esc(s.topic_name)}</b><span>${esc(s.subject_name)}${kind}${missed ? `<span class="badge missed">missed</span>` : ""}</span></div>
    <span class="hrs">${fmtH(s.hours)}</span>
    <button class="btn ghost sm" data-skip="${s.id}" data-to="${s.status === "skipped" ? "planned" : "skipped"}">${s.status === "skipped" ? "Undo skip" : "Skip"}</button>
  </div>`;
}

function renderDaily() {
  const today = todayISO();
  const hidePast = $("#hidePast").checked;
  let days = S.plan.days.filter((d) => !hidePast || d.date >= today);
  if (!days.length) days = S.plan.days;
  $("#tab-daily").innerHTML = days.map((d) => {
    const isToday = d.date === today;
    const badges = (isToday ? `<span class="badge">Today</span>` : "") +
      d.exams.map((x) => `<span class="badge exam">📝 ${esc(x)} exam</span>`).join("");
    const body = d.sessions.length
      ? d.sessions.map((s) => sessionRow(s, today)).join("")
      : `<div class="rest">${d.exams.length ? "Exam day: good luck! 🍀" : d.capacity === 0 ? "No study time available (rest day)." : "Free day: buffer time for catching up."}</div>`;
    return `<div class="day ${isToday ? "today" : ""} ${d.date < today ? "past" : ""}" id="day-${d.date}">
      <div class="day-head"><span><span class="d">${esc(fmtDay(d.date, { weekday: "long", day: "numeric", month: "short" }))}</span>${badges}</span>
        <span class="muted">${fmtH(d.total_hours)} of ${fmtH(d.capacity)} available</span></div>
      ${body}</div>`;
  }).join("");
}

function planWeeks() {
  const first = S.plan.days[0].date, last = S.plan.days[S.plan.days.length - 1].date;
  const monday = addDays(first, -((parseISO(first).getDay() + 6) % 7));
  const weeks = [];
  for (let w = monday; w <= last; w = addDays(w, 7)) weeks.push(w);
  return weeks;
}

function renderWeekly() {
  const weeks = planWeeks();
  const today = todayISO();
  if (S.weekIdx === null) {
    const i = weeks.findIndex((w) => today >= w && today < addDays(w, 7));
    S.weekIdx = i >= 0 ? i : 0;
  }
  S.weekIdx = Math.max(0, Math.min(weeks.length - 1, S.weekIdx));
  const w0 = weeks[S.weekIdx];
  const byDate = Object.fromEntries(S.plan.days.map((d) => [d.date, d]));
  const cells = [];
  for (let i = 0; i < 7; i++) {
    const ds = addDays(w0, i), d = byDate[ds];
    if (!d) { cells.push(`<div class="wcell out"><div class="wd">${WEEKDAYS[i]} <span>${esc(fmtDay(ds, { day: "numeric", month: "short" }))}</span></div></div>`); continue; }
    const items = d.exams.map((x) => `<div class="wexam">📝 ${esc(x)} exam</div>`).join("") +
      d.sessions.map((s) => `<div class="wchip ${s.status === "done" ? "done" : ""}" style="--c:${colorOf(s.subject_id)}">
        <b>${s.start} · ${esc(s.subject_name)}</b>${esc(s.kind === "revision" ? "Revision" : s.topic_name)} (${fmtH(s.hours)})</div>`).join("");
    cells.push(`<div class="wcell ${ds === today ? "today" : ""} ${d.exams.length ? "examday" : ""}">
      <div class="wd">${WEEKDAYS[i]} <span>${esc(fmtDay(ds, { day: "numeric", month: "short" }))} · ${fmtH(d.total_hours)}</span></div>
      ${items || `<span class="muted">${d.capacity === 0 ? "Rest" : "Free"}</span>`}</div>`);
  }
  $("#tab-weekly").innerHTML = `
    <div class="week-nav">
      <button class="btn ghost sm" data-week="-1" ${S.weekIdx === 0 ? "disabled" : ""}>← Prev</button>
      <span class="label">Week ${S.weekIdx + 1} of ${weeks.length}: ${esc(fmtDay(w0, { day: "numeric", month: "short" }))} – ${esc(fmtDay(addDays(w0, 6), { day: "numeric", month: "short" }))}</span>
      <button class="btn ghost sm" data-week="1" ${S.weekIdx === weeks.length - 1 ? "disabled" : ""}>Next →</button>
    </div>
    <div class="week">${cells.join("")}</div>`;
}

function renderSubjectsTab() {
  const today = todayISO();
  const stats = Object.fromEntries(S.plan.subject_stats.map((s) => [s.subject_id, s]));
  $("#tab-subjects").innerHTML = `<div class="subj-grid">${S.profile.subjects.map((s) => {
    const st = stats[s.id];
    const left = daysBetween(today, s.exam_date);
    const pct = st && st.total_hours ? Math.min(100, Math.round((100 * st.completed_hours) / st.total_hours)) : (s.topics.every((t) => t.status === "done") ? 100 : 0);
    const dropped = new Set(st?.dropped_topics || []);
    const topics = s.topics.map((t) => {
      const base = t.est_hours || DEFAULT_HOURS[t.difficulty];
      const status = t.status === "done" ? `<span class="st-done">✓ done</span>`
        : dropped.has(t.name) ? `<span class="st-uncovered">not fully covered</span>`
        : t.done_hours > 0 ? `${fmtH(t.done_hours)} / ${fmtH(t.status === "in_progress" ? base / 2 : base)}`
        : STATUS[t.status];
      return `<li><span>${esc(t.name)} <span class="muted">· ${DIFF[t.difficulty]}</span></span>${status}</li>`;
    }).join("");
    return `<div class="card subj-card" style="--c:${s.color}">
      <h3>${esc(s.name)} <span class="countdown">${left > 0 ? `${left} day${left === 1 ? "" : "s"} left` : left === 0 ? "Exam today" : "Exam done"}</span></h3>
      <div class="progress"><div style="width:${pct}%"></div></div>
      <div class="kv"><span>Progress</span><span>${pct}%</span></div>
      <div class="kv"><span>Exam date</span><span>${esc(fmtDay(s.exam_date, { weekday: "short", day: "numeric", month: "short", year: "numeric" }))}</span></div>
      <div class="kv"><span>Priority</span><span>${PRIORITY[s.priority]}</span></div>
      ${st ? `<div class="kv"><span>Planned / needed</span><span>${fmtH(st.planned_hours)} / ${fmtH(st.needed_hours)}</span></div>
      <div class="kv"><span>Completed</span><span>${fmtH(st.completed_hours)}</span></div>
      ${st.shortfall > 0 ? `<div class="kv"><span>Shortfall</span><span class="st-uncovered">${fmtH(st.shortfall)}</span></div>` : ""}` : ""}
      <ul class="topic-list">${topics}</ul>
    </div>`;
  }).join("")}</div>`;
}

function renderCoach(res) {
  const d = res.data;
  const list = (arr) => (arr && arr.length ? `<ul>${arr.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>` : `<p class="muted">None.</p>`);
  const panel = $("#coachPanel");
  panel.classList.remove("hidden");
  panel.innerHTML = `
    <div class="card-head"><h2>🤖 AI study coach</h2>
      <span><span class="source-tag ${res.source}">${res.source === "groq" ? `Groq · ${esc(res.model)}` : "Offline fallback"}</span>
      <button class="icon-btn" id="closeCoach" title="Close">✕</button></span></div>
    <p>${esc(d.overview)}</p>
    <h3>Focus first</h3>${list(d.priorities)}
    ${d.risks && d.risks.length ? `<h3>Watch out</h3>${list(d.risks)}` : ""}
    <h3>Study tips for you</h3>${list(d.tips)}
    ${d.daily_focus && d.daily_focus.length ? `<h3>Next days</h3><ul>${d.daily_focus.map((f) =>
      `<li><b>${esc(/^\d{4}-\d{2}-\d{2}$/.test(f.date) ? fmtDay(f.date) : f.date)}:</b> ${esc(f.focus)}</li>`).join("")}</ul>` : ""}`;
  $("#closeCoach").onclick = () => panel.classList.add("hidden");
  panel.scrollIntoView({ behavior: "smooth", block: "nearest" });
}

// ------------------------------------------------------------ plan: events
function bindPlan() {
  $$(".tab").forEach((t) => t.addEventListener("click", () => { S.tab = t.dataset.tab; renderTab(); }));
  $("#hidePast").addEventListener("change", renderDaily);

  const updateSession = async (sid, status) => {
    try {
      const state = await api(`/api/sessions/${sid}`, { method: "PATCH", body: JSON.stringify({ status }) });
      const y = window.scrollY;
      applyState(state);
      window.scrollTo({ top: y });
    } catch (e) { toast(e.message, true); }
  };
  ["#tab-daily", "#tab-weekly"].forEach((sel) => $(sel).addEventListener("click", (e) => {
    const wk = e.target.dataset.week;
    if (wk) { S.weekIdx += +wk; renderWeekly(); return; }
    if (e.target.dataset.skip) updateSession(e.target.dataset.skip, e.target.dataset.to);
  }));
  $("#tab-daily").addEventListener("change", (e) => {
    if (e.target.dataset.sid) updateSession(e.target.dataset.sid, e.target.checked ? "done" : "planned");
  });

  $("#replanBtn").addEventListener("click", (e) => withBusy(e.currentTarget, "Replanning…", async () => {
    const state = await api("/api/replan", { method: "POST", body: JSON.stringify({ today: todayISO() }) });
    applyState(state);
    toast("Replanned: unfinished work moved forward from today.");
  }));
  $("#coachBtn").addEventListener("click", (e) => withBusy(e.currentTarget, "Coach is thinking…", async () => {
    const res = await api("/api/ai/coach", { method: "POST", body: JSON.stringify({ today: todayISO() }) });
    renderCoach(res);
  }));
  $("#editBtn").addEventListener("click", () => { renderSetup(); showView("setup"); });
  $("#printBtn").addEventListener("click", () => window.print());
}

// ------------------------------------------------------------ init
async function init() {
  bindSetup();
  bindPlan();
  $$(".step").forEach((b) => b.addEventListener("click", () => {
    if (b.dataset.view === "setup") renderSetup();
    showView(b.dataset.view);
  }));

  api("/api/health").then((h) => {
    const b = $("#aiBadge");
    b.textContent = h.groq_configured ? `AI: Groq · ${h.model}` : "AI: offline (fallback mode)";
    b.className = "ai-badge " + (h.groq_configured ? "on" : "off");
    b.title = h.groq_configured ? "Groq API key configured" : "Set GROQ_API_KEY in .env to enable AI";
  }).catch(() => {});

  try {
    const state = await api("/api/state");
    S.profile = state.profile || blankProfile();
    renderSetup();
    if (state.plan) { applyState(state); showView("plan"); }
  } catch (e) {
    S.profile = blankProfile();
    renderSetup();
    toast("Could not reach the server: " + e.message, true);
  }
}

init();

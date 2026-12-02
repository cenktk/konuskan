"use strict";
// Konuşkan UI: talks to the local engine over ws://127.0.0.1:<port>/ws?token=...
const $ = (s) => document.querySelector(s);
const token = new URLSearchParams(location.search).get("token") || "";
const STATES = {
  idle: "Hazır", loading: "Hazırlanıyor", listening: "Dinliyor", transcribing: "Anlıyor",
  thinking: "Düşünüyor", working: "Çalışıyor", speaking: "Konuşuyor", waiting: "Onay bekliyor",
};
let ws, live = null, streamed = false, config = {};

function connect() {
  ws = new WebSocket(`ws://${location.host}/ws?token=${encodeURIComponent(token)}`);
  ws.onmessage = (e) => handle(JSON.parse(e.data));
  ws.onclose = () => { setState("loading", "Motorla bağlantı koptu, yeniden deneniyor…"); setTimeout(connect, 1500); };
}
const send = (o) => ws && ws.readyState === 1 && ws.send(JSON.stringify(o));

let listening = true;
function setState(s, detail) {
  window.currentState = s;
  document.body.dataset.state = s; // CSS pulses the face rings while speaking
  if (detail && detail.startsWith("interrupted")) flashFace("saskin", 1200);
  else setFace(!listening && s === "idle" ? "sessiz" : STATE_FACE[s] || "notr");
  $("#state").textContent = (STATES[s] || s) + (detail ? " · " + detail : "");
}

function bubble(role, text) {
  const d = document.createElement("div");
  d.className = "msg " + role;
  d.textContent = text;
  $("#log").append(d);
  logChanged();
  return d;
}
function logChanged() {
  $("#log-count").textContent = $("#log").children.length;
  $("#log").scrollTop = $("#log").scrollHeight;
}
// stage caption: the last thing the user said (small) and the reply being spoken (large), replaced each turn
function setHeard(text) { $("#heard-text").textContent = text; $("#heard").hidden = !text; $("#caption").textContent = ""; }

const PREVIEW_ERR = { missing: "dosya yok", too_big: "256 KB'tan büyük, önizlenmiyor", binary: "metin dosyası değil", outside: "çalışma klasörünün dışında" };
// preview tabs: every opened file, kept when the panel closes, cleared with the turn log
let files = new Map();
const fmtSize = (n) => n == null ? "" : n < 1024 ? n + " B" : (n / 1024).toFixed(1).replace(".", ",") + " KB";
// keyed by character too: each character has its own work folder
const fileKey = (ev) => (ev.char || "") + "\n" + ev.path;
function renderTabs(active) {
  $("#tabs").replaceChildren(...[...files].map(([key, f]) => {
    const b = document.createElement("button");
    b.type = "button"; b.title = f.path; b.setAttribute("role", "tab");
    b.setAttribute("aria-selected", String(key === active));
    b.textContent = f.path.split("/").pop() + (f.size == null ? "" : " · " + fmtSize(f.size));
    b.onclick = () => send({ type: "open_file", path: f.path, char: f.char }); // fresh content from disk
    return b;
  }));
}
function showFile(ev) {
  files.set(fileKey(ev), { path: ev.path, size: ev.size, char: ev.char });
  renderTabs(fileKey(ev));
  $("#preview-path").textContent = ev.path;
  if (ev.error) $("#preview-body").textContent = "Önizleme yok: " + (PREVIEW_ERR[ev.error] || ev.error);
  else $("#preview-body").innerHTML = renderFile(ev.path, ev.text); // renderFile escapes the text first
  $("#preview").hidden = false;
  if (ev.open || ev.error) return;
  // transcript entry to reopen the file later
  live = null;
  const b = document.createElement("button");
  b.type = "button"; b.className = "msg tool file"; b.textContent = "Dosya: " + ev.path;
  b.onclick = () => send({ type: "open_file", path: ev.path, char: ev.char });
  $("#log").append(b);
  logChanged();
}

// inbox: background tasks, newest first; a finished task shows its report and the files it wrote
const TASK_STATUS = { queued: "sırada", running: "çalışıyor", done: "bitti", failed: "başarısız", stopped: "durduruldu", interrupted: "yarıda kaldı" };
let tasks = {};
function renderTasks() {
  const list = Object.values(tasks).sort((a, b) => b.created - a.created);
  $("#inbox").hidden = !list.length;
  const active = list.filter((t) => t.status === "queued" || t.status === "running").length;
  $("#inbox-count").textContent = `(${list.length}${active ? `, ${active} sürüyor` : ""})`;
  $("#tasks").replaceChildren(...list.map((t) => {
    const li = document.createElement("li");
    li.className = "task " + t.status;
    const head = document.createElement("div");
    const name = document.createElement("strong"); name.textContent = t.title;
    const st = document.createElement("span"); st.className = "muted"; st.textContent = " · " + (TASK_STATUS[t.status] || t.status);
    head.append(name, st);
    if (t.status === "queued" || t.status === "running") {
      const stop = document.createElement("button"); stop.type = "button"; stop.textContent = "Durdur";
      stop.onclick = () => send({ type: "stop_task", id: t.id });
      head.append(" ", stop);
    }
    li.append(head);
    if (t.result) {
      const body = document.createElement("details");
      const sum = document.createElement("summary"); sum.textContent = t.status === "done" ? "Rapor" : "Ayrıntı";
      const div = document.createElement("div"); div.className = "report";
      div.innerHTML = renderMarkdown(t.result); // renderMarkdown escapes the text first
      body.append(sum, div);
      li.append(body);
    }
    (t.files || []).forEach((f) => {
      const b = document.createElement("button"); b.type = "button"; b.className = "file"; b.textContent = "Dosya: " + f;
      b.onclick = () => { homeOff = true; renderHome(); send({ type: "open_file", path: f, char: t.char }); }; // home hides the preview
      li.append(b);
    });
    return li;
  }));
  renderHome();
}

// character home: shown while no meeting runs; "Devam et" picks the character and opens the stage
let chars = [], currentChar = "", lastMeetings = {}, recentWork = {}, homeOff = false, savingChar = false;
function renderHome() {
  const show = !meeting && !homeOff;
  document.body.classList.toggle("home", show);
  $("#homeBtn").hidden = !!meeting;
  $("#homeBtn").setAttribute("aria-pressed", String(show));
  if (!show) return;
  $("#cards").replaceChildren(...chars.map((c) => {
    const card = document.createElement("article");
    card.className = "card" + (c.id === currentChar ? " current" : "");
    const face = document.createElement("div");
    face.className = "face"; face.setAttribute("aria-hidden", "true");
    face.innerHTML = '<span class="eyes"><span class="eye"></span><span class="eye"></span></span>';
    const name = document.createElement("h3"); name.textContent = c.name;
    const last = document.createElement("p"); last.className = "muted";
    last.textContent = lastMeetings[c.id] ? "Son toplantı: " + lastMeetings[c.id] : "Henüz toplantı yok";
    const go = document.createElement("button"); go.type = "button"; go.textContent = "Devam et";
    go.onclick = () => { if (c.id !== currentChar) send({ type: "set", key: "character", value: c.id }); homeOff = true; renderHome(); };
    const edit = document.createElement("button"); edit.type = "button"; edit.textContent = "Düzenle";
    edit.onclick = () => openCharForm(c);
    card.append(face, name, last, go, " ", edit);
    const mine = Object.values(tasks).filter((t) => (t.char || "konuskan") === c.id).sort((a, b) => b.created - a.created);
    if (mine.length) {
      const h = document.createElement("h4");
      h.textContent = `Gelen görevler (${mine.filter((t) => t.status === "done").length} bitti)`;
      const ul = document.createElement("ul");
      ul.append(...mine.slice(0, 4).map((t) => {
        const li = document.createElement("li");
        li.textContent = `${t.title} · ${TASK_STATUS[t.status] || t.status}` +
          (t.status === "running" ? ` · ${t.model || "varsayılan model"}` : "");
        return li;
      }));
      card.append(h, ul);
    }
    const work = recentWork[c.id] || [];
    if (work.length) {
      const h = document.createElement("h4"); h.textContent = "Geçmiş işler";
      const ul = document.createElement("ul");
      ul.append(...work.map((w) => {
        const li = document.createElement("li");
        const when = new Date(w.ts * 1000).toLocaleString("tr-TR", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
        li.textContent = `${w.summary}${w.ok ? "" : " · hata"} · ${when}`;
        return li;
      }));
      card.append(h, ul);
    }
    return card;
  }));
}
function openCharForm(c) {
  const f = $("#charForm");
  f.hidden = false;
  f.elements.id.value = c ? c.id : "";
  f.elements.name.value = c ? c.name : "";
  f.elements.prompt.value = c ? c.prompt : "";
  f.elements.voice.value = c && c.voice ? c.voice : "";
  f.elements.workspace.value = c && c.workspace ? c.workspace : "";
  $("#charForm-title").textContent = c ? c.name + " düzenleniyor" : "Yeni karakter";
  f.elements.name.focus();
}

// work steps of the current turn: one row per tool, cleared when the user speaks again
let steps = {};
function clearSteps() { steps = {}; $("#steps").textContent = ""; $("#work").hidden = true; }
function addStep(ev) {
  const li = document.createElement("li");
  li.className = "step running";
  const mark = document.createElement("span"); mark.className = "mark"; mark.setAttribute("aria-hidden", "true");
  const name = document.createElement("strong"); name.textContent = ev.name.replace(/^mcp__konuskan__/, "");
  const ms = document.createElement("span"); ms.className = "ms muted";
  const what = document.createElement("div"); what.className = "what muted";
  const prefix = ev.name + ": ";
  what.textContent = ev.summary && ev.summary.startsWith(prefix) ? ev.summary.slice(prefix.length) : "";
  li.append(mark, name, ms, what);
  steps[ev.id] = li;
  $("#steps").append(li);
  $("#work").hidden = false;
  $("#work-count").textContent = Object.keys(steps).length;
}
function endStep(ev) {
  const li = steps[ev.id];
  if (!li) return;
  li.className = "step " + (ev.ok ? "ok" : "fail");
  li.querySelector(".mark").textContent = ev.ok ? "✓" : "✕"; // not by colour alone
  li.querySelector(".ms").textContent = (ev.ms / 1000).toFixed(1).replace(".", ",") + " sn";
  li.title = ev.ok ? "Bitti" : "Hata ya da reddedildi";
}

// notes panel: decisions, to-dos and remembered facts of the current Claude session
function addNote(n) {
  const li = document.createElement("li");
  li.textContent = n.text;
  const ul = $("#notes-" + n.kind);
  if (!ul) return;
  ul.append(li);
  $("#notes").hidden = false;
}
// meeting header: "<char> TOPLANTIDA", title, running time, Bitir
let meeting = null;
function renderMeeting() {
  $("#meeting").hidden = !meeting;
  if (!meeting) return;
  $("#m-who").textContent = (charNames[meeting.char] || meeting.char).toLocaleUpperCase("tr-TR") + " TOPLANTIDA";
  $("#m-title").textContent = meeting.title;
  const s = Math.max(0, Math.floor(Date.now() / 1000 - meeting.started));
  $("#m-time").textContent = `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}
setInterval(renderMeeting, 1000);
function toast(text) {
  const d = document.createElement("div");
  d.className = "toast";
  d.textContent = text;
  $("#toasts").append(d);
  setTimeout(() => d.remove(), 9000);
}

function renderConfig() {
  document.querySelectorAll("[data-key]").forEach((el) => {
    const v = config[el.dataset.key];
    if (el.type === "checkbox") el.checked = !!v; else el.value = v ?? "";
  });
  $("#screenBtn").setAttribute("aria-pressed", String(!!config.screen));
}

function permCard(ev) {
  const d = document.createElement("div");
  d.className = "perm";
  d.id = "perm-" + ev.id;
  const h = document.createElement("strong");
  h.textContent = (ev.task ? `Görev "${ev.task_title}" izin istiyor: ` : "İzin istiyor: ") + ev.title;
  const pre = document.createElement("pre");
  pre.textContent = Object.entries(ev.input).map(([k, v]) => `${k}: ${v}`).join("\n");
  const yes = document.createElement("button"); yes.className = "allow"; yes.textContent = "İzin ver";
  const no = document.createElement("button"); no.className = "deny"; no.textContent = "Reddet";
  yes.onclick = () => send({ type: "permission_reply", id: ev.id, allow: true });
  no.onclick = () => send({ type: "permission_reply", id: ev.id, allow: false });
  d.append(h, pre, yes, " ", no);
  if (!ev.task) { const v = document.createElement("small"); v.className = "muted"; v.textContent = " Sesle de cevaplayabilirsiniz: \"evet, onaylıyorum\" ya da \"hayır\"."; d.append(v); }
  $("#perms").append(d);
  // move focus to the card only when nothing else has it, and to its heading, not a button:
  // an Enter or Space already on its way (typed, or held and repeating) must not answer the card. Tab reaches İzin ver.
  h.tabIndex = -1;
  if (document.activeElement === document.body) h.focus();
}

// usage card: today's turns and tokens, plus the last known state of each limit window
let usage = { today: null, rates: {}, week: null }, charNames = {};
const WINDOW = { five_hour: "5 saatlik", seven_day: "Haftalık", seven_day_opus: "Haftalık (Opus)", seven_day_sonnet: "Haftalık (Sonnet)" };
const STATUS = { allowed: "uygun", allowed_warning: "sınıra yakın", rejected: "doldu" };
function renderRing() { // 5-hour window, the one that runs out first
  const r = usage.rates.five_hour, pct = r && r.utilization != null ? Math.round(r.utilization * 100) : null;
  $("#ring").style.setProperty("--p", pct ?? 0);
  $("#ring").classList.toggle("bad", r?.status === "rejected");
  $("#ring span").textContent = pct == null ? "–" : "%" + pct;
  $("#ring").setAttribute("aria-label", "5 saatlik pencere: " + (pct == null ? "bilinmiyor" : "%" + pct + " kullanıldı"));
}
function renderUsage() {
  renderRing();
  const fmt = (n) => n >= 1000 ? (n / 1000).toFixed(1).replace(".", ",") + " bin" : String(n);
  const t = usage.today, w = usage.week;
  $("#u-new").textContent = t ? fmt(t.in + t.out) : "–";
  $("#u-cache").textContent = t ? fmt(t.cache) : "–";
  $("#u-session").textContent = w ? fmt(w.session) : "–";
  $("#u-share").textContent = t && t.in + t.cache ? "%" + Math.round(100 * t.cache / (t.in + t.cache)) : "–";
  if (w) {
    const max = Math.max(1, ...w.days.map((d) => d.new));
    $("#u-week").replaceChildren(...w.days.map((d) => {
      const li = document.createElement("li");
      const day = new Date(d.day + "T12:00").toLocaleDateString("tr-TR", { weekday: "short" });
      li.title = `${d.day}: ${fmt(d.new)} token`;
      li.innerHTML = '<span class="bar"></span><small></small>';
      li.querySelector(".bar").style.height = Math.round(100 * d.new / max) + "%";
      li.querySelector("small").textContent = day;
      return li;
    }));
    $("#u-chars").replaceChildren(...Object.entries(w.chars).sort((a, b) => b[1] - a[1]).map(([id, n]) => {
      const li = document.createElement("li");
      li.textContent = `${id ? charNames[id] || id : "önceki"}: ${fmt(n)}`;
      return li;
    }));
  }
  $("#usage-today").textContent = t
    ? `Bugün: ${t.turns} tur · ${fmt(t.in + t.cache)} giriş · ${fmt(t.out)} çıkış token`
    : "Bugün: henüz tur yok";
  $("#usage-rates").replaceChildren(...Object.values(usage.rates).map((r) => {
    const li = document.createElement("li");
    li.className = r.status === "rejected" ? "bad" : r.status === "allowed_warning" ? "warn" : "";
    const pct = r.utilization != null ? ` %${Math.round(r.utilization * 100)}` : "";
    const reset = r.resets_at ? ` · yenilenme ${new Date(r.resets_at * 1000).toLocaleString("tr-TR",
      { weekday: "short", hour: "2-digit", minute: "2-digit" })}` : "";
    li.textContent = `${WINDOW[r.type] || r.type} pencere: ${STATUS[r.status] || r.status}${pct}${reset}`;
    if (r.utilization != null) { const bar = document.createElement("progress"); bar.max = 100; bar.value = Math.round(r.utilization * 100); li.append(bar); }
    return li;
  }));
}

let sttNote = null, ttsNote = null;
function handle(ev) {
  switch (ev.type) {
    case "snapshot":
      config = ev.config;
      if (ev.stt_note && ev.stt_note !== sttNote) toast(ev.stt_note); // the error event may have gone out before this page connected
      sttNote = ev.stt_note;
      if (ev.tts_problem && ev.tts_problem !== ttsNote) toast(ev.tts_problem);
      ttsNote = ev.tts_problem;
      $("#character").replaceChildren(...ev.characters.map((c) => new Option(c.name, c.id)));
      renderConfig();
      $("#character").value = ev.character.id; // config may name a missing character
      chars = ev.characters; currentChar = ev.character.id; lastMeetings = ev.last_meetings || {}; recentWork = ev.recent_work || {};
      if (savingChar) { savingChar = false; $("#charForm").hidden = true; }
      $("#name").textContent = ev.character.name;
      $("#log").textContent = "";
      files = new Map(); renderTabs();
      ev.turns.forEach((t) => bubble(t.role === "user" ? "user" : "assistant", t.text));
      logChanged();
      { const lastUser = ev.turns.map((t) => t.role).lastIndexOf("user");
        setHeard(lastUser < 0 ? "" : ev.turns[lastUser].text);
        $("#caption").textContent = ev.turns.slice(lastUser + 1).map((t) => t.text).join("\n"); }
      ["decision", "todo", "memory"].forEach((k) => { $("#notes-" + k).textContent = ""; });
      $("#notes").hidden = true;
      (ev.notes || []).forEach(addNote);
      $("#facts").textContent = "";
      ev.facts.forEach((f) => { const li = document.createElement("li"); li.textContent = f; $("#facts").append(li); });
      $("#paths").textContent = `Veri klasörü: ${ev.data_dir} · Ses: ${ev.tts || "yok (yalnız yazı)"}`;
      $("#listen").setAttribute("aria-pressed", String(!ev.listening)); listening = ev.listening;
      setState(ev.state);
      charNames = Object.fromEntries(ev.characters.map((c) => [c.id, c.name]));
      usage = { today: ev.usage.today, rates: { ...ev.usage.rates }, week: ev.usage.week }; renderUsage();
      meeting = ev.meeting; renderMeeting(); renderHome();
      tasks = {}; ev.tasks.forEach((t) => { tasks[t.id] = t; }); renderTasks();
      break;
    case "task": tasks[ev.task.id] = ev.task; renderTasks(); break;
    case "state": setState(ev.state, ev.detail); break;
    case "transcript":
      // streamed turns are already on screen; the final transcript only fills in non-streamed replies
      if (ev.role === "user") { bubble("user", ev.text); streamed = false; clearSteps(); setHeard(ev.text); }
      else if (!streamed) { bubble("assistant", ev.text); $("#caption").textContent = ev.text; }
      live = null;
      break;
    case "assistant_delta":
      if (!live) { if (!ev.text.trim()) break; live = bubble("assistant", ""); }
      live.textContent += ev.text;
      $("#caption").textContent += ev.text;
      streamed = true;
      $("#log").scrollTop = $("#log").scrollHeight;
      break;
    case "tool": live = null; addStep(ev); break; // live = null: text after a tool starts a new bubble
    case "tool_end": endStep(ev); break;
    case "file": showFile(ev); break;
    case "screen": // every frame sent to Claude is shown
      $("#screenBtn").classList.remove("flash"); void $("#screenBtn").offsetWidth; $("#screenBtn").classList.add("flash");
      toast("Ekran görüntüsü Claude'a gönderildi " + new Date(ev.ts * 1000).toLocaleTimeString("tr-TR"));
      break;
    case "permission_request": permCard(ev); break;
    case "permission_resolved": { const c = $("#perm-" + ev.id); if (c) c.remove(); break; }
    case "note": addNote(ev); break;
    // a conversation in progress stays on the stage, even when a character switch ends the meeting record
    case "meeting": meeting = ev.meeting; homeOff = !!meeting || homeOff; renderMeeting(); renderHome(); break;
    case "fact": { const li = document.createElement("li"); li.textContent = ev.text; $("#facts").append(li); break; }
    case "listening": $("#listen").setAttribute("aria-pressed", String(!ev.on)); listening = ev.on; setState(window.currentState); break;
    case "usage":
      if (ev.today) usage.today = ev.today;
      if (ev.rate) usage.rates[ev.rate.type] = ev.rate;
      if (ev.week) usage.week = ev.week;
      renderUsage();
      break;
    case "error": if (ev.code === "character") savingChar = false; if (ev.code === "tts") ttsNote = ev.message; toast(ev.message); flashFace(ev.code === "rate_limit" ? "yorgun" : "uzgun"); break;
  }
}

// controls
$("#say").onsubmit = (e) => { e.preventDefault(); const t = $("#text").value.trim(); if (t) send({ type: "text", text: t }); $("#text").value = ""; };
// Sözünü kes / Esc only cut the reply; Sustur (pressed = muted) stops listening
const interrupt = () => send({ type: "interrupt" });
$("#stop").onclick = interrupt;
$("#screenBtn").onclick = () => send({ type: "set", key: "screen", value: !config.screen });
$("#taskBtn").onclick = () => { const t = $("#text").value.trim(); if (t) send({ type: "start_task", prompt: t }); $("#text").value = ""; };
$("#endBtn").onclick = () => { homeOff = false; send({ type: "end_meeting" }); };
$("#homeBtn").onclick = () => { homeOff = !homeOff; renderHome(); };
$("#newChar").onclick = () => openCharForm(null);
$("#charCancel").onclick = () => { $("#charForm").hidden = true; };
$("#charForm").onsubmit = (e) => {
  e.preventDefault();
  const f = e.target.elements;
  savingChar = true;
  send({ type: "save_character", id: f.id.value || null, name: f.name.value, prompt: f.prompt.value,
         voice: f.voice.value || null, workspace: f.workspace.value.trim() || null });
};
$("#ring").onclick = () => { $("#usage").open = !$("#usage").open; };
$("#preview-close").onclick = () => { $("#preview").hidden = true; };
$("#listen").onclick = () => send({ type: "listen", on: $("#listen").getAttribute("aria-pressed") === "true" });
// Odak hides the work steps panel; Küçült is a CSS compact layout (a real mini window needs the shell)
for (const [btn, cls] of [["#focusBtn", "focus"], ["#compactBtn", "compact"]])
  $(btn).onclick = () => $(btn).setAttribute("aria-pressed", String(document.body.classList.toggle(cls)));
$("#drawer").addEventListener("toggle", logChanged);
const showSettings = (on) => { $("#settings").hidden = !on; $("#settingsBtn").setAttribute("aria-expanded", String(on)); };
$("#settingsBtn").onclick = () => showSettings($("#settings").hidden);
$("#settingsClose").onclick = () => showSettings(false);
document.querySelectorAll("[data-key]").forEach((el) => el.addEventListener("change", () => {
  let v = el.type === "checkbox" ? el.checked : el.value;
  if (el.type === "number") { v = Number(v); if (!el.value || v < +el.min || v > +el.max) return void (el.value = config[el.dataset.key] ?? ""); } // an emptied field would send 0
  send({ type: "set", key: el.dataset.key, value: v });
}));

const pttDown = () => { $("#ptt").classList.add("down"); send({ type: "ptt", down: true }); };
const pttUp = () => { if ($("#ptt").classList.contains("down")) { $("#ptt").classList.remove("down"); send({ type: "ptt", down: false }); } };
$("#ptt").addEventListener("pointerdown", pttDown);
$("#ptt").addEventListener("pointerup", pttUp);
$("#ptt").addEventListener("pointerleave", pttUp);
$("#ptt").addEventListener("pointercancel", pttUp);
window.addEventListener("blur", pttUp); // Space held while the window loses focus: the keyup never comes
const typing = () => ["INPUT", "SELECT", "TEXTAREA"].includes(document.activeElement.tagName);
document.addEventListener("keydown", (e) => {
  if (e.code === "Space" && !typing() && !e.repeat) { e.preventDefault(); pttDown(); }
  if (e.code === "Escape") { if (!$("#settings").hidden) showSettings(false); else interrupt(); }
});
document.addEventListener("keyup", (e) => { if (e.code === "Space") pttUp(); }); // also when focus moved into a field meanwhile

connect();

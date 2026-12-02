"use strict";
// First-run wizard: Claude Code -> uv -> engine env -> start. Re-runs on every launch;
// when everything is in place it passes straight through (uv sync is a no-op then).
const { invoke, Channel } = window.__TAURI__.core;
const $ = (s) => document.querySelector(s);
const lines = [];

function mark(id, ok) {
  const li = $("#" + id);
  li.className = ok ? "ok" : "bad";
  li.querySelector(".mark").textContent = ok ? "✓" : "✗";
}
function say(html) { $("#msg").innerHTML = html; }
function buttons(list) {
  const box = $("#actions");
  box.replaceChildren(...list.map(([label, fn]) => {
    const b = document.createElement("button");
    b.textContent = label;
    b.onclick = () => { box.replaceChildren(); fn(); };
    return b;
  }));
  box.firstChild && box.firstChild.focus();
}
function logChannel() {
  const ch = new Channel();
  ch.onmessage = (line) => {
    lines.push(line);
    if (lines.length > 6) lines.shift();
    $("#log").textContent = lines.join("\n");
  };
  return ch;
}
function fail(html) { say(html); buttons([["Tekrar dene", run]]); }

async function run() {
  lines.length = 0;
  $("#log").textContent = "";
  say("Kontrol ediliyor…");
  const s = await invoke("status");

  if (!s.claude) {
    mark("c-claude", false);
    return fail("Claude Code bulunamadı. <b>claude.com/claude-code</b> adresinden kurun, sonra tekrar deneyin.");
  }
  if (s.logged_in === false) {
    mark("c-claude", false);
    return fail("Claude Code'a giriş yapılmamış. Terminalde <code>claude</code> yazıp giriş yapın, sonra tekrar deneyin.");
  }
  mark("c-claude", true);

  if (!s.uv) {
    mark("c-uv", false);
    say("Motor için <b>uv</b> gerekiyor. Resmî kurulum betiğini (astral.sh) indirip çalıştırayım mı? Kabuk ayarlarınız değişmez.");
    return buttons([["uv'yi kur", installUv], ["Tekrar dene", run]]);
  }
  mark("c-uv", true);

  say("Motor hazırlanıyor. İlk kurulumda Python ve kütüphaneler indirilir, birkaç dakika sürebilir.");
  try {
    await invoke("sync_engine", { onLine: logChannel() });
  } catch (e) {
    mark("c-engine", false);
    return fail("Motor kurulamadı: " + escapeHtml(String(e)) + ". İnternet bağlantınızı kontrol edip tekrar deneyin.");
  }
  mark("c-engine", true);

  say("Başlatılıyor…");
  try {
    await invoke("start_engine"); // opens the main window and closes this one
  } catch (e) {
    mark("c-engine", false);
    fail("Motor başlamadı: " + escapeHtml(String(e)));
  }
}

async function installUv() {
  say("uv kuruluyor…");
  try {
    await invoke("install_uv", { onLine: logChannel() });
  } catch (e) {
    return fail("uv kurulamadı: " + escapeHtml(String(e)));
  }
  run();
}

function escapeHtml(t) {
  return t.replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
}

run().catch((e) => fail("Beklenmeyen hata: " + escapeHtml(String(e))));

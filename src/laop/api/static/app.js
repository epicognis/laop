// Minimal LAOP web client: streams /v1/chat over SSE (via fetch, so the bearer token is a header).
"use strict";

const $ = (id) => document.getElementById(id);
const store = {
  get(k) { try { return localStorage.getItem(k); } catch { return null; } },
  set(k, v) { try { localStorage.setItem(k, v); } catch { /* ignore */ } },
  del(k) { try { localStorage.removeItem(k); } catch { /* ignore */ } },
};

let history = [];
let controller = null;

function token() { return store.get("laop_token") || ""; }

function showAuth(show) {
  $("auth").style.display = show ? "flex" : "none";
  if (show) $("token").focus();
}

function add(role, text, cls = "") {
  const div = document.createElement("div");
  div.className = `msg ${role} ${cls}`.trim();
  div.textContent = text;
  $("log").appendChild(div);
  $("log").scrollTop = $("log").scrollHeight;
  return div;
}

function meta(text) {
  const div = document.createElement("div");
  div.className = "meta";
  div.textContent = text;
  $("log").appendChild(div);
}

async function api(path, opts = {}) {
  const res = await fetch(path, {
    ...opts,
    headers: { "Authorization": `Bearer ${token()}`, "Content-Type": "application/json", ...(opts.headers || {}) },
  });
  if (res.status === 401) { showAuth(true); throw new Error("unauthorized: enter your API token"); }
  if (!res.ok) {
    let msg = `HTTP ${res.status}`;
    try { msg = (await res.json()).error.message; } catch { /* keep default */ }
    throw new Error(msg);
  }
  return res;
}

async function loadModels() {
  try {
    const data = await (await api("/v1/models")).json();
    const sel = $("model");
    sel.innerHTML = "";
    for (const m of data.models) {
      const o = document.createElement("option");
      o.value = m.id;
      o.textContent = `${m.id} (${m.parameter_size} ${m.quantization})`;
      if (m.id === data.default) o.selected = true;
      sel.appendChild(o);
    }
    showAuth(false);
  } catch (e) {
    add("assistant", e.message, "error");
  }
}

// Parse an SSE byte stream into {event, data} objects.
async function* sseEvents(body) {
  const reader = body.getReader();
  const decoder = new TextDecoder();
  let buf = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buf += decoder.decode(value, { stream: true });
    let idx;
    while ((idx = buf.indexOf("\n\n")) >= 0) {
      const raw = buf.slice(0, idx);
      buf = buf.slice(idx + 2);
      let event = "message", data = "";
      for (const line of raw.split("\n")) {
        if (line.startsWith("event: ")) event = line.slice(7);
        else if (line.startsWith("data: ")) data += line.slice(6);
      }
      yield { event, data: data ? JSON.parse(data) : {} };
    }
  }
}

async function send(text) {
  history.push({ role: "user", content: text });
  add("user", text);
  const out = add("assistant", "");
  $("send").textContent = "Stop";
  controller = new AbortController();
  let reply = "";
  try {
    const res = await api("/v1/chat", {
      method: "POST",
      body: JSON.stringify({ messages: history, model: $("model").value || undefined, stream: true }),
      signal: controller.signal,
    });
    for await (const { event, data } of sseEvents(res.body)) {
      if (event === "token") { reply += data.text; out.textContent = reply; $("log").scrollTop = $("log").scrollHeight; }
      else if (event === "done") {
        const u = data.usage;
        meta(`${u.completion_tokens} tokens · ${u.generation_tok_per_s} tok/s · ${u.total_s}s · ${data.finish_reason}`);
      } else if (event === "error") { out.classList.add("error"); out.textContent = reply + `\n[${data.code}] ${data.message}`; }
    }
  } catch (e) {
    if (e.name === "AbortError") meta("stopped");
    else { out.classList.add("error"); out.textContent = reply + (reply ? "\n" : "") + e.message; }
  } finally {
    controller = null;
    $("send").textContent = "Send";
    if (reply) history.push({ role: "assistant", content: reply });
    else history.pop();
  }
}

$("form").addEventListener("submit", (e) => {
  e.preventDefault();
  if (controller) { controller.abort(); return; }
  const text = $("input").value.trim();
  if (!text) return;
  $("input").value = "";
  send(text);
});
$("input").addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); $("form").requestSubmit(); }
});
$("new").addEventListener("click", () => { history = []; $("log").innerHTML = ""; });
$("logout").addEventListener("click", () => { store.del("laop_token"); showAuth(true); });
$("save").addEventListener("click", () => { store.set("laop_token", $("token").value.trim()); $("token").value = ""; loadModels(); });

if (token()) loadModels(); else showAuth(true);

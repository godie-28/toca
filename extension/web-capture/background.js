/* Barrerapp Web Capture — service worker: profile label, deduplication, local queue and the native host.
 *
 * Transport: Chrome native messaging (chrome.runtime.sendNativeMessage → com.barrerapp.web_capture), a local
 * process Chrome starts itself; no network, no HTTP. The host writes to Barrerapp's spool, so Barrerapp does
 * not need to be open. If the host cannot be reached, records wait in chrome.storage.local and are retried.
 */
const HOST = "com.barrerapp.web_capture";
const LABEL_RE = /^[a-z0-9][a-z0-9_-]{0,31}$/;
const MAX_QUEUE = 1000, MAX_SEEN = 600, MAX_CONVS = 400, HEALTH_EVERY = 6 * 3600 * 1000;

const get = (keys) => chrome.storage.local.get(keys);
const set = (obj) => chrome.storage.local.set(obj);

async function identity() {
  let { install, label } = await get(["install", "label"]);
  if (!install) {
    install = [...crypto.getRandomValues(new Uint8Array(8))].map((b) => b.toString(16).padStart(2, "0")).join("");
    await set({ install });
  }
  return { install, label: LABEL_RE.test(label || "") ? label : null };
}

function native(msg) {
  return new Promise((resolve) => {
    try {
      chrome.runtime.sendNativeMessage(HOST, msg, (reply) => {
        const err = chrome.runtime.lastError;
        resolve(err ? { ok: false, error: "host_unreachable", detail: String(err.message || "").slice(0, 120) } : reply || { ok: false, error: "empty" });
      });
    } catch (e) {
      resolve({ ok: false, error: "host_unreachable" });
    }
  });
}

async function setStatus(patch) {
  const { status = {} } = await get("status");
  await set({ status: { ...status, ...patch, at: Date.now() } });
}

let chain = Promise.resolve();
const serial = (fn) => (chain = chain.then(fn, fn));

/** Records not seen before in this profile go to the queue; the queue goes to the host. */
function capture(records) {
  return serial(async () => {
    const { seen = {}, queue = [] } = await get(["seen", "queue"]);
    let added = 0;
    for (const r of records) {
      const c = r.source + "|" + r.conversation;
      const s = seen[c] || (seen[c] = { keys: [], at: 0 });
      if (s.keys.includes(r.key)) continue;
      s.keys.push(r.key);
      if (s.keys.length > MAX_SEEN) s.keys.splice(0, s.keys.length - MAX_SEEN);
      s.at = Date.now();
      queue.push(r);
      added++;
    }
    const convs = Object.keys(seen);
    if (convs.length > MAX_CONVS) convs.sort((a, b) => seen[a].at - seen[b].at).slice(0, convs.length - MAX_CONVS).forEach((k) => delete seen[k]);
    await set({ seen, queue: queue.slice(-MAX_QUEUE) });
    return added;
  }).then(flush);
}

function flush() {
  return serial(async () => {
    const { queue = [] } = await get("queue");
    if (!queue.length) return;
    const { install, label } = await identity();
    if (!label) return setStatus({ state: "no_label" });
    const batch = queue.slice(0, 50);
    const reply = await native({ type: "batch", profile: label, install, records: batch });
    if (reply.ok || reply.disabled) {
      const { queue: now = [] } = await get("queue");
      await set({ queue: now.slice(batch.length) });
      const { sent = 0 } = await get("sent");
      await set({ sent: sent + (reply.accepted || 0) });
      const patch = { state: reply.disabled ? "disabled" : "ok", sources: reply.sources || null, error: null };
      if (reply.accepted) patch.last_sent = Date.now();
      await setStatus(patch);
      if (!reply.disabled && now.length > batch.length) setTimeout(flush, 0);
    } else {
      await setStatus({ state: reply.error === "host_unreachable" ? "host_unreachable" : "error", error: reply.error,
                        detail: reply.detail || null });
      chrome.alarms.create("retry", { delayInMinutes: 1 });
    }
  });
}

async function health(msg) {
  if (msg.diag && typeof msg.diag === "object") {          // structure fingerprint: local only, never sent to the host
    const { diagnostic = {} } = await get("diagnostic");
    diagnostic[msg.source] = msg.diag;
    await set({ diagnostic });
  }
  const { health = {} } = await get("health");
  const prev = health[msg.source];
  health[msg.source] = { state: msg.state, detail: msg.detail || "", version: msg.version, at: Date.now() };
  await set({ health });
  const { install, label } = await identity();
  if (!label) return;
  // a new extension version is always reported at once (Barrerapp shows «Recarga la extensión» until it knows)
  if (prev && prev.state === msg.state && prev.detail === (msg.detail || "") && prev.version === msg.version
      && Date.now() - (prev.sent || 0) < HEALTH_EVERY) {
    health[msg.source].sent = prev.sent;
    return set({ health });
  }
  const reply = await native({ type: "health", profile: label, install, source: msg.source, state: msg.state,
                               detail: msg.detail || "", version: msg.version });
  if (reply.ok) {
    health[msg.source].sent = Date.now();
    await set({ health });
  }
}

chrome.runtime.onMessage.addListener((msg, sender, respond) => {
  if (sender.id !== chrome.runtime.id || !msg || typeof msg !== "object") return false;
  if (msg.type === "known") {
    get("seen").then(({ seen = {} }) => {
      const s = seen[msg.source + "|" + msg.conversation];
      respond({ known: !!s, keys: s ? s.keys : [] });
    });
    return true;
  }
  if (msg.type === "capture" && Array.isArray(msg.records)) {
    capture(msg.records).then(() => respond({ ok: true }));
    return true;
  }
  if (msg.type === "health") {
    health(msg).then(() => respond({ ok: true }));
    return true;
  }
  if (msg.type === "probe" && msg.data && typeof msg.data === "object") {   // local only: never sent to the host
    get("probe").then(({ probe = [] }) => set({ probe: probe.concat([{ at: Date.now(), source: msg.source, ...msg.data }]).slice(-80) }))
      .then(() => respond({ ok: true }));
    return true;
  }
  if (msg.type === "ping") {                                    // options page: test the connection now
    identity().then(({ install, label }) => native({ type: "ping", profile: label, install })).then(async (r) => {
      await setStatus(r.ok ? { state: r.enabled ? "ok" : "disabled", sources: r.sources, error: null }
                           : { state: r.error === "host_unreachable" ? "host_unreachable" : "error", error: r.error });
      respond(r);
    });
    return true;
  }
  if (msg.type === "label_changed") {
    flush().then(() => respond({ ok: true }));
    return true;
  }
  return false;
});

chrome.alarms.onAlarm.addListener((a) => { if (a.name === "retry") flush(); });
chrome.runtime.onStartup.addListener(() => flush());
chrome.runtime.onInstalled.addListener(() => identity());

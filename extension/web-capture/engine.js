/* Barrerapp Web Capture — capture engine shared by the platform adapters (content script, isolated world).
 *
 * Only runs on https://chatgpt.com and https://claude.ai (manifest + the guard below). Reads the text of the
 * conversation messages, nothing else: no page HTML, no attachments, images, forms, keys or clipboard.
 * Each platform lives in its own adapter (adapters/*.js) that only answers: which elements are messages, their
 * role, a stable id if the page has one, whether a reply is still streaming, the conversation id and title.
 *
 * Incremental and history-safe: opening a conversation never imports what is already on screen (baseline) unless
 * this profile already captured part of that conversation (then reload / reopen only fill gaps; ids dedupe).
 * The baseline window starts when the first message is drawn (a slow page can draw its history seconds after the
 * navigation), and new messages only ever appear after the ones already on screen: anything drawn above a known
 * message (older turns loaded on scroll) or a whole thread drawn again is history, never new.
 * Replies are sent once complete (not streaming and quiet for a moment). If the page structure changes and
 * nothing recognisable is found, it stays silent and reports «degraded»; it never sends guesses.
 */
(() => {
  "use strict";
  if (globalThis.BarrerappCapture) return;
  const VERSION = "1.0.6";
  const HOSTS = ["chatgpt.com", "claude.ai"];
  const T = { scan: 150, poll: 2000, userQuiet: 800, assistantQuiet: 2500, forceAfter: 90000,
              settleQuiet: 1500, settleMax: 8000, degradedAfter: 12000, maxText: 100000 };
  const SKIP = "button,svg,img,picture,video,audio,canvas,iframe,object,embed,input,textarea,select,form,noscript," +
               "style,script,template,[role=button],[role=toolbar],[role=img],[aria-hidden='true'],[hidden],.sr-only";   // + screen-reader labels
  const BLOCK = new Set(["P", "DIV", "LI", "UL", "OL", "PRE", "BLOCKQUOTE", "H1", "H2", "H3", "H4", "H5", "H6", "TR",
                         "TABLE", "SECTION", "ARTICLE", "HR", "DETAILS", "SUMMARY", "FIGURE"]);

  /** Visible message text only: skips controls, media, hidden nodes and anything the adapter marks as chrome. */
  function textOf(root, extraSkip) {
    const sel = extraSkip ? SKIP + "," + extraSkip : SKIP;
    let out = "";
    const walk = (node) => {
      for (let n = node.firstChild; n; n = n.nextSibling) {
        if (n.nodeType === 3) out += n.nodeValue;
        else if (n.nodeType === 1) {
          if (n.matches(sel)) continue;
          if (n.tagName === "BR") { out += "\n"; continue; }
          const block = BLOCK.has(n.tagName);
          if (block) out += "\n";
          walk(n);
          if (block) out += "\n";
        }
      }
    };
    walk(root);
    return out.replace(/[ \t ]+\n/g, "\n").replace(/\n{3,}/g, "\n\n").trim()
              .slice(0, T.maxText);
  }

  /** Structure only, never content, kept inside the browser (chrome.storage.local, never sent to Barrerapp):
   *  attribute names, which attributes carry a role value (user / assistant…), test ids with digits masked, custom
   *  element tags, open shadow roots and iframes — enough to adapt a changed site without reading a conversation. */
  function fingerprint() {
    const ROLE_VALUES = /^(user|assistant|human|ai|bot|model|system|tool)$/i;
    const names = new Set(), ids = new Set(), tags = new Set(), roleAttrs = new Map(), aria = new Set();
    let shadows = 0, frames = 0, seen = 0;
    const visit = (root) => {
      for (const el of root.querySelectorAll("*")) {
        if (++seen > 60000) return;
        if (el.tagName.includes("-")) tags.add(el.tagName.toLowerCase());
        if (el.tagName === "IFRAME") frames++;
        for (const a of el.getAttributeNames()) {
          if (a.startsWith("data-") && !a.startsWith("data-app-shell-")) names.add(a);
          const v = el.getAttribute(a);
          if (v && ROLE_VALUES.test(v) && a !== "class") {
            const k = a + "=" + v.toLowerCase();
            roleAttrs.set(k, (roleAttrs.get(k) || 0) + 1);
          }
        }
        const r = el.getAttribute("role");
        if (r && /^[a-z]{2,20}$/.test(r)) aria.add(r);
        const t = el.getAttribute("data-testid") || el.getAttribute("data-test-id");
        if (t && /^[A-Za-z0-9_:.-]{1,50}$/.test(t)) ids.add(t.replace(/[0-9a-f]{8,}|[0-9]+/gi, "#"));
        if (el.shadowRoot) { shadows++; visit(el.shadowRoot); }
      }
    };
    visit(document);
    // the shape of turn-like containers: attribute names only (own and descendants) plus role-valued attributes inside
    const turns = [...document.querySelectorAll("[data-turn-key], [data-content-search-turn-key], [data-thread-find-target], article")]
      .slice(0, 6).map((el) => {
        const inner = new Set(), roles = new Set();
        for (const c of [el, ...el.querySelectorAll("*")].slice(0, 3000)) {
          for (const a of c.getAttributeNames()) {
            if (a.startsWith("data-") || a === "role" || a === "aria-label") inner.add(a);
            const v = c.getAttribute(a);
            if (v && ROLE_VALUES.test(v) && a !== "class") roles.add(a + "=" + v.toLowerCase());
          }
        }
        return { tag: el.tagName.toLowerCase(), own: el.getAttributeNames().filter((a) => a !== "class" && a !== "style"),
                 inner: [...inner].sort().slice(0, 60), roles: [...roles] };
      });
    return { turns, at: Date.now(), path: location.pathname.replace(/[0-9a-f-]{8,}/gi, "#"), roleAttrs: Object.fromEntries(roleAttrs),
             attrs: [...names].sort().slice(0, 150), testids: [...ids].sort().slice(0, 80), tags: [...tags].sort().slice(0, 40),
             aria: [...aria].sort(), shadows, frames, elements: seen };
  }

  const norm = (s) => s.replace(/\s+/g, " ").trim();

  async function sha(s) {
    const b = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(s));
    return [...new Uint8Array(b)].slice(0, 12).map((x) => x.toString(16).padStart(2, "0")).join("");
  }

  function start(adapter, env = {}) {
    const loc = env.location || location;
    if (!HOSTS.includes(loc.hostname)) return null;            // never outside the two authorized sites
    const send = env.send || ((msg) => new Promise((resolve) => {
      try {
        chrome.runtime.sendMessage(msg, (r) => { void chrome.runtime.lastError; resolve(r || null); });
      } catch (e) { stop(); resolve(null); }                     // extension reloaded: this page goes quiet
    }));

    let conv, convSince = 0, settling = false, settleStart = 0, lastNewAt = 0, known = false, liveBefore = 0;
    let entries = new WeakMap(), baselineKeys = new Set(), seenKeys = new Set(), pending = [], lastTitle = null, lastHealth = "", lastProbe = "", draft = false, busy = false, again = false;
    let timer = null, poller = null, observer = null, stopped = false;

    const keyOf = async (m, text, occ) => m.key ? "id:" + m.key : "h:" + await sha(m.role + "|" + occ + "|" + norm(text));

    function list() {
      try { return adapter.messages(document).filter((m) => m && m.el && (m.role === "user" || m.role === "assistant")); }
      catch (e) { return []; }
    }

    function health(found, texts) {
      let state = "ok", detail = "";
      if (!conv) state = "idle";
      else if (Date.now() - convSince > T.degradedAfter) {
        // a conversation page with nothing recognisable after 12 s is degraded, never a silent «idle»
        if (!found) { state = "degraded"; detail = adapter.ready(document) ? "sin mensajes reconocibles" : "conversación sin estructura reconocible"; }
        else if (found && !texts) { state = "degraded"; detail = "mensajes sin texto"; }
      } else return;
      if (state + detail === lastHealth) return;
      lastHealth = state + detail;
      send({ type: "health", source: adapter.source, state, detail, version: VERSION,
             diag: state === "degraded" ? fingerprint() : null });   // stays in the browser (service worker)
    }

    /** Records leave without waiting for the host: the service worker keeps its own persistent queue. */
    async function emit(items, convId, title) {
      const records = [];
      for (const { m, e, index } of items) {
        e.key = await keyOf(m, e.text, index);
        if (baselineKeys.has(e.key)) { e.baseline = true; continue; }
        e.sent = true;
        records.push({ source: adapter.source, conversation: convId, key: e.key, role: m.role, text: e.text,
                       title, ts: m.role === "user" ? e.first : e.changed });
      }
      if (records.length) send({ type: "capture", source: adapter.source, records });
    }

    async function onConversation(id, now, msgs) {
      // a new chat just got its id: keep its messages — only if something was actually written on the new-chat page;
      // opening an existing conversation from the home page is a navigation (its history stays out)
      if (conv === null && id && draft) { conv = id; convSince = now; draft = false; return; }
      draft = false;
      if (conv) await emit(pending.filter((p) => p.m.role === "user"), conv, lastTitle);  // left before the quiet wait
      pending = [];
      if (conv !== undefined) {                                  // SPA navigation: what is still on screen is the old page
        entries = new WeakMap();
        for (const m of msgs) entries.set(m.el, { stale: true });
      }
      conv = id; convSince = now; baselineKeys = new Set(); seenKeys = new Set();
      settling = !!id; settleStart = lastNewAt = 0; known = false; liveBefore = 0;   // the window opens with the first message
      if (id) {
        const r = await send({ type: "known", source: adapter.source, conversation: id });
        known = !!(r && r.known);
        seenKeys = new Set((r && r.keys) || []);
      }
    }

    /** End of the settle window. A conversation this profile already captured (reload, reopen): what comes after
     *  the first message it already has is a gap to fill; what comes before is history and stays out. */
    function settle(msgs) {
      settling = false;
      if (!known) return;
      let after = false;
      for (const m of msgs) {
        const e = entries.get(m.el);
        if (!e || e.stale || !e.key) continue;
        if (seenKeys.has(e.key)) after = true;
        if (after && e.baseline) { e.baseline = false; baselineKeys.delete(e.key); }
      }
    }

    async function scan() {
      if (stopped) return;
      if (busy) { again = true; return; }
      busy = true;
      try {
        const now = Date.now();
        let msgs = list();
        const id = adapter.conversationId(loc);
        if (id !== conv) { await onConversation(id, now, msgs); msgs = list(); }
        const staleOnScreen = msgs.some((m) => (entries.get(m.el) || {}).stale);
        // the previous page is gone and this conversation starts drawing its own history (slow load): baseline again
        if (!settling && conv && !liveBefore && !staleOnScreen && msgs.length) { settling = true; settleStart = 0; }
        if (settling && !settleStart && msgs.length) settleStart = lastNewAt = now;    // the window opens with what is on screen
        if (settling && settleStart && (now - lastNewAt >= T.settleQuiet || now - settleStart >= T.settleMax)) settle(msgs);
        // new messages are appended at the end: a fresh element above one already registered is history (older turns
        // loaded on scroll); if every element is fresh, the page drew the same thread again (the old part is history)
        let lastOld = -1;
        msgs.forEach((m, i) => { const x = entries.get(m.el); if (x && !x.stale) lastOld = i; });
        if (lastOld < 0 && liveBefore) lastOld = Math.min(liveBefore, msgs.length) - 1;
        const occ = new Map(), ready = [];
        pending = [];
        let texts = 0, live = 0;
        for (const [i, m] of msgs.entries()) {
          let e = entries.get(m.el);
          if (e && e.stale) continue;
          live++;
          const fresh = !e;
          if (fresh) {
            e = { first: now, changed: now, text: "", sent: false, baseline: settling || i <= lastOld };
            entries.set(m.el, e);
            if (settling) lastNewAt = now;
            if (conv === null) draft = msgs.length <= 2;           // a first message, not a history rendering
          }
          if (fresh || !(e.sent || e.baseline)) {
            const text = adapter.label ? textOf(m.content || m.el, adapter.skip).replace(adapter.label, "")
                                       : textOf(m.content || m.el, adapter.skip);
            if (text !== e.text) { e.text = text; e.changed = now; }
          }
          if (!e.text) continue;
          texts++;
          const n = norm(e.text), k = m.role + "|" + n;
          const index = occ.get(k) || 0;
          occ.set(k, index + 1);
          if (fresh && (e.baseline || m.key)) {
            e.key = await keyOf(m, e.text, index);
            if (e.baseline) baselineKeys.add(e.key);
            else if (baselineKeys.has(e.key)) e.baseline = true;  // the page re-rendered an old message
          }
          if (e.sent || e.baseline) continue;
          const quiet = now - e.changed;
          const done = m.role === "user" ? quiet >= T.userQuiet
            : (!adapter.isStreaming(m, document) && quiet >= (adapter.assistantQuiet || T.assistantQuiet)) || quiet >= T.forceAfter;
          if (done && conv) ready.push({ m, e, index });
          else pending.push({ m: { role: m.role, key: m.key }, e, index });
        }
        liveBefore = live;
        health(live, texts);
        if (adapter.probe) {                                     // structure-only probe, stays in the browser
          try {
            const p = JSON.stringify(adapter.probe(document));
            if (p !== lastProbe) { lastProbe = p; send({ type: "probe", source: adapter.source, data: JSON.parse(p) }); }
          } catch (e) { /* a probe never breaks capture */ }
        }
        lastTitle = adapter.title(document);
        if (ready.length) await emit(ready, conv, lastTitle);
      } catch (err) {
        /* silent by design: a page change must never break the site or produce garbage */
      } finally {
        busy = false;
        if (again) { again = false; schedule(); }
      }
    }

    function schedule() {
      if (timer || stopped) return;
      timer = setTimeout(() => { timer = null; scan(); }, T.scan);
    }

    function stop() {
      stopped = true;
      if (observer) observer.disconnect();
      clearInterval(poller);
      clearTimeout(timer);
    }

    observer = new MutationObserver(schedule);
    observer.observe(document.documentElement, { childList: true, subtree: true, characterData: true, attributes: true,
      attributeFilter: ["data-is-streaming", "data-message-id", "data-message-author-role", "data-testid"] });
    poller = setInterval(scan, T.poll);                          // quiet timers + SPA navigation without mutations
    scan();
    return { stop, scan, state: () => ({ conv, settling, known }) };
  }

  globalThis.BarrerappCapture = { start, textOf, version: VERSION, timings: T };
})();

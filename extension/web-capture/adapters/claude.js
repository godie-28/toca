/* Barrerapp Web Capture — Claude adapter (https://claude.ai only).
 * User turns: [data-testid="user-message"]. Assistant turns: the element carrying data-is-streaming (true while
 * the reply is being written), with the response font classes only as a fallback. No platform message id is
 * exposed, so the engine derives one from role + position among equal texts + text. Conversation: /chat/<id>. */
BarrerappCapture.start({
  source: "claude_web",
  conversationId(loc) {
    const m = loc.pathname.match(/\/chat\/([A-Za-z0-9-]{8,100})(?:\/|$)/);
    return m ? m[1] : null;
  },
  title(doc) {
    const t = (doc.title || "").replace(/\s*[|·–-]\s*Claude\s*$/i, "").trim();
    return t && !/^claude$/i.test(t) && t.length <= 200 ? t : null;
  },
  messages(doc) {
    const user = [...doc.querySelectorAll("[data-testid='user-message']")].map((el) => ({ el, role: "user" }));
    let bot = [...doc.querySelectorAll("[data-is-streaming]")];
    if (!bot.length) bot = [...doc.querySelectorAll(".font-claude-response, .font-claude-message")];
    const all = user.concat(bot.map((el) => ({ el, role: "assistant" })))
      .filter((m, _, arr) => !arr.some((o) => o.el !== m.el && o.el.contains(m.el)));
    return all.sort((a, b) => (a.el.compareDocumentPosition(b.el) & Node.DOCUMENT_POSITION_FOLLOWING ? -1 : 1));
  },
  isStreaming(m) {
    return m.el.getAttribute("data-is-streaming") === "true" || !!m.el.closest("[data-is-streaming='true']");
  },
  ready(doc) {
    return !!doc.querySelector("[contenteditable='true'], fieldset textarea, textarea");
  },
  skip: "[data-testid*='attachment'], [data-testid*='file'], [data-testid='action-bar-copy']",
  label: /^\s*(claude (respondió|responded|said|dijo)|you said|dijiste|tú dijiste)\s*:\s*/i,   // screen-reader label, never text
  /** Local-only probe (kept in the browser, never sent to Barrerapp): counts and states, no text. */
  probe(doc) {
    const users = doc.querySelectorAll("[data-testid='user-message']"), bot = doc.querySelectorAll("[data-is-streaming]");
    return { users: users.length, replies: bot.length,
             streaming: [...new Set([...bot].map((n) => n.getAttribute("data-is-streaming")))],
             fallback: doc.querySelectorAll(".font-claude-response, .font-claude-message").length,
             srOnly: doc.querySelectorAll("[data-is-streaming] .sr-only, [data-testid='user-message'] .sr-only").length,
             visible: document.visibilityState, path: (location.pathname.match(/^\/[a-z]+/) || [""])[0] };
  },
});

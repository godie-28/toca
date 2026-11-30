/* Barrerapp Web Capture — ChatGPT adapter (https://chatgpt.com only).
 * Relies on semantic data attributes, not on styling classes. Three markup generations, tried in order:
 *   1. current thread (2026): turns [data-turn-key]; replies [data-conversation-role="assistant"]; the user's own message
 *      [data-user-message-bubble]; message id data-chatgpt-selection-message-id (verified on the owner's account
 *      through the structure-only diagnostic: no element carries data-conversation-role="user")
 *   2. data-message-author-role (user | assistant) + data-message-id
 *   3. turn containers data-turn (user | assistant) + data-turn-id / an inner data-message-id
 * Conversation id from the /c/<id> route. */
const ROLES = ["user", "assistant"];
const MSG_ID = "data-chatgpt-selection-message-id";
const STREAMING = /stream|generat|progress|pending|running|typing|thinking|loading|incomplete/i;
const cleanKey = (v) => (v || "").replace(/[^A-Za-z0-9_-]/g, "").slice(0, 100) || null;
const outermost = (els) => els.filter((el) => !els.some((o) => o !== el && o.contains(el)));
const token = (v) => (v == null ? null : /^[A-Za-z0-9_-]{1,24}$/.test(v) ? v : `<${v.length}>`);   // enumerations only

/** In the 2026 thread, data-conversation-role="assistant" marks a screen-reader label («ChatGPT dijo:»), not the reply.
 *  The reply body is, inside the same turn and outside the user's bubble, the reply's own selection container
 *  (data-chatgpt-selection-message-id) or else its markdown block. Never the label alone. */
function replyOf(label, bubbles, skip) {
  const turn = label.closest("[data-turn-key]") || label.parentElement;
  if (!turn) return null;
  const outside = (n) => !bubbles.some((u) => u.contains(n) || n.contains(u));
  const holders = outermost([...turn.querySelectorAll(`[${MSG_ID}]`)].filter(outside)).filter((h) => h !== label && !label.contains(h));
  const blocks = outermost([...turn.querySelectorAll("[data-markdown-text-style]")].filter(outside)).filter((h) => !label.contains(h));
  const body = holders.length === 1 ? holders[0] : blocks.length === 1 ? blocks[0] : holders[0] || blocks[0] || null;
  if (!body) return null;
  const text = BarrerappCapture.textOf(body, skip);
  if (!text || text === BarrerappCapture.textOf(label)) return null;          // only the label: not a reply
  const userIds = new Set(bubbles.map((u) => (u.closest(`[${MSG_ID}]`) || u).getAttribute(MSG_ID)).filter(Boolean));
  const id = holders.length === 1 ? holders[0].getAttribute(MSG_ID) : null;
  return { el: body, key: id && !userIds.has(id) ? cleanKey(id) : null };
}

/** The user's own id only when the holder contains this bubble and nothing else of the turn. */
function userId(bubble, turnOthers) {
  const holder = bubble.closest(`[${MSG_ID}]`);
  if (holder && !turnOthers.some((o) => holder.contains(o))) return cleanKey(holder.getAttribute(MSG_ID));
  const inner = [...bubble.querySelectorAll(`[${MSG_ID}]`)].map((n) => n.getAttribute(MSG_ID));
  return new Set(inner).size === 1 ? cleanKey(inner[0]) : null;
}

const SKIP = ".sr-only, [data-conversation-role], [data-testid*='attachment'], [data-testid*='file'], [class*='file-tile'], [data-composer-attachments]";

function threadMessages(doc) {
  const labels = outermost([...doc.querySelectorAll("[data-conversation-role='assistant']")]);
  const bubbles = outermost([...doc.querySelectorAll("[data-user-message-bubble]")])
    .filter((el) => el.getAttribute("data-user-message-bubble") !== "false");
  const replies = labels.map((l) => replyOf(l, bubbles, SKIP)).filter(Boolean);
  const users = bubbles.filter((u) => !replies.some((r) => r.el.contains(u)))
    .map((u) => ({ el: u, role: "user", key: userId(u, [...labels, ...replies.map((r) => r.el)]) }));
  return users.concat(replies.map((r) => ({ ...r, role: "assistant" })))
    .sort((a, b) => (a.el.compareDocumentPosition(b.el) & Node.DOCUMENT_POSITION_FOLLOWING ? -1 : 1));
}

BarrerappCapture.start({
  source: "chatgpt_web",
  conversationId(loc) {
    const m = loc.pathname.match(/\/c\/([A-Za-z0-9-]{8,100})(?:\/|$)/);
    return m ? m[1] : null;
  },
  title(doc) {
    const t = (doc.title || "").replace(/\s*[|·–-]\s*ChatGPT\s*$/i, "").trim();
    return t && !/^chatgpt$/i.test(t) && t.length <= 200 ? t : null;
  },
  messages(doc) {
    const thread = threadMessages(doc);
    if (thread.length) return thread;
    const byRole = outermost([...doc.querySelectorAll("[data-message-author-role]")])
      .map((el) => ({ el, role: el.getAttribute("data-message-author-role"), key: cleanKey(el.getAttribute("data-message-id")) }))
      .filter((m) => ROLES.includes(m.role));
    if (byRole.length) return byRole;
    return outermost([...doc.querySelectorAll("[data-turn]")]).map((el) => {
      const inner = el.querySelector("[data-message-id]");
      const content = el.querySelector(".markdown, [class*='markdown'], .whitespace-pre-wrap, [data-message-id]") || el;
      return { el, content, role: el.getAttribute("data-turn"),
               key: cleanKey(el.getAttribute("data-turn-id") || (inner && inner.getAttribute("data-message-id"))) };
    }).filter((m) => ROLES.includes(m.role));
  },
  isStreaming(m, doc) {
    // only the newest reply is ever written, so any turn still «in_progress» / aria-busy anywhere in the thread means
    // «not finished yet» for every reply not captured so far (verified on the owner's account: the state is not always
    // on the reply's nearest [data-turn-key])
    const states = [...doc.querySelectorAll("[data-talvt-turn-state]")].map((n) => n.getAttribute("data-talvt-turn-state"));
    return !!(states.some((s) => s && STREAMING.test(s)) || doc.querySelector("[data-turn-key][aria-busy='true'], [data-turn-key] [aria-busy='true']") ||
              m.el.closest("[aria-busy='true']") || m.el.querySelector(".result-streaming, [data-streaming='true']") ||
              doc.querySelector("[data-testid='stop-button'], button[aria-label='Stop streaming'], button[aria-label='Detener transmisión']"));
  },
  ready(doc) {
    return !!doc.querySelector("#prompt-textarea, form textarea, [contenteditable='true'], [data-composer-input]");
  },
  /** Local-only probe (kept in the browser, never sent to Barrerapp): enumerated attribute values on the newest
   *  turn while a reply is written, to confirm how this account signals «still writing». No text. */
  probe(doc) {
    const turns = doc.querySelectorAll("[data-turn-key]");
    const last = turns[turns.length - 1];
    const msgs = threadMessages(doc);
    const lastOf = (role) => [...msgs].reverse().find((m) => m.role === role);
    const where = (m) => !m ? "none" : m.key ? "own" : "shared-or-none";
    const vals = (sel, attr) => last ? [...new Set([last, ...last.querySelectorAll(sel)].map((n) => token(n.getAttribute(attr))).filter(Boolean))] : [];
    return { turns: turns.length, users: msgs.filter((m) => m.role === "user").length, replies: msgs.filter((m) => m.role === "assistant").length,
             talvt: vals("[data-talvt-turn-state]", "data-talvt-turn-state"), state: vals("[data-state]", "data-state").slice(0, 8),
             busy: !!(last && (last.closest("[aria-busy='true']") || last.querySelector("[aria-busy='true']"))),
             bubble: [...new Set([...doc.querySelectorAll("[data-user-message-bubble]")].map((n) => token(n.getAttribute("data-user-message-bubble"))))],
             userId: where(lastOf("user")), replyId: where(lastOf("assistant")),
             stopButton: !!doc.querySelector("[data-testid='stop-button']"),
             labels: doc.querySelectorAll("[data-conversation-role='assistant']").length,
             lastReplyChars: (() => { const r = lastOf("assistant"); return r ? BarrerappCapture.textOf(r.el, SKIP).length : 0; })(),
             lastUserChars: (() => { const u = lastOf("user"); return u ? BarrerappCapture.textOf(u.el, SKIP).length : 0; })() };
  },
  assistantQuiet: 5000,                                   // replies can pause while ChatGPT thinks
  skip: SKIP,
});

/* Options / popup: the profile label and the capture status of this Chrome profile. */
const LABEL_RE = /^[a-z0-9][a-z0-9_-]{0,31}$/;
const $ = (id) => document.getElementById(id);
const STATES = { ok: ["ok", "Conectado"], disabled: ["warn", "Desactivado en Barrerapp"], no_label: ["warn", "Falta la etiqueta"],
                 host_unreachable: ["bad", "Host no instalado o no responde"], error: ["bad", "Error"] };
const HEALTH = { ok: "funcionando", idle: "sin conversación abierta", degraded: "degradado", no_label: "sin etiqueta" };
const when = (t) => (t ? new Date(t).toLocaleString() : "—");

async function render() {
  const { label = "", status = {}, health = {}, queue = [], sent = 0 } = await chrome.storage.local.get(["label", "status", "health", "queue", "sent"]);
  if (document.activeElement !== $("label")) $("label").value = label;
  $("noLabel").hidden = !!label;
  const st = !label ? STATES.no_label : STATES[status.state] || ["", "Sin enviar todavía"];
  const rows = [["Estado", `<span class="dot ${st[0]}"></span>${st[1]}`]];
  for (const [src, name] of [["chatgpt_web", "ChatGPT"], ["claude_web", "Claude"]]) {
    const h = health[src];
    const off = status.sources && status.sources[src] === false ? " (desactivado en Barrerapp)" : "";
    rows.push([name, (h ? `${HEALTH[h.state] || h.state}${h.detail ? " — " + h.detail : ""}` : "aún no visto") + off]);
  }
  rows.push(["Enviados", String(sent)], ["En cola", String(queue.length)], ["Último envío", when(status.last_sent)]);
  if (status.error) rows.push(["Detalle", `<span class="err">${String(status.error).replace(/[<>&]/g, "")}</span>`]);
  $("state").innerHTML = rows.map(([k, v]) => `<dt>${k}</dt><dd>${v}</dd>`).join("");
}

async function saveLabel() {
  const v = $("label").value.trim().toLowerCase();
  if (!v) return;
  if (!LABEL_RE.test(v)) { $("hint").className = "hint err"; return; }
  $("hint").className = "hint";
  await chrome.storage.local.set({ label: v });
  chrome.runtime.sendMessage({ type: "label_changed" }, () => void chrome.runtime.lastError);
  $("save").textContent = "Guardado";
  setTimeout(() => ($("save").textContent = "Guardar"), 1200);
  render();
}
$("labelForm").addEventListener("submit", (e) => { e.preventDefault(); saveLabel(); });   // botón o Enter
$("label").addEventListener("change", saveLabel);                                        // al salir del campo
$("ping").addEventListener("click", () => {
  $("ping").disabled = true;
  chrome.runtime.sendMessage({ type: "ping" }, () => { void chrome.runtime.lastError; $("ping").disabled = false; render(); });
});
$("ver").textContent = "v" + chrome.runtime.getManifest().version;
chrome.storage.onChanged.addListener(render);
render();

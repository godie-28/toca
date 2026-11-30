// Development driver for tools/web_capture_e2e.py: a real Chrome (headless, own profile folder) with the real
// extension loaded through the DevTools protocol (pipe), real content scripts, service worker and native host.
// chatgpt.com / claude.ai / example.com resolve to the local fixture server. Usage:
//   node web_capture_driver.mjs <chrome> <extension> <profile-dir> <data-dir> <port> <label> <phase>
import { spawn } from "node:child_process";

const [chrome, extension, profile, dataDir, port, label, phase] = process.argv.slice(2);
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const map = ["chatgpt.com", "claude.ai", "example.com"].map((h) => `MAP ${h} 127.0.0.1:${port}`).join(",");
const proc = spawn(chrome, [`--user-data-dir=${profile}`, "--headless=new", "--remote-debugging-pipe",
  "--enable-unsafe-extension-debugging", "--no-first-run", "--no-default-browser-check", "--ignore-certificate-errors",
  `--host-resolver-rules=${map}`, "--disable-features=HttpsUpgrades", "about:blank"],
  { stdio: ["ignore", "ignore", "ignore", "pipe", "pipe"], env: { ...process.env, BARRERAPP_WEB_DATA_DIR: dataDir } });
const out = proc.stdio[3], inp = proc.stdio[4];
inp.setEncoding("utf8");
let buf = "", next = 1;
const pending = new Map();
inp.on("data", (d) => {
  buf += d;
  let i;
  while ((i = buf.indexOf("\0")) >= 0) {
    const msg = JSON.parse(buf.slice(0, i));
    buf = buf.slice(i + 1);
    const p = msg.id && pending.get(msg.id);
    if (p) { pending.delete(msg.id); msg.error ? p.rej(new Error(JSON.stringify(msg.error))) : p.res(msg.result); }
  }
});
const cdp = (method, params = {}, sessionId) => new Promise((res, rej) => {
  const id = next++;
  pending.set(id, { res, rej });
  out.write(JSON.stringify({ id, method, params, ...(sessionId ? { sessionId } : {}) }) + "\0");
});

async function open(url, needSim = true) {
  const { targetId } = await cdp("Target.createTarget", { url });
  const { sessionId } = await cdp("Target.attachToTarget", { targetId, flatten: true });
  const t = { targetId, sessionId };
  await ready(t, needSim);
  return t;
}
async function ev(t, expression) {
  const r = await cdp("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true }, t.sessionId);
  if (r.exceptionDetails) throw new Error(expression + " → " + JSON.stringify(r.exceptionDetails).slice(0, 300));
  return r.result.value;
}
async function ready(t, needSim = true) {
  for (let i = 0; i < 100; i++) {
    try {
      if (await ev(t, needSim ? "document.readyState === 'complete' && typeof sim === 'object'" : "document.readyState === 'complete'")) return;
    } catch (e) { /* navigating */ }
    await sleep(100);
  }
  throw new Error("page not ready");
}
async function nav(t, url) { await cdp("Page.navigate", { url }, t.sessionId); await sleep(300); await ready(t); }
async function reload(t) { await cdp("Page.reload", {}, t.sessionId); await sleep(300); await ready(t); }
const js = (v) => JSON.stringify(v);

const log = [];
const step = (s) => { log.push(s); };

async function main() {
  const { id } = await cdp("Extensions.loadUnpacked", { path: extension });
  step(`extension ${id}`);
  await sleep(800);
  const opt = await open(`chrome-extension://${id}/options.html`, false);
  for (let i = 0; label !== "-"; i++) {                // the extension may still be starting: retry
    try { await ev(opt, `chrome.storage.local.set({label: ${js(label)}}).then(() => true)`); break; }
    catch (e) { if (i > 20) throw e; await sleep(300); }
  }

  if (phase === "chatgpt") {
    const p = await open("https://chatgpt.com/");
    await ev(p, `sim.seed("old-conv-0001", [{role:"user",text:"HISTORIA-ANTIGUA pregunta"},{role:"assistant",text:"HISTORIA-ANTIGUA respuesta"}], "Chat antiguo")`);
    await nav(p, "https://chatgpt.com/c/old-conv-0001"); await sleep(4000); step("opened old conversation");
    await ev(p, `sim.user("CGPT-U1 hola, mi clave es sk-abcdefghijklmnop1234567 y mi correo es yo@ejemplo.com")`); await sleep(400);
    await ev(p, `sim.assistant("CGPT-A1 primera línea de la respuesta\\nsegunda línea", 3000)`); await sleep(4500); step("user + streamed reply");
    await reload(p); await sleep(6000); step("reload");
    await ev(p, "sim.rerender()"); await sleep(3500); step("re-render");
    await ev(p, `sim.seed("conv-b-0002", [{role:"user",text:"HISTORIA-B mensaje viejo"}], "Otro chat")`);
    await ev(p, `sim.go("/c/conv-b-0002")`); await sleep(4000); step("switch conversation (SPA)");
    await ev(p, `sim.user("CGPT-U2 en la conversación B")`); await sleep(300);
    await ev(p, `sim.assistant("CGPT-A2 respuesta en B", 1500)`); await sleep(4000);
    await ev(p, `sim.user("ok")`); await sleep(1200); await ev(p, `sim.assistant("CGPT-A3 vale", 400)`); await sleep(3500);
    await ev(p, `sim.user("ok")`); await sleep(Number(process.env.OK_WAIT || 3000)); step("same text twice");
    await ev(p, `sim.go("/")`); await sleep(2500);
    await ev(p, `sim.user("CGPT-U4 chat nuevo")`); await sleep(300); await ev(p, `sim.assign("new-conv-0004")`);
    await ev(p, `sim.assistant("CGPT-A4 respuesta del chat nuevo", 1500)`); await sleep(4000); step("new chat gets its id");
    await ev(p, `sim.user("CGPT-U5 mira el documento", {attach: "ADJUNTO-SECRETO.pdf"})`); await sleep(3000); step("attachment");
    await ev(p, `sim.go("/c/old-conv-0001")`); await sleep(5000); step("back to known conversation");
    const x = await open("https://example.com/");
    await ev(x, `sim.seed("ex-conv-0001", [{role:"user",text:"EXAMPLE-HISTORIA"}])`);
    await nav(x, "https://example.com/c/ex-conv-0001"); await sleep(2500);
    await ev(x, `sim.user("EXAMPLE-NO-DEBE-CAPTURARSE")`); await ev(x, `sim.assistant("EXAMPLE-RESPUESTA", 500)`); await sleep(4000);
    step("unauthorized domain");
  } else if (phase === "claude") {
    const p = await open("https://claude.ai/new");
    await ev(p, `sim.seed("cl-old-0001", [{role:"user",text:"CL-HISTORIA pregunta"},{role:"assistant",text:"CL-HISTORIA respuesta"}], "Chat viejo Claude")`);
    await nav(p, "https://claude.ai/chat/cl-old-0001"); await sleep(4000); step("opened old conversation");
    await ev(p, `sim.user("CL-U1 hola Claude, token=abc123secreto")`); await sleep(300);
    await ev(p, `sim.assistant("CL-A1 respuesta de Claude\\ncon código:\\n    indentado()", 3000)`); await sleep(4500); step("user + streamed reply");
    await reload(p); await sleep(6000); step("reload");
    await ev(p, "sim.rerender()"); await sleep(3500); step("re-render (hash ids)");
    await ev(p, `sim.user("ok")`); await sleep(1200); await ev(p, `sim.assistant("CL-A2 vale", 400)`); await sleep(3500);
    await ev(p, `sim.user("ok")`); await sleep(3000); await ev(p, "sim.rerender()"); await sleep(3000); step("same text twice + re-render");
    await ev(p, `sim.go("/new")`); await sleep(2000);
    await ev(p, `sim.user("CL-U3 chat nuevo en Claude")`); await sleep(300); await ev(p, `sim.assign("cl-new-0003")`);
    await ev(p, `sim.assistant("CL-A3 respuesta nueva", 1500)`); await sleep(4000); step("new chat gets its id");
  } else if (phase === "thread") {                     // ChatGPT 2026 markup diagnosed on the owner's account
    const p = await open("https://chatgpt.com/");
    await ev(p, `sim.threadLayout(true) && sim.seed("hilo-viejo-0001", [{role:"user",text:"HILO-HISTORIA"},{role:"assistant",text:"HILO-HISTORIA respuesta"}])`);
    await reload(p); await sleep(1500);
    await ev(p, `sim.go("/c/hilo-viejo-0001")`); await sleep(3500);          // opened from the home page (SPA)
    await ev(p, `sim.user("HILO-U1 pregunta en la estructura nueva")`); await sleep(300);
    await ev(p, `sim.assistant("HILO-A1 respuesta larga que se escribe despacio", 4000, 8000)`); await sleep(7000);
    await reload(p); await sleep(5000);
    await ev(p, "sim.threadLayout(false)"); step("2026 thread markup, slow reply, reload");
  } else if (phase === "turns") {                      // newer ChatGPT markup: data-turn containers
    const p = await open("https://chatgpt.com/");
    await ev(p, "sim.turnLayout(true)"); await reload(p); await sleep(1500);
    await ev(p, `sim.user("TURNO-U1 variante data-turn")`); await sleep(300); await ev(p, `sim.assign("turn-conv-0001")`);
    await ev(p, `sim.assistant("TURNO-A1 respuesta variante", 1500)`); await sleep(7500);
    await ev(p, "sim.turnLayout(false)"); step("data-turn markup");
  } else if (phase === "history") {                    // owner's case 2026-10-26: a known conversation reopened, its
    const p = await open("https://chatgpt.com/");      // history drawn 9 s after the navigation, then older turns on scroll
    await ev(p, `sim.threadLayout(true) && sim.seed("hist-0005", [{role:"user",text:"HIST-OLD-U1 viejo"},{role:"assistant",text:"HIST-OLD-A1 viejo"},{role:"user",text:"HIST-OLD-U2 viejo"},{role:"assistant",text:"HIST-OLD-A2 viejo"}], "B-app")`);
    await nav(p, "https://chatgpt.com/c/hist-0005"); await sleep(3500);
    await ev(p, `sim.user("HIST-U1 nuevo")`); await sleep(300); await ev(p, `sim.assistant("HIST-A1 respuesta nueva", 1500)`); await sleep(8000);
    await ev(p, "sim.slow(9000)"); await reload(p); await sleep(14000); step("known conversation reopened, history drawn after 9 s");
    await ev(p, `sim.older([{role:"user",text:"HIST-OLDER-U0 más viejo"},{role:"assistant",text:"HIST-OLDER-A0 más viejo"}])`); await sleep(7000);
    step("older turns loaded at the top");
    await ev(p, "sim.slow(0)");
    await ev(p, `sim.user("HIST-U2 otro nuevo")`); await sleep(300); await ev(p, `sim.assistant("HIST-A2 otra respuesta", 1500)`); await sleep(8000);
    await ev(p, "sim.threadLayout(false)"); step("new exchange afterwards");
  } else if (phase === "degraded") {                   // the site changed its markup: silent, reported as degraded
    const p = await open("https://chatgpt.com/");
    await ev(p, `sim.seed("broken-0001", [{role:"user",text:"ROTO-HISTORIA"}]) && sim.breakLayout(true)`);
    await nav(p, "https://chatgpt.com/c/broken-0001"); await sleep(3000);
    await ev(p, `sim.user("ROTO-NO-DEBE-CAPTURARSE")`); await sleep(13000); step("unrecognised markup");
  } else if (phase === "single") {                     // one exchange (disabled / queue / reconnection checks)
    const [conv, text] = [process.argv[9], process.argv[10]];
    const p = await open("https://claude.ai/new"); await sleep(1500);
    await ev(p, `sim.user(${js(text)})`); await sleep(200); await ev(p, `sim.assign(${js(conv)})`);
    await sleep(3000); step("single message");
  }
  const st = await ev(opt, `chrome.storage.local.get(["status","queue","sent","health","label","diagnostic"]).then(s => ({...s, queue: (s.queue||[]).length, diagnostic: Object.fromEntries(Object.entries(s.diagnostic||{}).map(([k,v]) => [k, Object.keys(v).sort()]))}))`);
  console.log(JSON.stringify({ ok: true, steps: log, ext: st }));
}

main().catch((e) => { console.log(JSON.stringify({ ok: false, error: String(e && e.message || e), steps: log })); })
  .finally(() => { cdp("Browser.close").catch(() => {}); setTimeout(() => { try { proc.kill(); } catch (e) { /* gone */ } process.exit(0); }, 1500); });

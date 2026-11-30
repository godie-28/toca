"""Automated acceptance flow for the desktop widget (archivo/fases-anteriores/07_CLAUDE_TASK_WIDGET_SHELL.md §12) + recovery cases.

Drives the real executable (or the source launcher) against an isolated data folder, through the
shell's local control API (/api/shell/*, 127.0.0.1 only) and Win32 calls on *its own* windows (the
handles come from that API). It never looks at other applications' windows.

    py -3 tools\\widget_acceptance.py [--exe build\\dist\\Toca\\Toca.exe] [--data-dir DIR] [--drag]

--drag performs one real mouse drag on the widget's top strip (moves the mouse pointer for ~1 s; it
only clicks if the point is on the widget). Writes <data-dir>/widget_acceptance.json.
"""
import argparse
import ctypes
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
from ctypes import wintypes
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from pulso import v1  # noqa: E402
user32 = ctypes.WinDLL("user32")
user32.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                ctypes.c_uint]
user32.WindowFromPoint.argtypes = [wintypes.POINT]
user32.WindowFromPoint.restype = wintypes.HWND
user32.GetAncestor.restype = wintypes.HWND


class Flow:
    def __init__(self, cmd, data_dir):
        self.cmd, self.data = cmd, Path(data_dir)
        self.steps, self.proc = [], None

    # --- plumbing --------------------------------------------------------------------------
    def check(self, n, name, ok, detail=None):
        self.steps.append({"step": n, "name": name, "ok": bool(ok), "detail": detail})
        print(f"[{'OK ' if ok else 'FALLA'}] {n:>4} {name}" + (f" — {detail}" if detail is not None else ""), flush=True)
        return ok

    def port(self):
        return json.loads((self.data / "shell.json").read_text(encoding="utf-8"))["port"]

    def api(self, path, body=None, method=None):
        method = method or ("GET" if body is None else "POST")
        req = urllib.request.Request(f"http://127.0.0.1:{self.port()}/api/{path}", method=method,
                                     data=None if method == "GET" else json.dumps(body or {}).encode(),
                                     headers={"X-Pulso": "1", "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=10) as r:
            return json.loads(r.read())

    def launch(self, *extra):
        (self.data / "shell.json").unlink(missing_ok=True)
        t0 = time.time()
        self.proc = subprocess.Popen([*self.cmd, "--data-dir", str(self.data), *extra])
        return self.wait_visible(t0)

    def wait_visible(self, t0, timeout=60):
        while time.time() - t0 < timeout:
            try:
                st = self.api("shell/state")
                if st["visible"] and st["windows"][st["mode"]]["visible"]:
                    return st, round(time.time() - t0, 2)
            except Exception:
                pass
            time.sleep(0.2)
        raise TimeoutError("the widget did not appear")

    def state(self):
        return self.api("shell/state")

    def exit(self):
        pid = self.proc.pid
        try:
            self.api("shutdown", {})
        except ConnectionError:
            pass                                   # the process may close the socket while exiting
        try:
            self.proc.wait(30)
        except subprocess.TimeoutExpired:
            return False, "still running after 30 s"
        time.sleep(1.0)
        left = children_of(pid)
        return not left, f"exit code {self.proc.returncode}; leftover child processes: {left}"


def children_of(pid):
    out = subprocess.run(["powershell", "-NoProfile", "-Command",
                          f"Get-CimInstance Win32_Process -Filter 'ParentProcessId={pid}' | ForEach-Object {{ $_.Name }}"],
                         capture_output=True, text=True).stdout.split()
    return out


def processes_for(data_dir):
    cmd = ("Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like '*" + str(data_dir) +
           "*' -and $_.Name -notlike 'msedgewebview2*' -and $_.Name -notlike 'powershell*' } | "
           "ForEach-Object { \"$($_.ProcessId):$($_.ParentProcessId)\" }")
    rows = [l.split(":") for l in subprocess.run(["powershell", "-NoProfile", "-Command", cmd],
                                                 capture_output=True, text=True).stdout.split()]
    pids = {p for p, _ in rows}
    return [p for p, parent in rows if parent not in pids]   # a venv pythonw redirector + its child = one instance


def pe_subsystem(exe):
    data = Path(exe).read_bytes()[:4096]
    pe = int.from_bytes(data[0x3C:0x40], "little")
    return int.from_bytes(data[pe + 24 + 68: pe + 24 + 70], "little")   # 2 = GUI (no console), 3 = console


def move_window(hwnd, x, y):
    user32.SetWindowPos(hwnd, None, x, y, 0, 0, 0x0001 | 0x0004 | 0x0010)   # NOSIZE | NOZORDER | NOACTIVATE


def on_screen(rect, monitors):
    return any(m["work"][0] <= rect[0] and m["work"][1] <= rect[1] and rect[2] <= m["work"][2] and rect[3] <= m["work"][3]
               for m in monitors)


def real_drag(hwnd, rect, dx, dy):
    """One left-button drag on the widget's grip (top strip). Returns False without clicking if the
    point is not on the widget."""
    x, y = rect[0] + 40, rect[1] + 14
    hit = user32.WindowFromPoint(wintypes.POINT(x, y))
    if not hit or user32.GetAncestor(hit, 2) != hwnd:      # GA_ROOT
        return False
    old = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(old))
    vx, vy, vw, vh = (user32.GetSystemMetrics(i) for i in (76, 77, 78, 79))   # virtual desktop

    def mouse(flags, px, py):
        nx, ny = (px - vx) * 65535 // (vw - 1), (py - vy) * 65535 // (vh - 1)
        user32.mouse_event(flags | 0x8000 | 0x4000, nx, ny, 0, 0)   # ABSOLUTE | VIRTUALDESK

    mouse(0x0001, x, y)                                   # move
    time.sleep(0.15)
    mouse(0x0002, x, y)                                   # left down
    for i in range(1, 21):
        time.sleep(0.03)
        mouse(0x0001, x + dx * i // 20, y + dy * i // 20)
    time.sleep(0.15)
    mouse(0x0004, x + dx, y + dy)                         # left up
    user32.SetCursorPos(old.x, old.y)
    return True


def run(cmd, data_dir, drag=False, exe=None):
    f = Flow(cmd, data_dir)
    st, secs = f.launch()
    f.check(1, "Launch Barrerapp", True, f"{secs} s until the widget is visible")
    mons = st["monitors"]
    kids = children_of(f.proc.pid)
    allowed = ("msedgewebview2.exe",) if exe else ("msedgewebview2.exe", "pythonw.exe")   # source: venv redirector
    no_browser = all(k.lower() in allowed for k in kids)
    gui = pe_subsystem(exe) == 2 if exe else None
    f.check(2, "Widget appears directly, no browser / no terminal", st["mode"] == "compact" and no_browser and gui is not False,
            f"children={sorted(set(kids))}, GUI subsystem={gui}")
    c = st["windows"]["compact"]
    w, h = c["rect"][2] - c["rect"][0], c["rect"][3] - c["rect"][1]
    f.check(3, "Widget is compact", w <= 380 and h <= 760 and c["tool_window"] and not st["windows"]["expanded"]["visible"],
            f"{w}x{h} px, no taskbar button={c['tool_window']}")
    f.api("tasks", {"title": "Prueba de persistencia del widget"})

    # 4. move (to the second monitor when there is one)
    target = mons[1] if len(mons) > 1 else mons[0]
    tx, ty = target["work"][0] + 120, target["work"][1] + 140
    moved_by = "SetWindowPos"
    time.sleep(1.5)                                       # let the widget fit its height to the content
    c = f.state()["windows"]["compact"]
    if drag and real_drag(c["hwnd"], c["rect"], -150, -120):
        moved_by = "mouse drag on the grip"
        time.sleep(1.0)
        r = f.state()["windows"]["compact"]["rect"]
        saved = f.state()["compact"]
        f.check("4a", "Real mouse drag moves the widget and the place is saved",
                abs(r[0] - (c["rect"][0] - 150)) <= 3 and abs(r[1] - (c["rect"][1] - 120)) <= 3
                and (saved["x"], saved["y"]) == (r[0], r[1]), f"{c['rect'][:2]} → {r[:2]}")
    move_window(c["hwnd"], tx, ty)
    time.sleep(1.2)
    st = f.state()
    f.check(4, "Move it to another position", st["compact"] and (st["compact"]["x"], st["compact"]["y"]) == (tx, ty),
            f"saved {st['compact']} via {moved_by} + SetWindowPos to {target['device']}")
    f.api("shell/on_top", {"value": True})
    st = f.state()
    f.check(5, "Toggle always-on-top", st["on_top"] and st["windows"]["compact"]["topmost"] and st["windows"]["expanded"]["topmost"])
    f.api("shell/expanded", {})
    time.sleep(0.8)
    st = f.state()
    e = st["windows"]["expanded"]
    f.check(6, "Expand it", st["mode"] == "expanded" and e["visible"] and not st["windows"]["compact"]["visible"]
            and on_screen(e["rect"], mons), f"expanded {e['rect']}")
    f.api("shell/compact", {})
    time.sleep(0.8)
    st = f.state()
    r = st["windows"]["compact"]["rect"]
    f.check(7, "Return to compact mode", st["mode"] == "compact" and st["windows"]["compact"]["visible"]
            and not st["windows"]["expanded"]["visible"] and (r[0], r[1]) == (tx, ty), f"compact back at {r[:2]}")
    f.api("shell/hide", {})
    time.sleep(0.5)
    st = f.state()
    f.check(8, "Hide it to tray", not st["visible"] and not any(x["visible"] for x in st["windows"].values()),
            "backend still answering")
    f.api("shell/show", {})
    time.sleep(0.8)
    st = f.state()
    r = st["windows"]["compact"]
    f.check(9, "Restore it", r["visible"] and (r["rect"][0], r["rect"][1]) == (tx, ty) and r["topmost"],
            f"at {r['rect'][:2]}, still on top={r['topmost']}")
    ok, detail = f.exit()
    f.check(10, "Exit completely (backend + collector + shell)", ok, detail)

    st, secs = f.launch()
    f.check(11, "Launch again", True, f"{secs} s")
    r = st["windows"]["compact"]
    f.check(12, "Position / mode / on-top persisted", st["mode"] == "compact" and (r["rect"][0], r["rect"][1]) == (tx, ty)
            and r["topmost"], f"compact at {r['rect'][:2]} on top={r['topmost']}")
    day, tasks = f.api("day"), f.api("tasks")
    names = [p["name"] for p in day["pulse"]]
    f.check(13, "Projects / tasks persisted", "Prueba de persistencia del widget" in [t["title"] for t in tasks["pending"]]
            and sorted(names) == sorted(s["name"] for s in v1.SIX), f"projects={names}")   # exactly the six of V1
    f.api("shell/hide", {})
    t0 = time.time()
    second = subprocess.run([*cmd, "--data-dir", str(data_dir)], timeout=60)
    took = round(time.time() - t0, 2)
    time.sleep(0.8)
    pids = processes_for(data_dir)
    st = f.state()
    f.check(14, "Only one instance runs", len(pids) == 1 and st["visible"],
            f"second launch exited in {took} s (code {second.returncode}); instances={pids}; it showed the running widget")

    # extra: expanded mode is remembered across restarts
    f.api("shell/expanded", {})
    ok, _ = f.exit()
    st, _ = f.launch()
    f.check("x1", "Expanded mode is remembered", st["mode"] == "expanded" and st["windows"]["expanded"]["visible"])
    f.api("shell/compact", {})
    f.exit()

    # extra: off-screen / missing monitor recovery
    wpath = data_dir / "widget.json"
    for label, place in (("far off-screen", {"x": -30000, "y": -30000, "monitor": None}),
                         ("monitor no longer connected", {"x": 99000, "y": 400, "monitor": r"\\.\DISPLAY9"})):
        s = json.loads(wpath.read_text(encoding="utf-8"))
        s["compact"] = place
        wpath.write_text(json.dumps(s), encoding="utf-8")
        st, _ = f.launch()
        r = st["windows"]["compact"]["rect"]
        f.check("x2", f"Recovers on-screen: {label}", on_screen(r, mons), f"restored at {r}")
        f.exit()

    st, _ = f.launch("--autostart")
    f.check("x3", "Autostart flag opens the compact widget", st["mode"] == "compact" and st["windows"]["compact"]["visible"])
    f.exit()

    env = dict(os.environ, PULSO_DATA_DIR=str(data_dir))
    rep = subprocess.run([sys.executable, "-m", "pulso", "privacy-report"], cwd=ROOT, env=env,
                         capture_output=True, text=True, encoding="utf-8").stdout
    clean = "(debe ser 0): 0" in rep and "permitidos: app, kind" in rep
    keys_line = next((l for l in rep.splitlines() if l.startswith("Campos de metadata")), "")
    f.check(15, "Privacy report remains clean", clean and all(k in ("'app'", "'kind'", "[]", "")
            for k in keys_line.split(":")[1].split("(")[0].strip(" []").split(", ")), keys_line)
    out = {"command": cmd, "data_dir": str(data_dir), "monitors": mons, "steps": f.steps,
           "passed": all(s["ok"] for s in f.steps)}
    (data_dir / "widget_acceptance.json").write_text(json.dumps(out, indent=2), encoding="utf-8")
    print("TODO OK" if out["passed"] else "HAY FALLOS")
    return out["passed"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--exe", default=str(ROOT / "build" / "dist" / "Toca" / "Toca.exe"))
    ap.add_argument("--source", action="store_true", help="run Barrerapp.pyw with .venv-desktop instead of the exe")
    ap.add_argument("--data-dir")
    ap.add_argument("--drag", action="store_true")
    a = ap.parse_args()
    data = Path(a.data_dir) if a.data_dir else Path(tempfile.mkdtemp(prefix="barrerapp-accept-"))
    data.mkdir(parents=True, exist_ok=True)
    if a.source:
        cmd, exe = [str(ROOT / ".venv-desktop" / "Scripts" / "pythonw.exe"), str(ROOT / "Barrerapp.pyw")], None
    else:
        cmd, exe = [a.exe], a.exe
    sys.exit(0 if run(cmd, data, drag=a.drag, exe=exe) else 1)


if __name__ == "__main__":
    main()

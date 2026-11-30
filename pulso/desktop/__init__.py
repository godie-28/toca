"""Windows desktop shell (Stage 1 spike). See archivo/fases-anteriores/DESKTOP_SHELL_REPORT.md.

backend.py   in-process local backend lifecycle + single instance (stdlib only, testable)
autostart.py per-user auto-start via HKCU\\...\\Run (stdlib only)
shell.py     pywebview (WebView2) window + pystray tray icon (optional desktop dependencies)
"""

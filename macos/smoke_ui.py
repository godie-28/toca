"""Prueba la ventana WebKit del paquete compilado con un usuario temporal."""
import time


def exercise(window, widget, creating):
    def wait_visible(active, hidden):
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            if active.native.isVisible() and not hidden.native.isVisible():
                return
            time.sleep(0.2)
        raise AssertionError("La ventana visible no cambió")

    def wait_for(expression, page=window):
        deadline = time.monotonic() + 25
        while time.monotonic() < deadline:
            if page.evaluate_js(expression):
                return
            time.sleep(0.2)
        raise AssertionError(expression)

    if not window.events.loaded.wait(30):
        raise RuntimeError("WebKit no terminó de cargar")
    wait_for("document.documentElement.dataset.familia === '1' && !!document.querySelector('#focus').innerText")
    wait_for("(() => { const b = document.querySelector('#upd-btn'); return !!b?.dataset.updateState "
             "&& (b.offsetWidth > 0) === (b.dataset.updateState === 'available'); })()")
    if creating:
        window.evaluate_js("""document.querySelector('#add-title').value = 'Prueba macOS';
                              document.querySelector('#add').requestSubmit(); true""")
    wait_for("document.querySelector('#focus').innerText.includes('Prueba macOS')")
    window.evaluate_js("if (document.querySelector('#plan-review').open) document.querySelector('#review-later').click(); true")
    wait_for("document.querySelector('[data-win=compact]').getBoundingClientRect().width > 0")
    window.evaluate_js("document.querySelector('[data-win=compact]').click(); true")
    wait_for("window.innerWidth <= 440 && !!document.querySelector('#taskList button[data-task-id]')", widget)
    wait_visible(widget, window)
    if not widget.evaluate_js("document.querySelector('#widget').classList.contains('view-tasks')"):
        widget.evaluate_js("document.querySelector('#viewBtn').click(); true")
    wait_for("document.querySelector('#taskList').innerText.includes('Prueba macOS')", widget)
    wait_for("document.querySelector('#taskList').scrollHeight === document.querySelector('#taskList').clientHeight", widget)
    widget.evaluate_js("document.querySelector('[data-v=projects]').click(); true")
    wait_for("document.querySelector('[data-v=projects]').classList.contains('on') && !!document.querySelector('#taskList button')", widget)
    widget.evaluate_js("document.querySelector('[data-v=tasks]').click(); true")
    wait_for("!!document.querySelector('#taskList button')", widget)
    if not creating:
        widget.evaluate_js("document.querySelector('#taskList button[data-task-id]').click(); true")
        wait_for("!document.querySelector('#taskList button[data-task-id]')", widget)
        wait_visible(widget, window)
    widget.evaluate_js("document.querySelector('#expandBtn').click(); true")
    wait_visible(window, widget)
    if not creating:
        wait_for("!document.querySelector('#focus').innerText.includes('Prueba macOS') && S.st.done.some(t => t.title === 'Prueba macOS')")
    window.evaluate_js("""document.querySelector('button[data-mode="mis"]').click(); true""")
    wait_for("!document.querySelector('#view-mis').hidden && !!document.querySelector('#view-mis').innerText")

def verify_login_item():
    """Registro real en el Mac de CI, con una instalación nueva en ~/Applications."""
    import os
    import sys
    from pathlib import Path
    from ServiceManagement import (SMAppService, SMAppServiceStatusEnabled, SMAppServiceStatusNotFound, SMAppServiceStatusNotRegistered,
                                   SMAppServiceStatusRequiresApproval)
    bundle = Path(sys.executable).resolve().parents[2]
    if os.environ.get("GITHUB_ACTIONS") != "true" or bundle != Path.home() / "Applications" / "Toca.app":
        raise RuntimeError("La prueba de registro requiere el paquete de la máquina de CI.")
    service = SMAppService.mainAppService()
    initial = service.status()
    if initial not in (SMAppServiceStatusNotRegistered, SMAppServiceStatusNotFound):
        raise RuntimeError(f"Existe un ítem de Toca previo en la cuenta de pruebas (estado {initial}).")
    ok, error = service.registerAndReturnError_(None)
    if not ok:
        raise RuntimeError(f"Registro de inicio de sesión desde el estado {initial}: {error}")
    try:
        status = service.status()
        if status not in (SMAppServiceStatusEnabled, SMAppServiceStatusRequiresApproval):
            raise RuntimeError(f"Estado inesperado del registro de Toca: {status}")
        import logging
        logging.warning("Registro de Toca en macOS: %s → %s", initial, status)
    finally:
        removed, error = service.unregisterAndReturnError_(None)
        if not removed:
            raise RuntimeError(f"No se pudo retirar el ítem de prueba: {error}")

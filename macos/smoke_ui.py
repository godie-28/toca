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
    if creating:
        window.evaluate_js("""document.querySelector('#add-title').value = 'Prueba macOS';
                              document.querySelector('#add').requestSubmit(); true""")
    wait_for("document.querySelector('#focus').innerText.includes('Prueba macOS')")
    wait_for("document.querySelector('[data-win=compact]').getBoundingClientRect().width > 0")
    window.evaluate_js("document.querySelector('[data-win=compact]').click(); true")
    wait_for("window.innerWidth <= 440 && document.querySelector('#tasksLine').textContent.includes('1')", widget)
    wait_visible(widget, window)
    if not widget.evaluate_js("document.querySelector('#widget').classList.contains('view-tasks')"):
        widget.evaluate_js("document.querySelector('#viewBtn').click(); true")
    wait_for("document.querySelector('#taskList').innerText.includes('Prueba macOS')", widget)
    widget.evaluate_js("document.querySelector('#expandBtn').click(); true")
    wait_visible(window, widget)
    window.evaluate_js("""document.querySelector('button[data-mode="mis"]').click(); true""")
    wait_for("!document.querySelector('#view-mis').hidden && !!document.querySelector('#view-mis').innerText")

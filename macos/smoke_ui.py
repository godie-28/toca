"""Prueba la ventana WebKit del paquete compilado con un usuario temporal."""
import time


def exercise(window, creating):
    def wait_for(expression):
        deadline = time.monotonic() + 25
        while time.monotonic() < deadline:
            if window.evaluate_js(expression):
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
    window.evaluate_js("""document.querySelector('button[data-mode="mis"]').click(); true""")
    wait_for("!document.querySelector('#view-mis').hidden && !!document.querySelector('#view-mis').innerText")

"""Lo que comparten las pruebas que usan la app."""

import time


def pulsar_buscar(app):
    """Pulsa «Buscar ofertas» y espera a que acabe la búsqueda, que va en otro hilo."""
    app.button(key="buscar").click().run()
    return esperar(app)


def esperar(app):
    limite = time.monotonic() + 20
    while app.button(key="buscar").label == "Buscando…":
        assert time.monotonic() < limite, "la búsqueda no termina"
        time.sleep(0.05)
        app.run()
    assert not app.exception
    return app

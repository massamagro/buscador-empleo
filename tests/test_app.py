"""Prueba de la app de extremo a extremo con la fuente de demostración."""

import json
import shutil
import sqlite3
import threading
from pathlib import Path

from ayudas import esperar, pulsar_buscar
from streamlit.testing.v1 import AppTest

from empleo import db
from empleo.modelo import Oferta

RAIZ = Path(__file__).resolve().parent.parent
VACIO = "No hay ofertas aquí"

CONFIG = """
perfiles:
  - nombre: Prueba
    palabras_clave: [marketing]
    excluir: [becario]
fuentes:
  google_empleos: {activa: false}
  demo: {activa: true, fichero: datos/demo_ofertas.json}
datos: datos
"""


def preparar(tmp_path, monkeypatch):
    (tmp_path / "datos").mkdir()
    shutil.copy(RAIZ / "datos" / "demo_ofertas.json", tmp_path / "datos")
    (tmp_path / "config.yaml").write_text(CONFIG, encoding="utf-8")
    monkeypatch.setenv("EMPLEO_CONFIG", str(tmp_path / "config.yaml"))


def pieza(app, nombre):
    """Datos que recibe un componente propio (la lista o las pestañas)."""
    return next(json.loads(c.proto.json) for c in app.get("bidi_component")
                if c.proto.component_name.endswith(nombre))


def filas(app):
    return pieza(app, "lista")["filas"] if app.subheader[-1].value != VACIO else []


def titulos(app):
    return [f["titulo"] for f in filas(app)]


def total(app, grupo):
    return next(g["total"] for g in pieza(app, "estados")["grupos"] if g["id"] == grupo)


def cambiar_grupo(app, grupo):
    app.session_state["grupo"] = grupo
    return app.run()


def test_buscar_dos_veces_no_duplica(tmp_path, monkeypatch):
    preparar(tmp_path, monkeypatch)
    app = AppTest.from_file(str(RAIZ / "app.py"), default_timeout=30).run()
    assert not app.exception
    assert "Aún no hay ofertas" in app.subheader[0].value

    pulsar_buscar(app)
    assert len(filas(app)) == 2  # 3 ofertas de demo, 1 excluida por "becario"
    assert [f["marca"] for f in filas(app)] == ["Nueva", "Nueva"]
    assert enlaces(app)[0][1].startswith("https://")

    pulsar_buscar(app)
    assert [f["marca"] for f in filas(app)] == ["", ""]
    assert app.checkbox[0].label == "Solo nuevas (0)"


def test_las_caducadas_se_ocultan_y_se_pueden_mostrar(tmp_path, monkeypatch):
    preparar(tmp_path, monkeypatch)
    app = AppTest.from_file(str(RAIZ / "app.py"), default_timeout=30).run()
    pulsar_buscar(app)
    with sqlite3.connect(tmp_path / "datos" / "empleo.db") as conn:
        conn.execute("UPDATE ofertas SET caducada = 't' WHERE id = 1")

    app.run()
    assert len(filas(app)) == 1
    assert app.checkbox[0].label == "Solo nuevas (1)"
    app.checkbox[1].check().run()
    assert sorted(f["marca"] for f in filas(app)) == ["Nueva", "Oculta"]


def abrir_con_ofertas(tmp_path, monkeypatch, *ofertas):
    """Arranca la app con estas ofertas guardadas. La lista muestra primero la última."""
    preparar(tmp_path, monkeypatch)
    conn = db.conectar(tmp_path / "datos" / "empleo.db")
    for i, datos in enumerate(ofertas, 1):
        base = {"fuente": "demo", "id_externo": str(i), "url": f"https://www.portal{i}.es/{i}",
                "titulo": f"Puesto {i}"}
        db.guardar_oferta(conn, Oferta(**(base | datos)), 1, "p", "2026-01-01T10:00:00")
    conn.commit()
    conn.close()
    app = AppTest.from_file(str(RAIZ / "app.py"), default_timeout=30).run()
    assert not app.exception
    return app


def elegir(app, id_oferta):
    app.session_state["oferta_id"] = id_oferta
    return app.run()


def enlaces(app):
    return [(b.proto.label, b.proto.url) for b in app.get("link_button")]


def test_panel_muestra_la_oferta_y_todos_sus_enlaces(tmp_path, monkeypatch):
    descripcion = "# Sueldo: $30k o $40k\n* Teletrabajo"
    app = abrir_con_ofertas(tmp_path, monkeypatch, {}, {
        "descripcion": descripcion, "empresa": "ACME",
        "enlaces_alternativos": ["https://b.es/2", "https://c.es/2", "https://b.es/2"]})
    assert app.subheader[0].value == "Puesto 2"
    assert [t.value for t in app.text] == ["ACME", descripcion]  # texto tal cual, sin formato
    assert enlaces(app) == [("Aplicar en portal2.es", "https://www.portal2.es/2"),
                            ("b.es", "https://b.es/2"),
                            ("c.es", "https://c.es/2")]


def test_anterior_y_siguiente_se_paran_en_los_extremos(tmp_path, monkeypatch):
    app = elegir(abrir_con_ofertas(tmp_path, monkeypatch, {}, {}, {}), 3)
    assert app.button(key="anterior").disabled
    vistos = [app.subheader[0].value]
    while not app.button(key="siguiente").disabled:
        app.button(key="siguiente").click().run()
        vistos.append(app.subheader[0].value)
    assert vistos == ["Puesto 3", "Puesto 2", "Puesto 1"]
    app.button(key="anterior").click().run()
    assert app.subheader[0].value == "Puesto 2"


def test_filtrar_conserva_la_oferta_o_abre_la_primera(tmp_path, monkeypatch):
    app = elegir(abrir_con_ofertas(tmp_path, monkeypatch, {}, {}, {}), 1)
    app.text_input[0].set_value("puesto 1").run()  # cambia de fila, pero es la misma oferta
    assert app.subheader[0].value == "Puesto 1"
    app.text_input[0].set_value("puesto 2").run()
    assert app.subheader[0].value == "Puesto 2"
    app.text_input[0].set_value("nada").run()
    assert not app.exception and app.subheader[0].value == VACIO
    next(b for b in app.button if b.label == "Quitar filtros").click().run()
    assert len(filas(app)) == 3


def test_panel_sin_descripcion_ni_enlaces_seguros(tmp_path, monkeypatch):
    app = elegir(abrir_con_ofertas(tmp_path, monkeypatch, {
        "titulo": "*Growth* [x](y)", "url": "javascript:alert(1)",
        "enlaces_alternativos": ["https://[mal", "ftp://a.es/1"]}), 1)
    assert not app.exception
    assert app.subheader[0].value == r"\*Growth\* \[x\]\(y\)"
    assert enlaces(app) == []
    assert "no trae descripción" in app.text[-1].value


def test_descartar_pasa_a_la_siguiente_y_se_puede_deshacer(tmp_path, monkeypatch):
    app = elegir(abrir_con_ofertas(tmp_path, monkeypatch, {}, {}, {}), 3)
    app.button(key="marcar-Descartada").click().run()
    assert app.subheader[0].value == "Puesto 2"
    assert titulos(app) == ["Puesto 2", "Puesto 1"]
    assert total(app, "Pendientes") == 2

    cambiar_grupo(app, "Descartada")
    assert app.subheader[0].value == "Puesto 3"
    app.button(key="marcar-Sin revisar").click().run()
    assert filas(app) == [] and not app.exception
    cambiar_grupo(app, "Pendientes")
    assert len(filas(app)) == 3


def test_marcar_la_ultima_oferta_de_la_lista(tmp_path, monkeypatch):
    app = elegir(abrir_con_ofertas(tmp_path, monkeypatch, {}, {}), 1)
    app.button(key="marcar-Interesa").click().run()
    assert app.subheader[0].value == "Puesto 1"  # sigue pendiente y no hay más detrás
    assert app.button(key="marcar-Interesa").disabled
    app.button(key="marcar-Descartada").click().run()
    assert app.subheader[0].value == "Puesto 2"  # la de antes: detrás no queda ninguna
    app.button(key="marcar-Descartada").click().run()
    assert not app.exception and app.subheader[0].value == VACIO


def test_las_notas_se_guardan_solas(tmp_path, monkeypatch):
    app = elegir(abrir_con_ofertas(tmp_path, monkeypatch, {}, {}), 2)
    # Escribir y pulsar «Siguiente» sin salir antes del cuadro no pierde la nota.
    app.text_area[0].set_value("Llamar el lunes")
    app.button(key="siguiente").click().run()
    assert app.text_area[0].value == ""
    app.button(key="anterior").click().run()
    assert app.text_area[0].value == "Llamar el lunes"

    nueva = elegir(AppTest.from_file(str(RAIZ / "app.py"), default_timeout=30).run(), 2)
    assert nueva.text_area[0].value == "Llamar el lunes"


def test_una_aplicada_sigue_visible_aunque_caduque(tmp_path, monkeypatch):
    app = elegir(abrir_con_ofertas(tmp_path, monkeypatch, {}, {}), 2)
    app.button(key="marcar-Aplicada").click().run()
    with sqlite3.connect(tmp_path / "datos" / "empleo.db") as conn:
        conn.execute("UPDATE ofertas SET caducada = 't'")
    cambiar_grupo(app, "Aplicada")
    assert titulos(app) == ["Puesto 2"]


def test_las_repetidas_salen_una_vez_y_comparten_estado_y_notas(tmp_path, monkeypatch):
    misma = {"titulo": "Growth", "empresa": "ACME"}
    app = elegir(abrir_con_ofertas(tmp_path, monkeypatch, misma, {}, misma), 1)
    assert sorted(titulos(app)) == ["Growth", "Puesto 2"]
    assert any("guardadas: 3" in c.value for c in app.caption)  # no se ha borrado ninguna
    assert len(enlaces(app)) == 2

    app.text_area[0].set_value("Llamar").run()
    app.button(key="marcar-Descartada").click().run()
    assert titulos(app) == ["Puesto 2"]
    with sqlite3.connect(tmp_path / "datos" / "empleo.db") as conn:
        assert conn.execute("SELECT id, estado, notas FROM ofertas ORDER BY id").fetchall() == [
            (1, "Descartada", "Llamar"), (2, "Sin revisar", ""), (3, "Descartada", "Llamar")]


def estados_guardados(tmp_path):
    with sqlite3.connect(tmp_path / "datos" / "empleo.db") as conn:
        return conn.execute("SELECT id, estado, fecha_estado FROM ofertas ORDER BY id").fetchall()


def test_deshacer_devuelve_a_cada_repetida_su_estado_y_su_fecha(tmp_path, monkeypatch):
    misma = {"titulo": "Growth", "empresa": "ACME"}
    app = abrir_con_ofertas(tmp_path, monkeypatch, misma, {}, misma)
    with sqlite3.connect(tmp_path / "datos" / "empleo.db") as conn:
        conn.execute("UPDATE ofertas SET estado = 'Interesa', fecha_estado = "
                     "'2026-01-02T10:00:00' WHERE id = 3")
    antes = estados_guardados(tmp_path)
    elegir(app, 1)
    app.button(key="marcar-Descartada").click().run()
    assert app.subheader[0].value == "Puesto 2"
    assert {e for i, e, _ in estados_guardados(tmp_path) if i != 2} == {"Descartada"}

    app.button(key="deshacer-estado").click().run()
    assert estados_guardados(tmp_path) == antes
    assert app.subheader[0].value == "Growth"
    assert "deshacer" not in app.session_state


def test_el_aviso_de_deshacer_se_quita_al_pasar_a_otra(tmp_path, monkeypatch):
    app = abrir_con_ofertas(tmp_path, monkeypatch, {}, {}, {})
    app.button(key="marcar-Descartada").click().run()
    assert "deshacer" in app.session_state
    app.button(key="siguiente").click().run()
    assert "deshacer" not in app.session_state


def test_al_abrir_el_enlace_pregunta_y_no_cambia_el_estado(tmp_path, monkeypatch):
    app = abrir_con_ofertas(tmp_path, monkeypatch, {}, {})
    claves = [b.key for b in app.button]
    assert "si-aplicada" not in claves
    app.session_state["abierta_id"] = 2  # lo que hace el botón «Aplicar en…»
    app.run()
    assert estados_guardados(tmp_path)[1][1] == "Sin revisar"
    app.button(key="si-aplicada").click().run()
    assert estados_guardados(tmp_path)[1][1] == "Aplicada"
    assert app.subheader[0].value == "Puesto 1"


def test_al_abrir_se_ve_la_primera_oferta(tmp_path, monkeypatch):
    app = abrir_con_ofertas(tmp_path, monkeypatch, {}, {})
    assert app.subheader[0].value == "Puesto 2"
    assert pieza(app, "lista")["elegida"] == 2


def buscar_con(monkeypatch, funcion):
    monkeypatch.setattr("empleo.fuentes.demo.Demo.buscar", funcion)


def test_se_puede_seguir_usando_la_app_mientras_busca(tmp_path, monkeypatch):
    app = abrir_con_ofertas(tmp_path, monkeypatch, {}, {})
    seguir = threading.Event()

    def lenta(self, perfil):
        assert seguir.wait(20)
        return [Oferta(fuente="demo", id_externo="z", url="https://z.es/1", titulo="Tardía")]

    buscar_con(monkeypatch, lenta)
    app.button(key="buscar").click().run()
    assert app.button(key="buscar").disabled
    app.button(key="marcar-Descartada").click().run()
    app.button(key="deshacer-estado").click().run()
    app.button(key="siguiente").click().run()
    assert app.subheader[0].value == "Puesto 1" and "Tardía" not in titulos(app)

    seguir.set()
    esperar(app)
    assert titulos(app)[0] == "Tardía"
    assert app.subheader[0].value == "Puesto 1"  # no te cambia la oferta que estás leyendo
    assert "1 oferta nueva" in app.toast[0].value
    assert not app.button(key="buscar").disabled


def test_los_errores_de_la_busqueda_se_ven_y_se_pueden_cerrar(tmp_path, monkeypatch):
    app = abrir_con_ofertas(tmp_path, monkeypatch, {})

    def rota(self, perfil):
        raise RuntimeError("sin conexión")

    buscar_con(monkeypatch, rota)
    pulsar_buscar(app)
    assert "sin conexión" in app.warning[0].value
    next(b for b in app.button if (b.key or "").startswith("cerrar-error")).click().run()
    assert not app.warning


def test_si_la_busqueda_se_interrumpe_se_avisa_y_se_puede_repetir(tmp_path, monkeypatch):
    app = abrir_con_ofertas(tmp_path, monkeypatch, {})

    def fallar(conn):
        raise sqlite3.OperationalError("disco lleno")

    with monkeypatch.context() as m:
        m.setattr("empleo.segundo_plano.marcar_caducadas", fallar)
        pulsar_buscar(app)
    assert "disco lleno" in app.warning[0].value and not app.toast
    pulsar_buscar(app)
    assert not app.warning


def test_primer_uso_sin_resultados_lo_explica(tmp_path, monkeypatch):
    preparar(tmp_path, monkeypatch)
    app = AppTest.from_file(str(RAIZ / "app.py"), default_timeout=30).run()
    buscar_con(monkeypatch, lambda self, perfil: [])
    pulsar_buscar(app)
    assert "no encontró ninguna oferta" in app.text[0].value

"""Prueba de la app de extremo a extremo con la fuente de demostración."""

import shutil
import sqlite3
from pathlib import Path

from streamlit.testing.v1 import AppTest

from empleo import db
from empleo.modelo import Oferta

RAIZ = Path(__file__).resolve().parent.parent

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


def test_buscar_dos_veces_no_duplica(tmp_path, monkeypatch):
    preparar(tmp_path, monkeypatch)
    app = AppTest.from_file(str(RAIZ / "app.py"), default_timeout=30).run()
    assert not app.exception
    assert "Aún no hay ofertas" in app.info[0].value

    app.sidebar.button[0].click().run()
    tabla = app.dataframe[0].value
    assert len(tabla) == 2  # 3 ofertas de demo, 1 excluida por "becario"
    assert tabla["nueva"].all()
    assert tabla["url"].str.startswith("https://").all()

    app.sidebar.button[0].click().run()
    tabla = app.dataframe[0].value
    assert len(tabla) == 2
    assert not tabla["nueva"].any()
    assert app.metric[0].value == "0"


def test_las_caducadas_se_ocultan_y_se_pueden_mostrar(tmp_path, monkeypatch):
    preparar(tmp_path, monkeypatch)
    app = AppTest.from_file(str(RAIZ / "app.py"), default_timeout=30).run()
    app.sidebar.button[0].click().run()
    with sqlite3.connect(tmp_path / "datos" / "empleo.db") as conn:
        conn.execute("UPDATE ofertas SET caducada = 't' WHERE id = 1")

    app.run()
    assert len(app.dataframe[0].value) == 1
    assert app.metric[0].value == "1"
    app.checkbox[1].check().run()
    assert len(app.dataframe[0].value) == 2


def abrir_con_ofertas(tmp_path, monkeypatch, *ofertas):
    """Arranca la app con estas ofertas guardadas. La tabla muestra primero la última."""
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
    assert not app.subheader  # sin elegir ninguna, no hay panel
    elegir(app, 2)
    assert app.subheader[0].value == "Puesto 2"
    assert [t.value for t in app.text] == ["ACME", descripcion]  # texto tal cual, sin formato
    assert enlaces(app) == [("Abrir en portal2.es", "https://www.portal2.es/2"),
                            ("Abrir en b.es", "https://b.es/2"),
                            ("Abrir en c.es", "https://c.es/2")]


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


def test_filtrar_conserva_la_oferta_o_cierra_el_panel(tmp_path, monkeypatch):
    app = elegir(abrir_con_ofertas(tmp_path, monkeypatch, {}, {}, {}), 1)
    app.text_input[0].set_value("puesto 1").run()  # cambia de fila, pero es la misma oferta
    assert app.subheader[0].value == "Puesto 1"
    app.text_input[0].set_value("puesto 2").run()
    assert not app.subheader
    app.text_input[0].set_value("nada").run()
    assert not app.exception and not app.subheader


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
    assert list(app.dataframe[0].value["titulo"]) == ["Puesto 2", "Puesto 1"]
    assert app.metric[1].value == "2"

    app.selectbox[0].set_value("Descartada").run()
    elegir(app, 3)
    app.button(key="marcar-Sin revisar").click().run()
    assert app.dataframe[0].value.empty and not app.exception
    app.selectbox[0].set_value("Pendientes").run()
    assert len(app.dataframe[0].value) == 3


def test_marcar_la_ultima_oferta_de_la_lista(tmp_path, monkeypatch):
    app = elegir(abrir_con_ofertas(tmp_path, monkeypatch, {}, {}), 1)
    app.button(key="marcar-Interesa").click().run()
    assert app.subheader[0].value == "Puesto 1"  # sigue pendiente y no hay más detrás
    assert app.button(key="marcar-Interesa").disabled
    app.button(key="marcar-Descartada").click().run()
    assert not app.exception and not app.subheader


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
    app.selectbox[0].set_value("Aplicada").run()
    assert list(app.dataframe[0].value["titulo"]) == ["Puesto 2"]


def test_las_repetidas_salen_una_vez_y_comparten_estado_y_notas(tmp_path, monkeypatch):
    misma = {"titulo": "Growth", "empresa": "ACME"}
    app = elegir(abrir_con_ofertas(tmp_path, monkeypatch, misma, {}, misma), 1)
    assert sorted(app.dataframe[0].value["titulo"]) == ["Growth", "Puesto 2"]
    assert app.metric[2].value == "3"  # guardadas: no se ha borrado ninguna
    assert len(enlaces(app)) == 2

    app.text_area[0].set_value("Llamar").run()
    app.button(key="marcar-Descartada").click().run()
    assert list(app.dataframe[0].value["titulo"]) == ["Puesto 2"]
    with sqlite3.connect(tmp_path / "datos" / "empleo.db") as conn:
        assert conn.execute("SELECT id, estado, notas FROM ofertas ORDER BY id").fetchall() == [
            (1, "Descartada", "Llamar"), (2, "Sin revisar", ""), (3, "Descartada", "Llamar")]

"""Prueba de la app de extremo a extremo con la fuente de demostración."""

import shutil
import sqlite3
from pathlib import Path

from streamlit.testing.v1 import AppTest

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

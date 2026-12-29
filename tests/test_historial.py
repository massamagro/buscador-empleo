"""Copia del historial en GitHub, con un GitHub simulado que valida el sha como el real."""

import base64
import hashlib
from types import SimpleNamespace

import pytest
from ayudas import pulsar_buscar
from streamlit.testing.v1 import AppTest
from test_app import RAIZ, preparar

from empleo import db, historial

CLAVES = {"DATOS_REPO": "yo/datos", "DATOS_TOKEN": "t"}


class GitHubFalso:
    def __init__(self, contenido: bytes):
        self.contenido = contenido
        self.caido = False

    def request(self, metodo, url, json=None, **_):
        if self.caido:
            return SimpleNamespace(ok=False, status_code=401)
        if metodo == "PUT":
            cabecera = b"blob %d\0" % len(self.contenido)
            if json["sha"] != hashlib.sha1(cabecera + self.contenido).hexdigest():
                return SimpleNamespace(ok=False, status_code=409)
            self.contenido = base64.b64decode(json["content"])
        return SimpleNamespace(ok=True, status_code=200, content=self.contenido)


@pytest.fixture
def github(tmp_path, monkeypatch):
    db.conectar(tmp_path / "inicial.db").close()
    falso = GitHubFalso((tmp_path / "inicial.db").read_bytes())
    monkeypatch.setattr(historial.requests, "request", falso.request)
    return falso


def test_el_historial_sobrevive_a_un_reinicio(tmp_path, github):
    ruta = tmp_path / "a" / "empleo.db"
    historial.descargar(ruta, CLAVES)
    conn = db.conectar(ruta)
    for _ in range(2):  # la segunda subida usa la versión que dejó la primera
        db.iniciar_ejecucion(conn, "2026-01-01", ["p"])
        historial.subir(conn, ruta, CLAVES)

    otra = tmp_path / "b" / "empleo.db"
    historial.descargar(otra, CLAVES)
    assert db.conectar(otra).execute("SELECT count(*) FROM ejecuciones").fetchone()[0] == 2


def test_no_reemplaza_una_copia_que_no_ha_descargado(tmp_path, github):
    ruta = tmp_path / "empleo.db"
    conn = db.conectar(ruta)
    db.iniciar_ejecucion(conn, "2026-01-01", ["p"])
    antes = github.contenido
    with pytest.raises(historial.HistorialError, match="409"):
        historial.subir(conn, ruta, CLAVES)
    assert github.contenido == antes


def test_la_app_se_detiene_si_no_puede_recuperar_el_historial(tmp_path, monkeypatch, github):
    preparar(tmp_path, monkeypatch)
    for nombre, valor in CLAVES.items():
        monkeypatch.setenv(nombre, valor)
    github.caido = True
    app = AppTest.from_file(str(RAIZ / "app.py"), default_timeout=30).run()
    assert "HTTP 401" in app.error[0].value
    assert [b.key for b in app.button] == ["reintentar"]
    assert not (tmp_path / "datos" / "empleo.db").exists()

    github.caido = False
    app.button(key="reintentar").click().run()
    antes = github.contenido
    pulsar_buscar(app)
    assert not app.error
    assert github.contenido != antes


def test_los_estados_se_suben_a_github_con_el_boton(tmp_path, monkeypatch, github):
    preparar(tmp_path, monkeypatch)
    for nombre, valor in CLAVES.items():
        monkeypatch.setenv(nombre, valor)
    app = AppTest.from_file(str(RAIZ / "app.py"), default_timeout=30).run()
    pulsar_buscar(app)
    app.session_state["oferta_id"] = 1
    app.run()
    antes = github.contenido
    app.button(key="marcar-Aplicada").click().run()
    assert github.contenido == antes  # no se sube con cada clic
    assert "sin guardar" in app.warning[0].value

    github.caido = True
    app.button(key="guardar-ahora").click().run()
    assert "HTTP 401" in app.warning[0].value
    github.caido = False
    app.button(key="guardar-ahora").click().run()
    assert not app.warning
    (tmp_path / "copia.db").write_bytes(github.contenido)
    estados = {o["id"]: o["estado"] for o in db.listar_ofertas(db.conectar(tmp_path / "copia.db"))}
    assert estados == {1: "Aplicada", 2: "Sin revisar"}

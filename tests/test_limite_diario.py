"""Límite diario de SerpApi y rotación de palabras clave, con una API simulada."""

import sqlite3

import pytest
import requests
from ayudas import pulsar_buscar
from streamlit.testing.v1 import AppTest
from test_app import RAIZ

from empleo import db
from empleo.config import cargar_config
from empleo.ejecutar import ejecutar_busqueda
from empleo.enlaces import Comprobacion
from empleo.fuentes import construir_fuentes
from empleo.fuentes.google_empleos import GoogleEmpleos
from empleo.modelo import Perfil

PERFILES = [Perfil("A", [f"p{i}" for i in range(10)], "Valencia"),
            Perfil("B", [f"p{i}" for i in range(10)], "remoto")]


class Respuesta:
    def __init__(self, datos, status=200):
        self.datos, self.status_code = datos, status

    def json(self):
        if self.datos is None:
            raise ValueError
        return self.datos


class Api:
    """Devuelve una oferta distinta por consulta, salvo las respuestas indicadas en `fallos`."""

    def __init__(self, **fallos):
        self.fallos = fallos  # número de petición (n1, n2…) → respuesta o excepción
        self.consultas = []

    def get(self, url, params, timeout):
        self.consultas.append(params["q"])
        fallo = self.fallos.get(f"n{len(self.consultas)}")
        if isinstance(fallo, BaseException):
            raise fallo
        return fallo or Respuesta({"jobs_results": [
            {"title": params["q"], "company_name": "ACME", "share_link": "https://g.es/1"}]})


@pytest.fixture
def conn(tmp_path):
    return db.conectar(tmp_path / "t.db")


@pytest.fixture
def reloj(monkeypatch):
    hora = {"ahora": "2026-01-01T10:00:00"}
    monkeypatch.setattr(db, "ahora", lambda: hora["ahora"])
    return hora


def buscar(conn, api, limite=8, perfiles=PERFILES, **opciones):
    opciones = {"paginas": 1} | opciones
    fuente = GoogleEmpleos("CLAVE", session=api, limite_diario=limite, **opciones)
    return ejecutar_busqueda(conn, perfiles, [fuente])[1]["google_empleos"]


def test_el_limite_se_respeta_entre_clics_y_se_renueva_a_medianoche(conn, reloj):
    api = Api()
    for _ in range(3):
        buscar(conn, api, limite=5)
    assert len(api.consultas) == 5
    reloj["ahora"] = "2026-01-01T23:59:59"
    buscar(conn, api, limite=5)
    assert len(api.consultas) == 5
    reloj["ahora"] = "2026-01-02T00:00:00"
    buscar(conn, api, limite=5)
    assert len(api.consultas) == 10


def test_en_tres_dias_se_busca_todo_y_en_un_mes_no_se_pasa_de_248(conn, reloj):
    api = Api()
    for dia in range(1, 32):
        reloj["ahora"] = f"2026-01-{dia:02}T09:00:00"
        buscar(conn, api)
        if dia == 1:
            assert api.consultas[:4] == ["p0 Valencia", "p0 remoto", "p1 Valencia", "p1 remoto"]
        if dia == 3:
            assert len(set(api.consultas)) == 20
    assert len(api.consultas) == 248
    veces = [api.consultas.count(c) for c in set(api.consultas)]
    assert max(veces) - min(veces) <= 1


@pytest.mark.parametrize("rechazo", [
    Respuesta({"error": "Your account has run out of searches."}, 429),
    Respuesta(None, 429), Respuesta({"error": "Invalid API key."}, 401)])
def test_si_serpapi_rechaza_se_para_y_conserva_lo_encontrado(conn, rechazo):
    api = Api(n3=rechazo)
    resumen = buscar(conn, api)
    assert len(api.consultas) == 3
    assert resumen["nuevas"] == 2 and "SerpApi" in resumen["error"]
    assert db.peticiones_hoy(conn, "google_empleos") == 2  # la rechazada no cuenta


def test_una_consulta_fallida_gasta_pero_vuelve_a_ser_la_primera(conn):
    api = Api(n1=requests.ReadTimeout(), n2=requests.ReadTimeout())
    resumen = buscar(conn, api, limite=4)
    assert api.consultas == ["p0 Valencia", "p0 Valencia", "p0 remoto", "p1 Valencia"]
    assert "p0 Valencia" in resumen["error"]
    buscar(conn, api, limite=5)
    assert api.consultas[4:] == ["p0 Valencia"]


def test_reintentos_y_paginas_no_pasan_del_limite(conn):
    api = Api(n1=requests.ReadTimeout())
    assert "no quedan búsquedas" in buscar(conn, api, limite=1)["error"]
    assert len(api.consultas) == 1

    pagina = Respuesta({"jobs_results": [{"title": "uno"}],
                        "serpapi_pagination": {"next_page_token": "T"}})
    api = Api(n1=pagina)
    resumen = buscar(conn, api, limite=2, paginas=2)  # queda 1: no llega a la página 2
    assert len(api.consultas) == 1
    assert resumen["nuevas"] == 1 and resumen["error"] is None


def test_una_busqueda_interrumpida_cuenta_y_conserva_lo_guardado(conn, tmp_path):
    with pytest.raises(KeyboardInterrupt):
        buscar(conn, Api(n3=KeyboardInterrupt()))
    otra = db.conectar(tmp_path / "t.db")
    assert db.peticiones_hoy(otra, "google_empleos") == 3
    assert len(db.listar_ofertas(otra)) == 2


def test_dos_pestanas_no_pasan_del_limite(conn, tmp_path):
    otra = db.conectar(tmp_path / "t.db")
    a = db.iniciar_consulta(conn, "f", "A", "x")
    b = db.iniciar_consulta(otra, "f", "A", "y")
    pedidas = [db.reservar_peticion(c, i, 3) for _ in range(3) for c, i in ((conn, a), (otra, b))]
    assert pedidas == [True, True, True, False, False, False]


def test_sin_limite_se_busca_todo(conn):
    api = Api()
    buscar(conn, api, limite=None)
    assert len(api.consultas) == 20


def test_la_misma_oferta_con_varias_palabras_se_cuenta_una_vez(conn):
    misma = {"jobs_results": [{"title": "Growth", "company_name": "ACME"}]}
    api = Api(n1=Respuesta(misma), n2=Respuesta(misma))
    resumen = buscar(conn, api, perfiles=[Perfil("A", ["x", "y"])])
    assert (resumen["encontradas"], resumen["nuevas"]) == (1, 1)


def test_la_configuracion_real_limita_a_8():
    fuentes, _ = construir_fuentes(cargar_config(RAIZ / "config.yaml"), {"SERPAPI_KEY": "x"})
    assert fuentes[0].limite_diario == 8


def test_una_base_sin_la_tabla_se_copia_antes_de_actualizarla(tmp_path):
    ruta = tmp_path / "empleo.db"
    db.conectar(ruta).close()
    with sqlite3.connect(ruta) as vieja:
        vieja.execute("DROP TABLE consultas")
    vieja.close()
    for _ in range(2):
        db.conectar(ruta).close()
    assert len(list((tmp_path / "copias").iterdir())) == 1


def test_la_app_muestra_el_gasto_y_desactiva_el_boton(tmp_path, monkeypatch):
    (tmp_path / "config.yaml").write_text("""
perfiles:
  - {nombre: A, palabras_clave: [x, y, z]}
fuentes:
  google_empleos: {activa: true, paginas: 1, limite_diario: 2}
""", encoding="utf-8")
    monkeypatch.setenv("EMPLEO_CONFIG", str(tmp_path / "config.yaml"))
    monkeypatch.setenv("SERPAPI_KEY", "CLAVE")
    api = Api()
    monkeypatch.setattr(requests.Session, "get", lambda self, *a, **k: api.get(*a, **k))
    monkeypatch.setattr("empleo.enlaces.comprobar", lambda url: Comprobacion(200, url))

    app = AppTest.from_file(str(RAIZ / "app.py"), default_timeout=30).run()
    otra_pestana = AppTest.from_file(str(RAIZ / "app.py"), default_timeout=30).run()
    assert not app.button(key="buscar").disabled
    pulsar_buscar(app)
    assert not app.exception
    assert "Búsquedas de Google usadas hoy: 2 de 2" in [t.value for t in app.text]
    assert "mañana" in app.info[0].value
    pulsar_buscar(otra_pestana)  # ahí el botón seguía activo
    assert len(api.consultas) == 2
    assert app.button(key="buscar").disabled
    assert app.checkbox[0].label == "Solo nuevas (2)"  # y no ha borrado las marcas de «Nueva»

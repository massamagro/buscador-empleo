import pytest
import requests

from empleo import db, enlaces
from empleo.fuentes.google_empleos import GoogleEmpleos, elegir_enlaces, rango_enlace
from empleo.modelo import Oferta, Perfil


class Respuesta:
    def __init__(self, status=200, datos=None, url=""):
        self.status_code, self._datos, self.url = status, datos, url

    def json(self):
        return self._datos

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass


def test_solo_404_y_410_marcan_la_oferta_como_caducada(tmp_path, monkeypatch):
    def get(url, **_):
        estado = url.rsplit("/", 1)[1]
        if estado == "sin-red":
            raise requests.ConnectionError
        return Respuesta(int(estado), url=url)

    monkeypatch.setattr(enlaces.requests, "get", get)
    conn = db.conectar(tmp_path / "t.db")
    for estado in ("200", "403", "404", "410", "429", "500", "sin-red"):
        oferta = Oferta("x", estado, f"https://a.es/{estado}", "Puesto")
        db.guardar_oferta(conn, oferta, 1, "p", "t")

    assert enlaces.marcar_caducadas(conn) == 2
    caducadas = {o["id_externo"] for o in db.listar_ofertas(conn) if o["caducada"]}
    assert caducadas == {"404", "410"}
    assert enlaces.marcar_caducadas(conn) == 0  # no se vuelven a consultar


def test_portales_excluidos():
    euspert = {"title": "Euspert", "link": "https://es.euspert.com/1"}
    linkedin = {"title": "LinkedIn", "link": "https://linkedin.com/2"}
    datos = {"jobs_results": [
        {"title": "Solo Euspert", "apply_options": [euspert]},
        {"title": "En los dos", "apply_options": [euspert, linkedin]},
        {"title": "Sin opciones", "share_link": "https://google.com/3"},
    ]}

    class Sesion:
        def get(self, *_, **__):
            return Respuesta(datos=datos)

    fuente = GoogleEmpleos("CLAVE", paginas=1, session=Sesion(), portales_excluidos=["Euspert"])
    ofertas = fuente.buscar(Perfil(nombre="p", palabras_clave=["x"]))

    assert [(o.titulo, o.url) for o in ofertas] == [
        ("En los dos", "https://linkedin.com/2"), ("Sin opciones", "https://google.com/3")]
    assert ofertas[0].enlaces_alternativos == []


def simular(monkeypatch, **respuestas):
    """Cada dominio responde (código, dirección final). Devuelve la lista de lo consultado."""
    pedidas = []

    def get(url, **_):
        pedidas.append(url)
        estado, final = respuestas[url.split("/")[2].split(".")[0]]
        return Respuesta(estado, url=final or url)

    monkeypatch.setattr(enlaces.requests, "get", get)
    return pedidas


def guardar(conn, *alternativos, url="https://uno.es/1", ahora="2026-01-01T10:00:00"):
    oferta = Oferta("x", "1", url, "Puesto", portal="Uno", enlaces_alternativos=list(alternativos))
    db.guardar_oferta(conn, oferta, 1, "p", ahora)


@pytest.fixture
def conn(tmp_path):
    return db.conectar(tmp_path / "t.db")


@pytest.fixture
def reloj(monkeypatch):
    hora = {"ahora": "2026-01-01T12:00:00"}
    monkeypatch.setattr(db, "ahora", lambda: hora["ahora"])
    return hora


@pytest.mark.parametrize(("final", "guardada"), [
    ("https://acme.com/empleo/7?utm_source=g&id=2", "https://acme.com/empleo/7?id=2"),
    ("https://www.uno.es/ofertas", ""),  # misma web
    ("https://acme.com/", ""),  # portada
    ("https://acme.com/login?next=7", ""),
    ("https://acme.com/login.php", ""),
    ("https://acme.com/empleo/account-manager", "https://acme.com/empleo/account-manager"),
    ("https://login.acme.com/empleo/7", ""),
    ("https://jooble.org/desc/7", ""),  # agregador
])
def test_guarda_el_destino_solo_si_es_una_oferta_en_otra_web(conn, monkeypatch, final, guardada):
    simular(monkeypatch, uno=(200, final))
    guardar(conn)
    enlaces.marcar_caducadas(conn)
    fila = db.listar_ofertas(conn)[0]
    assert (fila["url"], fila["url_final"]) == ("https://uno.es/1", guardada)


def test_un_enlace_muerto_se_cambia_por_otro_que_funcione(conn, monkeypatch):
    simular(monkeypatch, uno=(404, ""), jooble=(200, ""), dos=(404, ""), tres=(200, ""))
    guardar(conn, "https://jooble.org/1", "https://dos.es/1", "https://tres.es/1")
    assert enlaces.marcar_caducadas(conn) == 0
    fila = db.listar_ofertas(conn)[0]
    assert (fila["url"], fila["portal"], fila["caducada"]) == ("https://tres.es/1", "tres.es", "")
    assert fila["enlaces_alternativos"].split("\n") == [
        "https://jooble.org/1", "https://dos.es/1", "https://uno.es/1"]


def test_caduca_si_solo_responden_agregadores_portadas_o_bloqueos(conn, monkeypatch):
    simular(monkeypatch, uno=(410, ""), jooble=(200, ""), dos=(200, "https://dos.es/"),
            tres=(403, ""))
    guardar(conn, "https://jooble.org/1", "https://dos.es/1", "https://tres.es/1")
    assert enlaces.marcar_caducadas(conn) == 1
    assert db.listar_ofertas(conn)[0]["url"] == "https://uno.es/1"


def test_cada_oferta_se_revisa_cada_tres_dias_salvo_las_descartadas(conn, monkeypatch, reloj):
    pedidas = simular(monkeypatch, uno=(200, ""))
    guardar(conn)
    enlaces.marcar_caducadas(conn)
    reloj["ahora"] = "2026-01-04T11:59:59"
    enlaces.marcar_caducadas(conn)
    assert len(pedidas) == 1
    reloj["ahora"] = "2026-01-04T12:00:00"
    enlaces.marcar_caducadas(conn)
    assert len(pedidas) == 2
    db.cambiar_estado(conn, 1, "Descartada")
    reloj["ahora"] = "2026-02-01T12:00:00"
    enlaces.marcar_caducadas(conn)
    assert len(pedidas) == 2


def test_si_falla_la_red_se_reintenta_en_la_siguiente_busqueda(conn, monkeypatch, reloj):
    pedidas = simular(monkeypatch, uno=(503, ""))
    guardar(conn)
    enlaces.marcar_caducadas(conn)
    enlaces.marcar_caducadas(conn)
    assert len(pedidas) == 2


def test_una_caducada_vuelve_si_se_encuentra_otra_vez_y_funciona(conn, monkeypatch, reloj):
    simular(monkeypatch, uno=(404, ""))
    guardar(conn)
    assert enlaces.marcar_caducadas(conn) == 1
    reloj["ahora"] = "2026-01-05T12:00:00"
    guardar(conn, ahora="2026-01-05T11:00:00")
    assert enlaces.marcar_caducadas(conn) == 0  # sigue muerta: no se cuenta dos veces
    assert db.listar_ofertas(conn)[0]["caducada"]

    pedidas = simular(monkeypatch, uno=(200, ""))
    enlaces.marcar_caducadas(conn)
    assert pedidas == []  # nadie la ha vuelto a ver
    guardar(conn, ahora="2026-01-06T11:00:00")
    enlaces.marcar_caducadas(conn)
    assert db.listar_ofertas(conn)[0]["caducada"] == ""


def test_orden_de_los_enlaces():
    opciones = [{"title": t, "link": u} for t, u in (
        ("Jooble", "https://es.jooble.org/1"), ("LinkedIn", "https://linkedin.com/2"),
        ("Lever", "https://jobs.lever.co/acme/3"), ("Grupo Acme", "https://careers.acme.es/4"))]
    portal, url, otros = elegir_enlaces({"company_name": "Grupo Acmé, S.L.",
                                         "apply_options": opciones})
    assert (portal, url) == ("Grupo Acme", "https://careers.acme.es/4")
    assert otros == ["https://jobs.lever.co/acme/3", "https://linkedin.com/2",
                     "https://es.jooble.org/1"]


@pytest.mark.parametrize(("empresa", "url", "rango"), [
    ("Acme", "https://www.acme.com.es/1", 0), ("Red Acme", "https://red-acme.com/1", 0),
    ("Otra", "https://acme.com/1", 2), ("", "https://acme.com/1", 2),
    ("Otra", "https://clever.com/1", 2), ("Talent", "https://talent.com/1", 3),
    ("Acme", "https://[mal", 3),
])
def test_rango_de_un_enlace(empresa, url, rango):
    assert rango_enlace(empresa, "", url) == rango

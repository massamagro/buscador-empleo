import requests

from empleo import db, enlaces
from empleo.fuentes.google_empleos import GoogleEmpleos
from empleo.modelo import Oferta, Perfil


class Respuesta:
    def __init__(self, status=200, datos=None):
        self.status_code, self._datos = status, datos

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
        return Respuesta(int(estado))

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

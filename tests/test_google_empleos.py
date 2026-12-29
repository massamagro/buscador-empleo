import json
from pathlib import Path

import pytest
import requests

from empleo.fuentes.base import FuenteError
from empleo.fuentes.google_empleos import GoogleEmpleos
from empleo.modelo import Perfil

FIXTURES = Path(__file__).parent / "fixtures"
PERFIL = Perfil(nombre="p", palabras_clave=["marketing digital"], ubicacion="Madrid")


class Respuesta:
    def __init__(self, datos, status=200):
        self._datos, self.status_code = datos, status

    def json(self):
        return self._datos


class SesionFalsa:
    """Devuelve respuestas grabadas y anota los parámetros pedidos."""

    def __init__(self, respuestas):
        self.respuestas = list(respuestas)
        self.peticiones = []

    def get(self, url, params, timeout):
        self.peticiones.append(dict(params))
        siguiente = self.respuestas.pop(0)
        if isinstance(siguiente, Exception):
            raise siguiente
        return siguiente


def grabada(nombre):
    return Respuesta(json.loads((FIXTURES / nombre).read_text(encoding="utf-8")))


def test_lee_dos_paginas_sin_duplicar():
    sesion = SesionFalsa([grabada("google_jobs_pagina1.json"), grabada("google_jobs_pagina2.json")])
    fuente = GoogleEmpleos("CLAVE", paginas=2, session=sesion)

    ofertas = fuente.buscar(PERFIL)

    assert len(ofertas) == 3  # 4 resultados, uno repetido
    assert fuente.busquedas_hechas == 2
    assert sesion.peticiones[0]["q"] == "marketing digital Madrid"
    assert sesion.peticiones[0]["gl"] == "es"
    assert sesion.peticiones[1]["next_page_token"] == "TOKEN_P2"


def test_convierte_al_formato_comun():
    sesion = SesionFalsa([grabada("google_jobs_pagina1.json")])
    oferta = GoogleEmpleos("CLAVE", paginas=1, session=sesion).buscar(PERFIL)[0]

    assert oferta.id_externo == "AAAA1111aaaa=="  # htidocid, estable entre búsquedas
    assert oferta.url == "https://www.linkedin.com/jobs/view/1001"  # sin utm_*
    assert oferta.portal == "LinkedIn"
    assert oferta.modalidad == "Remoto"
    assert oferta.dias_publicada == 2  # «hace 2 días» → fecha ISO aproximada
    assert oferta.empresa == "Agencia Alfa"


def test_para_cuando_no_hay_mas_paginas():
    sesion = SesionFalsa([grabada("google_jobs_pagina2.json")])
    GoogleEmpleos("CLAVE", paginas=5, session=sesion).buscar(PERFIL)
    assert len(sesion.peticiones) == 1


def test_sin_resultados_no_es_un_error():
    aviso = {"error": "Google hasn't returned any results for this query."}
    sesion = SesionFalsa([Respuesta(aviso)])
    assert GoogleEmpleos("CLAVE", session=sesion).buscar(PERFIL) == []


def test_error_de_api_se_explica():
    sesion = SesionFalsa([Respuesta({"error": "Invalid API key."}, status=401)])
    with pytest.raises(FuenteError, match="Invalid API key"):
        GoogleEmpleos("CLAVE", session=sesion).buscar(PERFIL)


def test_error_de_red_no_muestra_la_clave():
    fallo = requests.ConnectionError("https://serpapi.com/search.json?api_key=CLAVE_SECRETA")
    sesion = SesionFalsa([fallo, fallo])  # intento y reintento
    with pytest.raises(FuenteError) as error:
        GoogleEmpleos("CLAVE_SECRETA", session=sesion).buscar(PERFIL)
    assert "CLAVE_SECRETA" not in str(error.value)


def test_reintenta_una_vez_si_se_agota_el_tiempo():
    sesion = SesionFalsa([requests.ReadTimeout(), grabada("google_jobs_pagina2.json")])
    ofertas = GoogleEmpleos("CLAVE", paginas=1, session=sesion).buscar(PERFIL)
    assert len(ofertas) == 2
    assert len(sesion.peticiones) == 2


def test_una_consulta_fallida_no_pierde_las_demas():
    perfil = Perfil(nombre="p", palabras_clave=["growth", "revenue"], ubicacion="remoto")
    sesion = SesionFalsa([requests.ReadTimeout(), requests.ReadTimeout(),
                          grabada("google_jobs_pagina2.json")])
    fuente = GoogleEmpleos("CLAVE", paginas=1, session=sesion)
    progreso = []
    fuente.progreso = progreso.append

    ofertas = fuente.buscar(perfil)

    assert len(ofertas) == 2
    assert len(fuente.avisos) == 1 and "growth remoto" in fuente.avisos[0]
    assert progreso == ["Google Empleos: «growth remoto»", "Google Empleos: «revenue remoto»"]

from datetime import date

import pytest

from empleo.fuentes.extensiones import dias_desde, leer
from empleo.fuentes.google_empleos import convertir, elegir_enlaces

HOY = date(2026, 10, 7)


@pytest.mark.parametrize("texto, dias", [
    ("hace 3 días", 3), ("Hace 1 día", 1), ("hace 2 semanas", 14), ("hace 1 mes", 30),
    ("hace 5 horas", 0), ("hace un mes", 30), ("3 days ago", 3), ("2 weeks ago", 14),
    ("Hace más de 30 días", None), ("hace 30+ días", 30), ("Jornada completa", None), ("hoy", 0),
])
def test_dias_desde(texto, dias):
    assert dias_desde(texto) == dias


def test_lee_etiquetas_en_espanol_sin_detected_extensions():
    r = {"title": "Marketing Manager", "location": "Valencia",
         "extensions": ["hace 4 días", "Teletrabajo", "Jornada completa", "30.000–36.000 € al año"]}
    datos = leer(r, HOY)
    assert datos["fecha_publicacion"] == "2026-10-03"
    assert datos["dias_publicada"] == 4
    assert datos["modalidad"] == "Remoto"
    assert datos["salario"] == "30.000–36.000 € al año"


def test_hibrido_en_el_titulo_gana_a_teletrabajo():
    r = {"title": "Responsable Marketing, hibrido", "location": "Valencia",
         "extensions": ["Teletrabajo"]}
    assert leer(r, HOY)["modalidad"] == "Híbrido"


def test_sin_datos_queda_vacio():
    datos = leer({"title": "Técnico de marketing", "location": "Valencia"}, HOY)
    assert datos == {"fecha_publicacion": "", "dias_publicada": None, "modalidad": "",
                     "salario": ""}


def test_usa_detected_extensions_si_vienen():
    r = {"title": "x", "detected_extensions": {"posted_at": "2 days ago", "work_from_home": True}}
    datos = leer(r, HOY)
    assert datos["dias_publicada"] == 2 and datos["modalidad"] == "Remoto"


def test_prefiere_el_portal_original_a_los_agregadores():
    r = {"via": "Jooble", "apply_options": [
        {"title": "Jooble", "link": "https://es.jooble.org/jdp/1?utm_source=x"},
        {"title": "BeBee", "link": "https://bebee.com/es/jobs/2"},
        {"title": "LinkedIn", "link": "https://www.linkedin.com/jobs/view/3"},
    ]}
    portal, url, alternativos = elegir_enlaces(r)
    assert (portal, url) == ("LinkedIn", "https://www.linkedin.com/jobs/view/3")
    assert alternativos == ["https://es.jooble.org/jdp/1", "https://bebee.com/es/jobs/2"]


def test_si_solo_hay_agregadores_usa_el_primero():
    r = {"apply_options": [{"title": "Jooble", "link": "https://es.jooble.org/jdp/1"}]}
    assert elegir_enlaces(r)[1] == "https://es.jooble.org/jdp/1"


def test_convertir_rellena_modalidad_fecha_y_salario():
    r = {"title": "Product Marketing Lead", "company_name": "Sesame HR", "location": "Valencia",
         "via": "SpainJobs.io", "extensions": ["hace 2 días", "Híbrido"],
         "apply_options": [{"title": "Sesame HR", "link": "https://sesamehr.com/jobs/1"}],
         "job_id": ""}
    oferta = convertir(r, HOY)
    assert oferta.modalidad == "Híbrido"
    assert oferta.fecha_publicacion == "2026-10-05"
    assert oferta.portal == "Sesame HR"

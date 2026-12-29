import pytest

from empleo.config import RAIZ, cargar_config
from empleo.ejecutar import motivo_descarte
from empleo.modelo import Oferta


def perfiles():
    valencia, remoto = cargar_config(RAIZ / "config.yaml").perfiles
    return valencia, remoto


def oferta(**datos):
    base = {"fuente": "t", "id_externo": "1", "url": "u", "titulo": "Marketing Manager"}
    base.update(datos)
    return Oferta(**base)


def test_config_real_tiene_las_diez_palabras_en_ambos_perfiles():
    valencia, remoto = perfiles()
    esperadas = ["marketing manager", "growth", "product marketing+", "técnico de marketing",
                 "comunicaciones", "revenue", "content manager", "SEO", "CRM marketing",
                 "communications manager"]
    assert valencia.palabras_clave == esperadas
    assert remoto.palabras_clave == esperadas


def test_valencia_acepta_valencia_y_rechaza_otras_ubicaciones():
    valencia, _ = perfiles()
    assert motivo_descarte(oferta(ubicacion="Valencia, España"), valencia) is None
    assert motivo_descarte(oferta(ubicacion="València"), valencia) is None
    assert motivo_descarte(oferta(ubicacion="Madrid, España"), valencia)
    assert motivo_descarte(oferta(ubicacion="Castellón, Comunidad Valenciana"), valencia)
    assert motivo_descarte(oferta(ubicacion="Valencia, Carabobo, Venezuela"), valencia)


def test_remoto_exige_que_sea_remota():
    _, remoto = perfiles()
    assert motivo_descarte(oferta(ubicacion="Cualquier lugar", modalidad="Remoto"), remoto) is None
    assert motivo_descarte(oferta(ubicacion="Barcelona (remoto)"), remoto) is None
    assert motivo_descarte(oferta(ubicacion="Barcelona, España"), remoto) == "no es remota"


def test_remoto_descarta_restricciones_de_pais():
    _, remoto = perfiles()
    restringida = oferta(modalidad="Remoto", descripcion="Fully remote role. US only, sorry.")
    abierta = oferta(modalidad="Remoto", descripcion="Remote across Europe, Spain included.")
    assert motivo_descarte(restringida, remoto) == "restricción en la descripción"
    assert motivo_descarte(abierta, remoto) is None


def test_exclusiones_por_palabra_completa():
    valencia, _ = perfiles()
    assert motivo_descarte(oferta(titulo="Becario/a de marketing", ubicacion="Valencia"), valencia)
    assert motivo_descarte(oferta(titulo="Prácticas en growth", ubicacion="Valencia"), valencia)


def test_el_titulo_debe_contener_alguna_palabra_requerida():
    valencia, _ = perfiles()
    # Google la devuelve al buscar «growth» porque la empresa se llama «Bo Growth».
    ajena = oferta(titulo="Líder IT", empresa="Bo Growth", ubicacion="Valencia")
    assert motivo_descarte(ajena, valencia) == "título sin ninguna palabra requerida"
    assert motivo_descarte(oferta(titulo="Técnico/a de Comunicación", ubicacion="Valencia"),
                           valencia) is None


def test_excluye_redes_de_telecomunicaciones_pero_no_redes_sociales():
    valencia, _ = perfiles()
    redes = oferta(titulo="Técnico De Redes / Comunicaciones - Híbrido", ubicacion="Valencia")
    social = oferta(titulo="Técnico de redes sociales y marketing", ubicacion="Valencia")
    assert motivo_descarte(redes, valencia) == "palabra excluida"
    assert motivo_descarte(social, valencia) is None


def test_remoto_descarta_ofertas_con_sede_en_eeuu():
    _, remoto = perfiles()
    eeuu = oferta(titulo="Gerente de Marketing de Crecimiento — Remoto",
                  ubicacion="Chicago, IL, Estados Unidos", modalidad="Remoto")
    espana = oferta(titulo="Growth Marketing Manager", ubicacion="Madrid, España",
                    modalidad="Remoto")
    assert motivo_descarte(eeuu, remoto) == "ubicación excluida"
    assert motivo_descarte(espana, remoto) is None


def test_descarta_ofertas_antiguas_pero_no_las_que_no_tienen_fecha():
    valencia, _ = perfiles()
    assert motivo_descarte(oferta(ubicacion="Valencia", dias_publicada=45),
                           valencia) == "demasiado antigua"
    assert motivo_descarte(oferta(ubicacion="Valencia", dias_publicada=10), valencia) is None
    assert motivo_descarte(oferta(ubicacion="Valencia"), valencia) is None


def test_hibrida_no_cuenta_como_remota():
    _, remoto = perfiles()
    assert motivo_descarte(oferta(titulo="Marketing Manager (remote)", modalidad="Híbrido"),
                           remoto) == "no es remota"


@pytest.mark.parametrize("titulo", [
    "Content Manager", "Responsable de Contenidos", "Creador/a de contenido", "SEO Specialist",
    "Técnico/a SEO", "CRM Manager", "Communications Manager", "Internal Communication Lead",
])
def test_acepta_contenidos_seo_crm_y_comunicacion(titulo):
    valencia, remoto = perfiles()
    assert motivo_descarte(oferta(titulo=titulo, ubicacion="Valencia"), valencia) is None
    assert motivo_descarte(oferta(titulo=titulo, modalidad="Remoto"), remoto) is None


@pytest.mark.parametrize("descripcion", [
    "US only", "This role is US ONLY.", "Remote (U.S. only)", "Open to USA only", "UK only, sorry",
    "You Must be based in the US.", "must be\nlocated in the US", "LATAM only",
    "Solo residentes en Mexico", "SOLO RESIDENTES EN MÉXICO",
])
def test_remoto_descarta_frases_de_pais(descripcion):
    _, remoto = perfiles()
    restringida = oferta(modalidad="Remoto", descripcion=descripcion)
    assert motivo_descarte(restringida, remoto) == "restricción en la descripción"


@pytest.mark.parametrize("descripcion", [
    "A big plus only for you", "We focus only on growth", "Bonus only if targets are met",
    "Contact us only if you speak Spanish", "Must be based in the USSR museum", "",
])
def test_remoto_no_confunde_us_con_otras_palabras(descripcion):
    _, remoto = perfiles()
    assert motivo_descarte(oferta(modalidad="Remoto", descripcion=descripcion), remoto) is None

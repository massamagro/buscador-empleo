from empleo.duplicados import agrupar


def oferta(id_oferta, dia="2026-01-01", **datos):
    base = {"id": id_oferta, "titulo": "Growth Manager", "empresa": "Acme",
            "ubicacion": "Valencia, España", "url": f"https://portal{id_oferta}.es/1",
            "url_final": "", "portal": "P", "enlaces_alternativos": "", "modalidad": "",
            "salario": "", "fecha_publicacion": "", "descripcion": "", "estado": "Sin revisar",
            "fecha_estado": "", "notas": "", "primera_vez_vista": f"{dia}T10:00:00",
            "ejecucion_alta": id_oferta, "caducada": "", "oculta": False}
    return base | datos


def grupos(*ofertas):
    return [fila["ids"] for fila in agrupar(list(ofertas))]


def test_junta_la_misma_oferta_aunque_cambien_tildes_o_signos():
    assert grupos(oferta(1), oferta(2, titulo="GROWTH  manager", empresa="ACMÉ",
                                    ubicacion="València")) == [[1, 2]]


def test_no_junta_ofertas_distintas():
    assert grupos(oferta(1), oferta(2, ubicacion="Madrid, España"), oferta(3, empresa="Otra"),
                  oferta(4, titulo="Growth Lead")) == [[4], [3], [2], [1]]
    assert grupos(oferta(1, empresa=""), oferta(2, empresa="")) == [[2], [1]]


def test_junta_solo_si_hay_60_dias_o_menos():
    assert grupos(oferta(1), oferta(2, dia="2026-03-02")) == [[1, 2]]
    assert grupos(oferta(1), oferta(2, dia="2026-03-03")) == [[2], [1]]


def test_reune_enlaces_estado_y_notas():
    fila = agrupar([
        oferta(1, enlaces_alternativos="https://jooble.org/1", estado="Interesa",
               fecha_estado="2026-01-02", notas="Llamar", salario="30k"),
        oferta(2, url="https://track.es/1", url_final="https://acme.es/7"),
        oferta(3, url="https://acme.es/7", portal="Web")])[0]
    assert fila["enlaces"] == ["https://acme.es/7", "https://portal1.es/1",
                               "https://track.es/1", "https://jooble.org/1"]
    assert (fila["id"], fila["estado"], fila["notas"]) == (1, "Interesa", "Llamar")
    assert (fila["portal"], fila["salario"], fila["ejecucion_alta"]) == ("Web", "30k", 1)


def test_una_repetida_caducada_no_oculta_a_la_que_sigue_viva():
    muerta = {"caducada": "t", "oculta": True}
    fila = agrupar([oferta(1), oferta(2, **muerta)])[0]
    assert not fila["oculta"] and not fila["caducada"]
    assert fila["enlaces"] == ["https://portal1.es/1"]
    assert agrupar([oferta(1, **muerta), oferta(2, **muerta)])[0]["oculta"]


def test_primero_la_que_redirige_a_la_web_de_la_empresa():
    fila = agrupar([oferta(1, url="https://track.es/1", url_final="https://acme.es/7"),
                    oferta(2)])[0]
    assert fila["enlaces"][0] == "https://acme.es/7"

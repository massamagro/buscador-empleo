from empleo import db
from empleo.ejecutar import ejecutar_busqueda
from empleo.modelo import Oferta, Perfil

PERFIL = Perfil(nombre="p", palabras_clave=["x"], excluir=["becario"])


class FuenteFija:
    nombre = "fija"

    def __init__(self, ofertas):
        self.ofertas = ofertas

    def buscar(self, perfil):
        return self.ofertas


class FuenteRota:
    nombre = "rota"

    def buscar(self, perfil):
        raise RuntimeError("bloqueada")


def ofertas(*ids):
    return [Oferta(fuente="fija", id_externo=i, url=f"https://example.com/{i}",
                   titulo=f"Puesto {i}") for i in ids]


def test_segunda_busqueda_no_duplica_y_marca_solo_lo_nuevo(tmp_path):
    conn = db.conectar(tmp_path / "t.db")
    fuente = FuenteFija(ofertas("a", "b"))

    _, r1 = ejecutar_busqueda(conn, [PERFIL], [fuente])
    fuente.ofertas = ofertas("a", "b", "c")
    id2, r2 = ejecutar_busqueda(conn, [PERFIL], [fuente])

    assert r1["fija"]["nuevas"] == 2
    assert r2["fija"]["nuevas"] == 1
    filas = db.listar_ofertas(conn)
    assert len(filas) == 3
    assert [f["id_externo"] for f in filas if f["ejecucion_alta"] == id2] == ["c"]


def test_una_fuente_rota_no_frena_a_las_demas(tmp_path):
    conn = db.conectar(tmp_path / "t.db")
    _, resumen = ejecutar_busqueda(conn, [PERFIL], [FuenteRota(), FuenteFija(ofertas("a"))])

    assert resumen["rota"]["error"] == "p: bloqueada"
    assert resumen["fija"]["nuevas"] == 1
    assert resumen["fija"]["error"] is None
    assert db.ultima_ejecucion(conn)["resumen"]["rota"]["error"] == "p: bloqueada"


def test_exclusiones(tmp_path):
    conn = db.conectar(tmp_path / "t.db")
    becario = Oferta(fuente="fija", id_externo="b", url="u", titulo="Becario de marketing")
    lista = ofertas("a") + [becario]
    _, resumen = ejecutar_busqueda(conn, [PERFIL], [FuenteFija(lista)])

    assert resumen["fija"] == {"encontradas": 2, "descartadas": 1, "nuevas": 1, "error": None}

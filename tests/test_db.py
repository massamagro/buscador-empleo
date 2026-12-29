import time
from datetime import UTC, datetime

from empleo import db
from empleo.modelo import Oferta


def oferta(**cambios):
    datos = dict(fuente="demo", id_externo="x1", url="https://example.com/1",
                 titulo="Puesto original", empresa="Empresa")
    datos.update(cambios)
    return Oferta(**datos)


def test_una_oferta_se_guarda_una_sola_vez(tmp_path):
    conn = db.conectar(tmp_path / "t.db")
    assert db.guardar_oferta(conn, oferta(), 1, "p", "2026-10-07T10:00:00") is True
    assert db.guardar_oferta(conn, oferta(), 2, "p", "2026-10-08T10:00:00") is False
    filas = db.listar_ofertas(conn)
    assert len(filas) == 1
    assert filas[0]["ejecucion_alta"] == 1
    assert filas[0]["ultima_ejecucion_vista"] == 2
    assert filas[0]["ultima_vez_vista"] == "2026-10-08T10:00:00"


def test_una_busqueda_no_sobrescribe_contenido_ni_campos_tuyos(tmp_path):
    conn = db.conectar(tmp_path / "t.db")
    db.guardar_oferta(conn, oferta(), 1, "p", "2026-10-07T10:00:00")
    conn.execute("UPDATE ofertas SET estado = 'Aplicada', notas = 'Llamar el lunes'")
    conn.commit()

    # La fuente devuelve la misma oferta con el título cambiado.
    db.guardar_oferta(conn, oferta(titulo="Título nuevo"), 2, "p", "2026-10-08T10:00:00")

    fila = db.listar_ofertas(conn)[0]
    assert fila["titulo"] == "Puesto original"
    assert fila["estado"] == "Aplicada"
    assert fila["notas"] == "Llamar el lunes"


def test_misma_id_en_fuentes_distintas_son_ofertas_distintas(tmp_path):
    conn = db.conectar(tmp_path / "t.db")
    db.guardar_oferta(conn, oferta(fuente="a"), 1, "p", "t")
    db.guardar_oferta(conn, oferta(fuente="b"), 1, "p", "t")
    assert len(db.listar_ofertas(conn)) == 2


def test_base_de_datos_antigua_recibe_la_columna_nueva(tmp_path):
    import sqlite3
    ruta = tmp_path / "vieja.db"
    vieja = sqlite3.connect(ruta)
    esquema_v01 = db.ESQUEMA.replace(
        "    enlaces_alternativos   TEXT NOT NULL DEFAULT '',  -- uno por línea\n", "")
    vieja.executescript(esquema_v01)
    vieja.close()

    conn = db.conectar(ruta)
    db.guardar_oferta(conn, oferta(enlaces_alternativos=["https://b", "https://c"]), 1, "p", "t")
    assert db.listar_ofertas(conn)[0]["enlaces_alternativos"] == "https://b\nhttps://c"


def test_la_hora_es_la_de_espana_aunque_el_servidor_use_utc(monkeypatch):
    monkeypatch.setenv("TZ", "UTC")
    time.tzset()
    try:
        diferencia = datetime.fromisoformat(db.ahora()) - datetime.now(UTC).replace(tzinfo=None)
    finally:
        monkeypatch.undo()
        time.tzset()
    assert round(diferencia.total_seconds() / 3600) in (1, 2)  # invierno o verano

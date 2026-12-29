import sqlite3
import time
from datetime import UTC, datetime

import pytest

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


def test_cambiar_estado_y_notas_sobreviven_a_otra_busqueda_y_a_un_reinicio(tmp_path):
    ruta = tmp_path / "t.db"
    conn = db.conectar(ruta)
    db.guardar_oferta(conn, oferta(), 1, "p", "2026-10-07T10:00:00")
    db.cambiar_estado(conn, 1, "Aplicada")
    db.guardar_notas(conn, 1, "Llamar el lunes")
    db.guardar_oferta(conn, oferta(), 2, "p", "2026-10-08T10:00:00")
    conn.commit()
    conn.close()

    conn = db.conectar(ruta)
    fila = db.listar_ofertas(conn)[0]
    assert (fila["estado"], fila["notas"]) == ("Aplicada", "Llamar el lunes")
    assert fila["fecha_estado"]
    db.cambiar_estado(conn, 1, "Sin revisar")
    assert db.listar_ofertas(conn)[0]["fecha_estado"] == ""
    with pytest.raises(ValueError):
        db.cambiar_estado(conn, 1, "Otro")


def test_antes_de_actualizar_una_base_antigua_guarda_una_copia(tmp_path):
    ruta = tmp_path / "empleo.db"
    vieja = sqlite3.connect(ruta)
    vieja.executescript("\n".join(
        linea for linea in db.ESQUEMA.splitlines() if "fecha_estado" not in linea))
    db.guardar_oferta(vieja, oferta(), 1, "p", "t")
    vieja.commit()
    vieja.close()

    for _ in range(2):  # la segunda vez ya está al día y no se copia de nuevo
        conn = db.conectar(ruta)
        assert [o["titulo"] for o in db.listar_ofertas(conn)] == ["Puesto original"]
        conn.close()

    copias = list((tmp_path / "copias").iterdir())
    assert len(copias) == 1
    copia = sqlite3.connect(copias[0])
    assert copia.execute("SELECT titulo FROM ofertas").fetchall() == [("Puesto original",)]
    assert "fecha_estado" not in {f[1] for f in copia.execute("PRAGMA table_info(ofertas)")}
    copia.close()


def test_una_base_nueva_no_genera_copias(tmp_path):
    db.conectar(tmp_path / "empleo.db").close()
    assert not (tmp_path / "copias").exists()

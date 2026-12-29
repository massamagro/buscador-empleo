"""Base de datos SQLite y regla de no sobrescritura.

Una oferta se guarda una sola vez. Las búsquedas posteriores solo anotan
cuándo se vio por última vez: nunca tocan su contenido ni tus campos
(estado y notas).
"""

import json
import sqlite3
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

ZONA = ZoneInfo("Europe/Madrid")

ESTADOS = ("Sin revisar", "Interesa", "Aplicada", "Descartada")

ESQUEMA = """
CREATE TABLE IF NOT EXISTS ejecuciones (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    inicio   TEXT NOT NULL,
    fin      TEXT,
    perfiles TEXT NOT NULL DEFAULT '',
    resumen  TEXT NOT NULL DEFAULT '{}'      -- JSON con el resultado por fuente
);

CREATE TABLE IF NOT EXISTS ofertas (
    id                     INTEGER PRIMARY KEY AUTOINCREMENT,
    -- Identidad (solo al insertar)
    fuente                 TEXT NOT NULL,
    id_externo             TEXT NOT NULL,
    url                    TEXT NOT NULL,
    -- Contenido (solo al insertar)
    titulo                 TEXT NOT NULL,
    empresa                TEXT NOT NULL DEFAULT '',
    ubicacion              TEXT NOT NULL DEFAULT '',
    modalidad              TEXT NOT NULL DEFAULT '',
    salario                TEXT NOT NULL DEFAULT '',
    fecha_publicacion      TEXT NOT NULL DEFAULT '',
    descripcion            TEXT NOT NULL DEFAULT '',
    portal                 TEXT NOT NULL DEFAULT '',
    enlaces_alternativos   TEXT NOT NULL DEFAULT '',  -- uno por línea
    perfil                 TEXT NOT NULL DEFAULT '',
    -- Seguimiento (lo actualiza cada búsqueda)
    primera_vez_vista      TEXT NOT NULL,
    ultima_vez_vista       TEXT NOT NULL,
    ejecucion_alta         INTEGER NOT NULL,
    ultima_ejecucion_vista INTEGER NOT NULL,
    caducada               TEXT NOT NULL DEFAULT '',  -- cuándo se vio que el enlace ya no existe
    -- Tuyos (ninguna búsqueda los toca)
    estado                 TEXT NOT NULL DEFAULT 'Sin revisar',
    notas                  TEXT NOT NULL DEFAULT '',
    fecha_estado           TEXT NOT NULL DEFAULT '',  -- cuándo elegiste el estado
    UNIQUE (fuente, id_externo)
);
"""


# Columnas añadidas en versiones posteriores: se crean en bases de datos antiguas.
MIGRACIONES = {
    "enlaces_alternativos": "ALTER TABLE ofertas ADD COLUMN enlaces_alternativos "
                            "TEXT NOT NULL DEFAULT ''",
    "caducada": "ALTER TABLE ofertas ADD COLUMN caducada TEXT NOT NULL DEFAULT ''",
    "fecha_estado": "ALTER TABLE ofertas ADD COLUMN fecha_estado TEXT NOT NULL DEFAULT ''",
}


def ahora() -> str:
    """Hora de España, esté donde esté el servidor (Streamlit Cloud usa UTC)."""
    return datetime.now(ZONA).replace(tzinfo=None).isoformat(timespec="seconds")


def conectar(ruta: str | Path) -> sqlite3.Connection:
    ruta = Path(ruta)
    ruta.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(ruta)
    conn.row_factory = sqlite3.Row
    conn.executescript(ESQUEMA)
    existentes = {fila["name"] for fila in conn.execute("PRAGMA table_info(ofertas)")}
    pendientes = [s for columna, s in MIGRACIONES.items() if columna not in existentes]
    if pendientes:
        _copiar(conn, ruta)
    for sentencia in pendientes:
        conn.execute(sentencia)
    conn.commit()
    return conn


def _copiar(conn: sqlite3.Connection, ruta: Path) -> None:
    """Copia la base de datos en `copias/` antes de cambiar su estructura."""
    carpeta = ruta.parent / "copias"
    carpeta.mkdir(exist_ok=True)
    destino = sqlite3.connect(carpeta / f"{ruta.stem}-{ahora().replace(':', '')}.db")
    try:
        conn.backup(destino)
    finally:
        destino.close()


def iniciar_ejecucion(conn: sqlite3.Connection, inicio: str, perfiles: list[str]) -> int:
    cur = conn.execute(
        "INSERT INTO ejecuciones (inicio, perfiles) VALUES (?, ?)", (inicio, ", ".join(perfiles))
    )
    conn.commit()
    return cur.lastrowid


def cerrar_ejecucion(conn: sqlite3.Connection, ejecucion_id: int, fin: str, resumen: dict) -> None:
    conn.execute(
        "UPDATE ejecuciones SET fin = ?, resumen = ? WHERE id = ?",
        (fin, json.dumps(resumen, ensure_ascii=False), ejecucion_id),
    )
    conn.commit()


def guardar_oferta(conn, oferta, ejecucion_id: int, perfil: str, ahora: str) -> bool:
    """Inserta la oferta si es nueva. Devuelve True si lo era.

    Si ya existía, solo actualiza la fecha y la ejecución en que se vio por última vez.
    """
    cur = conn.execute(
        """
        INSERT INTO ofertas (
            fuente, id_externo, url, titulo, empresa, ubicacion, modalidad, salario,
            fecha_publicacion, descripcion, portal, enlaces_alternativos, perfil,
            primera_vez_vista, ultima_vez_vista, ejecucion_alta, ultima_ejecucion_vista
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT (fuente, id_externo) DO NOTHING
        """,
        (
            oferta.fuente, oferta.id_externo, oferta.url, oferta.titulo, oferta.empresa,
            oferta.ubicacion, oferta.modalidad, oferta.salario, oferta.fecha_publicacion,
            oferta.descripcion, oferta.portal, "\n".join(oferta.enlaces_alternativos), perfil,
            ahora, ahora, ejecucion_id, ejecucion_id,
        ),
    )
    if cur.rowcount == 1:
        return True
    conn.execute(
        """
        UPDATE ofertas SET ultima_vez_vista = ?, ultima_ejecucion_vista = ?
        WHERE fuente = ? AND id_externo = ?
        """,
        (ahora, ejecucion_id, oferta.fuente, oferta.id_externo),
    )
    return False


def cambiar_estado(conn: sqlite3.Connection, id_oferta: int, estado: str) -> None:
    """Guarda tu decisión sobre una oferta y cuándo la tomaste."""
    if estado not in ESTADOS:
        raise ValueError(f"Estado desconocido: {estado}")
    fecha = "" if estado == "Sin revisar" else ahora()
    conn.execute("UPDATE ofertas SET estado = ?, fecha_estado = ? WHERE id = ?",
                 (estado, fecha, id_oferta))
    conn.commit()


def guardar_notas(conn: sqlite3.Connection, id_oferta: int, notas: str) -> None:
    conn.execute("UPDATE ofertas SET notas = ? WHERE id = ?", (notas, id_oferta))
    conn.commit()


def ultima_ejecucion(conn: sqlite3.Connection) -> dict | None:
    fila = conn.execute(
        "SELECT * FROM ejecuciones WHERE fin IS NOT NULL ORDER BY id DESC LIMIT 1"
    ).fetchone()
    if fila is None:
        return None
    datos = dict(fila)
    datos["resumen"] = json.loads(datos["resumen"] or "{}")
    return datos


def listar_ofertas(conn: sqlite3.Connection) -> list[dict]:
    filas = conn.execute(
        "SELECT * FROM ofertas ORDER BY primera_vez_vista DESC, id DESC"
    ).fetchall()
    return [dict(f) for f in filas]

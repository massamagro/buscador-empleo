"""Base de datos SQLite y regla de no sobrescritura.

Una oferta se guarda una sola vez. Las búsquedas posteriores solo anotan
cuándo se vio por última vez: nunca tocan su contenido ni tus campos
(estado y notas). Solo la comprobación de enlaces puede cambiar los enlaces.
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
    comprobada             TEXT NOT NULL DEFAULT '',  -- última revisión del enlace
    url_final              TEXT NOT NULL DEFAULT '',  -- adónde redirige url, si es otra web
    -- Tuyos (ninguna búsqueda los toca)
    estado                 TEXT NOT NULL DEFAULT 'Sin revisar',
    notas                  TEXT NOT NULL DEFAULT '',
    fecha_estado           TEXT NOT NULL DEFAULT '',  -- cuándo elegiste el estado
    UNIQUE (fuente, id_externo)
);

-- Cada palabra clave buscada en cada perfil: para el límite diario y para rotarlas.
CREATE TABLE IF NOT EXISTS consultas (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    momento    TEXT NOT NULL,
    fuente     TEXT NOT NULL,
    perfil     TEXT NOT NULL,
    palabra    TEXT NOT NULL,
    peticiones INTEGER NOT NULL DEFAULT 0,  -- con reintentos y páginas
    completada INTEGER NOT NULL DEFAULT 0
);
"""


# Columnas añadidas en versiones posteriores: se crean en bases de datos antiguas.
MIGRACIONES = {
    "enlaces_alternativos": "ALTER TABLE ofertas ADD COLUMN enlaces_alternativos "
                            "TEXT NOT NULL DEFAULT ''",
    "caducada": "ALTER TABLE ofertas ADD COLUMN caducada TEXT NOT NULL DEFAULT ''",
    "fecha_estado": "ALTER TABLE ofertas ADD COLUMN fecha_estado TEXT NOT NULL DEFAULT ''",
    "comprobada": "ALTER TABLE ofertas ADD COLUMN comprobada TEXT NOT NULL DEFAULT ''",
    "url_final": "ALTER TABLE ofertas ADD COLUMN url_final TEXT NOT NULL DEFAULT ''",
}


def ahora() -> str:
    """Hora de España, esté donde esté el servidor (Streamlit Cloud usa UTC)."""
    return datetime.now(ZONA).replace(tzinfo=None).isoformat(timespec="seconds")


def conectar(ruta: str | Path) -> sqlite3.Connection:
    ruta = Path(ruta)
    ruta.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(ruta)
    conn.row_factory = sqlite3.Row
    tablas = {fila["name"] for fila in conn.execute("SELECT name FROM sqlite_master")}
    pendientes = []
    if "ofertas" in tablas:
        existentes = {fila["name"] for fila in conn.execute("PRAGMA table_info(ofertas)")}
        pendientes = [s for columna, s in MIGRACIONES.items() if columna not in existentes]
        if pendientes or "consultas" not in tablas:
            _copiar(conn, ruta)
    conn.executescript(ESQUEMA)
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


def peticiones_hoy(conn: sqlite3.Connection, fuente: str) -> int:
    return conn.execute(
        "SELECT COALESCE(SUM(peticiones), 0) FROM consultas "
        "WHERE fuente = ? AND substr(momento, 1, 10) = ?", (fuente, ahora()[:10])
    ).fetchone()[0]


def ultimas_consultas(conn: sqlite3.Connection, fuente: str) -> dict[tuple[str, str], int]:
    """Última consulta completada de cada (perfil, palabra). Un id mayor es más reciente."""
    return {(f["perfil"], f["palabra"]): f["ultima"] for f in conn.execute(
        "SELECT perfil, palabra, MAX(id) AS ultima FROM consultas "
        "WHERE fuente = ? AND completada = 1 GROUP BY perfil, palabra", (fuente,))}


def iniciar_consulta(conn: sqlite3.Connection, fuente: str, perfil: str, palabra: str) -> int:
    cur = conn.execute(
        "INSERT INTO consultas (momento, fuente, perfil, palabra) VALUES (?, ?, ?, ?)",
        (ahora(), fuente, perfil, palabra))
    conn.commit()
    return cur.lastrowid


def reservar_peticion(conn: sqlite3.Connection, consulta_id: int, limite: int | None) -> bool:
    """Apunta una petición antes de enviarla. Devuelve False si ya no caben más hoy.

    Se comprueba y se apunta en una sola sentencia, para que dos pestañas no pasen del límite.
    """
    cur = conn.execute(
        """
        UPDATE consultas SET peticiones = peticiones + 1
        WHERE id = ? AND (? IS NULL OR ? > (
            SELECT SUM(c.peticiones) FROM consultas c WHERE c.fuente = consultas.fuente
            AND substr(c.momento, 1, 10) = substr(consultas.momento, 1, 10)))
        """, (consulta_id, limite, limite))
    conn.commit()
    return cur.rowcount == 1


def devolver_peticion(conn: sqlite3.Connection, consulta_id: int) -> None:
    """La fuente rechazó la petición sin buscar: no cuenta como gastada."""
    conn.execute("UPDATE consultas SET peticiones = peticiones - 1 WHERE id = ?", (consulta_id,))
    conn.commit()


def completar_consulta(conn: sqlite3.Connection, consulta_id: int) -> None:
    conn.execute("UPDATE consultas SET completada = 1 WHERE id = ?", (consulta_id,))
    conn.commit()


def leer_estados(conn: sqlite3.Connection, ids: list[int]) -> list[tuple[int, str, str]]:
    """(id, estado, fecha del estado) de estas ofertas, para poder deshacer un cambio."""
    huecos = ", ".join("?" * len(ids))
    return [tuple(f) for f in conn.execute(
        f"SELECT id, estado, fecha_estado FROM ofertas WHERE id IN ({huecos}) ORDER BY id", ids)]


def cambiar_estado(conn: sqlite3.Connection, id_oferta: int, estado: str,
                   fecha: str | None = None) -> None:
    """Guarda tu decisión sobre una oferta y cuándo la tomaste (ahora, si no se indica)."""
    if estado not in ESTADOS:
        raise ValueError(f"Estado desconocido: {estado}")
    if fecha is None:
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

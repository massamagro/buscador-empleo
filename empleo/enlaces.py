"""Comprueba si las ofertas guardadas siguen publicadas en su portal."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

import requests


def ya_no_existe(url: str) -> bool:
    """True solo si el portal confirma que la oferta no está (404 o 410).

    ponytail: los portales que bloquean la consulta (Jooble, BeBee, Indeed… dan 401/403)
    o que redirigen a un listado (JOB TODAY) se quedan como vigentes; si molestan,
    mejor añadirlos a `portales_excluidos` que intentar leer cada página.
    """
    try:
        with requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=15,
                          stream=True) as respuesta:
            return respuesta.status_code in (404, 410)
    except requests.RequestException:
        return False


def marcar_caducadas(conn) -> int:
    """Anota la fecha en las ofertas cuyo enlace ya no existe. Devuelve cuántas son."""
    filas = conn.execute(
        "SELECT id, url FROM ofertas WHERE caducada = '' AND fuente != 'demo'").fetchall()
    with ThreadPoolExecutor(10) as grupo:
        resultados = list(grupo.map(ya_no_existe, [f["url"] for f in filas]))
    ahora = datetime.now().isoformat(timespec="seconds")
    caducadas = [(ahora, f["id"]) for f, no_existe in zip(filas, resultados, strict=True)
                 if no_existe]
    conn.executemany("UPDATE ofertas SET caducada = ? WHERE id = ?", caducadas)
    conn.commit()
    return len(caducadas)

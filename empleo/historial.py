"""Copia de empleo.db en un repositorio privado de GitHub.

Para hostings que borran el disco al reiniciar (Streamlit Community Cloud). Se activa
con DATOS_REPO («usuario/repo») y DATOS_TOKEN; sin DATOS_REPO, como en local, no hace nada.

ponytail: cada búsqueda guarda la base entera (~1 MB) en el historial de ese repo;
si crece demasiado o hay varios usuarios a la vez, pasar a una base de datos alojada.
"""

import base64
import hashlib
from pathlib import Path

import requests


class HistorialError(Exception):
    pass


def _pedir(metodo: str, claves: dict, **opciones) -> requests.Response:
    try:
        respuesta = requests.request(
            metodo, f"https://api.github.com/repos/{claves['DATOS_REPO']}/contents/empleo.db",
            headers={"Authorization": f"Bearer {claves['DATOS_TOKEN']}",
                     "Accept": "application/vnd.github.raw+json"},
            timeout=60, **opciones)
    except requests.RequestException as error:
        raise HistorialError(f"no se pudo conectar con GitHub ({type(error).__name__})") from None
    if not respuesta.ok:
        raise HistorialError(f"GitHub respondió HTTP {respuesta.status_code}")
    return respuesta


def _anotar_version(ruta_bd: Path, datos: bytes) -> None:
    """Guarda el identificador de git de la copia, que GitHub exige para reemplazarla."""
    sha = hashlib.sha1(b"blob %d\0" % len(datos) + datos).hexdigest()
    ruta_bd.with_suffix(".sha").write_text(sha)


def descargar(ruta_bd: Path, claves: dict) -> None:
    """Recupera la base de datos si aquí no hay ninguna.

    Si falla, lanza error en vez de empezar de cero: así nunca se reemplaza la copia
    buena por una vacía.
    """
    if not claves["DATOS_REPO"] or ruta_bd.exists():
        return
    datos = _pedir("GET", claves).content
    if not datos.startswith(b"SQLite format 3\0"):
        raise HistorialError("la copia de GitHub no es una base de datos válida")
    ruta_bd.parent.mkdir(parents=True, exist_ok=True)
    _anotar_version(ruta_bd, datos)
    ruta_bd.write_bytes(datos)


def subir(conn, ruta_bd: Path, claves: dict) -> None:
    """Sube la base de datos. GitHub la rechaza si la copia cambió desde la última descarga."""
    if not claves["DATOS_REPO"]:
        return
    conn.execute("BEGIN IMMEDIATE")  # nadie escribe mientras se lee el fichero
    try:
        datos = ruta_bd.read_bytes()
    finally:
        conn.rollback()
    ruta_sha = ruta_bd.with_suffix(".sha")
    _pedir("PUT", claves, json={
        "message": "Actualiza el historial",
        "content": base64.b64encode(datos).decode(),
        "sha": ruta_sha.read_text() if ruta_sha.exists() else "",
    })
    _anotar_version(ruta_bd, datos)

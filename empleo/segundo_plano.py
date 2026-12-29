"""Ejecuta la búsqueda en otro hilo, para seguir leyendo ofertas mientras tanto.

Si se ejecutara en la propia página, Streamlit la cortaría a medias al pulsar cualquier cosa.
Solo hay una a la vez, aunque la app esté abierta en varias pestañas.
"""

import logging
import threading
import time
from contextlib import closing
from pathlib import Path

from empleo import db, historial
from empleo.ejecutar import ejecutar_busqueda
from empleo.enlaces import marcar_caducadas

log = logging.getLogger(__name__)


class Buscador:
    def __init__(self, ruta_bd: Path, claves: dict):
        self.ruta_bd = ruta_bd
        self.claves = claves
        self.activa = False
        self.progreso = ""
        self.terminadas = 0  # cuántas han acabado: así cada pestaña sabe si hay una nueva
        self.nuevas = 0
        self.caducadas = 0
        self.fallo: str | None = None  # la búsqueda se cortó a medias
        self.error_subida: str | None = None  # no se pudo copiar a GitHub
        self.subida_desde: float | None = None  # los cambios anteriores ya están en GitHub
        self._cerrojo = threading.Lock()

    def lanzar(self, perfiles: list, fuentes: list) -> bool:
        """Empieza una búsqueda. Devuelve False si ya hay otra en marcha."""
        with self._cerrojo:
            if self.activa:
                return False
            self.activa = True
        self.progreso, self.fallo, self.nuevas, self.caducadas = "", None, 0, 0
        threading.Thread(target=self._buscar, args=(perfiles, fuentes), daemon=True).start()
        return True

    def _buscar(self, perfiles: list, fuentes: list) -> None:
        try:
            with closing(db.conectar(self.ruta_bd)) as conn:  # SQLite: una conexión por hilo
                _, resumen = ejecutar_busqueda(conn, perfiles, fuentes, progreso=self._avanzar)
                self.nuevas = sum(r["nuevas"] for r in resumen.values())
                self._avanzar("Comprobando qué ofertas siguen publicadas")
                self.caducadas = marcar_caducadas(conn)
                self.subir(conn)
        except historial.HistorialError:
            pass  # ya anotado en error_subida
        except Exception as error:  # se enseña en pantalla: nadie más ve este hilo
            log.exception("La búsqueda se ha interrumpido")
            self.fallo = str(error) or type(error).__name__
        finally:
            self.terminadas += 1
            self.activa = False

    def _avanzar(self, texto: str) -> None:
        self.progreso = texto

    def subir(self, conn) -> None:
        """Copia la base de datos a GitHub (en local no hace nada)."""
        desde = time.monotonic()
        try:
            historial.subir(conn, self.ruta_bd, self.claves)
        except historial.HistorialError as error:
            self.error_subida = str(error)
            raise
        self.error_subida, self.subida_desde = None, desde

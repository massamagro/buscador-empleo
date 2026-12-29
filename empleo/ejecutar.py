"""Orquestador: una búsqueda manual recorre cada perfil en cada fuente activa."""

import logging
import re
import unicodedata
from dataclasses import asdict, dataclass
from datetime import datetime

from empleo import db
from empleo.modelo import Oferta, Perfil

log = logging.getLogger(__name__)


@dataclass
class ResultadoFuente:
    encontradas: int = 0
    descartadas: int = 0
    nuevas: int = 0
    error: str | None = None


def _ahora() -> str:
    return datetime.now().isoformat(timespec="seconds")


PALABRAS_REMOTO = ("remoto", "remote", "teletrabajo", "en remoto", "work from home")


def _normalizar(texto: str) -> str:
    """Minúsculas y sin tildes, para comparar sin sorpresas."""
    sin_tildes = unicodedata.normalize("NFKD", texto or "")
    return "".join(c for c in sin_tildes if not unicodedata.combining(c)).lower()


def _contiene_palabra(texto: str, palabra: str) -> bool:
    """Palabra completa: «Valencia» no coincide con «Comunidad Valenciana»."""
    patron = r"\b" + re.escape(_normalizar(palabra)) + r"\b"
    return re.search(patron, _normalizar(texto)) is not None


def _es_remota(oferta: Oferta) -> bool:
    if oferta.modalidad == "Remoto":
        return True
    if oferta.modalidad:  # Híbrido o Presencial
        return False
    texto = f"{oferta.titulo} {oferta.ubicacion}"
    return any(_contiene_palabra(texto, p) for p in PALABRAS_REMOTO)


def motivo_descarte(oferta: Oferta, perfil: Perfil) -> str | None:
    """Devuelve por qué se descarta la oferta para ese perfil, o None si pasa."""
    cabecera = f"{oferta.titulo} {oferta.empresa} {oferta.ubicacion}"
    if any(_contiene_palabra(cabecera, p) for p in perfil.excluir if p):
        return "palabra excluida"
    if perfil.titulo_debe_contener and not any(
        _contiene_palabra(oferta.titulo, p) for p in perfil.titulo_debe_contener if p
    ):
        return "título sin ninguna palabra requerida"
    if perfil.ubicaciones_permitidas and not any(
        _contiene_palabra(oferta.ubicacion, u) for u in perfil.ubicaciones_permitidas
    ):
        return "fuera de las ubicaciones permitidas"
    if any(_contiene_palabra(oferta.ubicacion, u) for u in perfil.ubicaciones_excluidas if u):
        return "ubicación excluida"
    if (perfil.antiguedad_max_dias is not None and oferta.dias_publicada is not None
            and oferta.dias_publicada > perfil.antiguedad_max_dias):
        return "demasiado antigua"
    if perfil.solo_remoto and not _es_remota(oferta):
        return "no es remota"
    descripcion = _normalizar(oferta.descripcion)
    if any(_normalizar(f) in descripcion for f in perfil.descartar_si_descripcion_contiene if f):
        return "restricción en la descripción"
    return None


def ejecutar_busqueda(conn, perfiles: list[Perfil], fuentes: list,
                      progreso=None) -> tuple[int, dict]:
    """Ejecuta una búsqueda completa y devuelve (id de ejecución, resumen por fuente).

    Cada fuente se ejecuta aislada: si una falla, se anota el error y las demás siguen.
    `progreso` es una función opcional que recibe textos para mostrar el avance.
    """
    ejecucion_id = db.iniciar_ejecucion(conn, _ahora(), [p.nombre for p in perfiles])
    resumen: dict[str, ResultadoFuente] = {}

    for fuente in fuentes:
        resultado = ResultadoFuente()
        errores = []
        if hasattr(fuente, "progreso"):
            fuente.progreso = progreso
        for perfil in perfiles:
            if progreso:
                progreso(f"Perfil «{perfil.nombre}»")
            if hasattr(fuente, "avisos"):
                fuente.avisos = []
            try:
                ofertas = fuente.buscar(perfil)
            except Exception as error:  # una fuente nunca tumba la búsqueda
                log.exception("La fuente %s falló con el perfil %s", fuente.nombre, perfil.nombre)
                errores.append(f"{perfil.nombre}: {str(error) or type(error).__name__}")
                continue
            errores += [f"{perfil.nombre}: {aviso}" for aviso in getattr(fuente, "avisos", [])]
            for oferta in ofertas:
                resultado.encontradas += 1
                if motivo_descarte(oferta, perfil):
                    resultado.descartadas += 1
                    continue
                if db.guardar_oferta(conn, oferta, ejecucion_id, perfil.nombre, _ahora()):
                    resultado.nuevas += 1
            conn.commit()
        resultado.error = " · ".join(errores) or None
        resumen[fuente.nombre] = resultado

    resumen_dict = {nombre: asdict(r) for nombre, r in resumen.items()}
    db.cerrar_ejecucion(conn, ejecucion_id, _ahora(), resumen_dict)
    return ejecucion_id, resumen_dict

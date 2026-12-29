"""Orquestador: una búsqueda manual recorre cada perfil en cada fuente activa."""

import logging
import re
import unicodedata
from dataclasses import asdict, dataclass, replace
from functools import partial

from empleo import db
from empleo.fuentes.base import FuenteBloqueada, LimiteDiario
from empleo.modelo import Oferta, Perfil

log = logging.getLogger(__name__)


@dataclass
class ResultadoFuente:
    encontradas: int = 0
    descartadas: int = 0
    nuevas: int = 0
    error: str | None = None


PALABRAS_REMOTO = ("remoto", "remote", "teletrabajo", "en remoto", "work from home")


def _sin_tildes(texto: str) -> str:
    separado = unicodedata.normalize("NFKD", texto or "")
    return "".join(c for c in separado if not unicodedata.combining(c))


def _normalizar(texto: str) -> str:
    """Minúsculas y sin tildes, para comparar sin sorpresas."""
    return _sin_tildes(texto).lower()


def _contiene_palabra(texto: str, palabra: str) -> bool:
    """Palabra completa: «Valencia» no coincide con «Comunidad Valenciana»."""
    patron = r"\b" + re.escape(_normalizar(palabra)) + r"\b"
    return re.search(patron, _normalizar(texto)) is not None


def _contiene_frase(texto: str, frase: str) -> bool:
    """Palabras completas; las que van en mayúsculas en la frase deben estarlo en el texto.

    «US only» no coincide con «plus only» ni con «contact us only if…». `texto` llega sin tildes.
    """
    palabras = [re.escape(p) if p.isupper() else f"(?i:{re.escape(p)})"
                for p in _sin_tildes(frase).split()]
    return re.search(r"(?<!\w)" + r"\s+".join(palabras) + r"(?!\w)", texto) is not None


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
    descripcion = _sin_tildes(oferta.descripcion)
    if any(_contiene_frase(descripcion, f)
           for f in perfil.descartar_si_descripcion_contiene if f.strip()):
        return "restricción en la descripción"
    return None


def quedan_busquedas(conn, fuente) -> bool:
    """False si la fuente ya ha gastado hoy su límite diario."""
    limite = getattr(fuente, "limite_diario", None)
    return limite is None or db.peticiones_hoy(conn, fuente.nombre) < limite


def _tandas(conn, fuente, perfiles: list[Perfil]):
    """Lo que hay que buscar: (perfil, palabra).

    En las fuentes con límite se busca palabra a palabra, empezando por las que llevan más
    tiempo sin completarse. En las demás, el perfil entero de una vez (palabra None).
    """
    if not hasattr(fuente, "limite_diario"):
        return [(perfil, None) for perfil in perfiles]
    ultimas = db.ultimas_consultas(conn, fuente.nombre)
    pares = [(orden, perfil, palabra) for perfil in perfiles
             for orden, palabra in enumerate(perfil.palabras_clave)]
    # A igualdad, por orden de palabra: así se alternan los perfiles.
    pares.sort(key=lambda p: (ultimas.get((p[1].nombre, p[2]), 0), p[0]))
    return [(perfil, palabra) for _, perfil, palabra in pares]


def ejecutar_busqueda(conn, perfiles: list[Perfil], fuentes: list,
                      progreso=None) -> tuple[int, dict]:
    """Ejecuta una búsqueda completa y devuelve (id de ejecución, resumen por fuente).

    Cada fuente se ejecuta aislada: si una falla, se anota el error y las demás siguen.
    `progreso` es una función opcional que recibe textos para mostrar el avance.
    """
    ejecucion_id = db.iniciar_ejecucion(conn, db.ahora(), [p.nombre for p in perfiles])
    resumen: dict[str, ResultadoFuente] = {}

    for fuente in fuentes:
        resultado = ResultadoFuente()
        errores = []
        vistas = set()  # (perfil, oferta): la misma puede salir con varias palabras
        if hasattr(fuente, "progreso"):
            fuente.progreso = progreso
        for perfil, palabra in _tandas(conn, fuente, perfiles):
            consulta_id = None
            busqueda = perfil
            if palabra is not None:
                if not quedan_busquedas(conn, fuente):
                    break
                consulta_id = db.iniciar_consulta(conn, fuente.nombre, perfil.nombre, palabra)
                fuente.reservar = partial(db.reservar_peticion, conn, consulta_id,
                                          fuente.limite_diario)
                fuente.devolver = partial(db.devolver_peticion, conn, consulta_id)
                busqueda = replace(perfil, palabras_clave=[palabra])
            elif progreso:
                progreso(f"Perfil «{perfil.nombre}»")
            try:
                ofertas = fuente.buscar(busqueda)
            except LimiteDiario:  # otra pestaña gastó las últimas
                break
            except FuenteBloqueada as error:
                log.warning("La fuente %s no admite más búsquedas: %s", fuente.nombre, error)
                errores.append(str(error))
                break
            except Exception as error:  # una fuente nunca tumba la búsqueda
                log.exception("La fuente %s falló con el perfil %s", fuente.nombre, perfil.nombre)
                errores.append(f"{perfil.nombre}: {str(error) or type(error).__name__}")
                continue
            for oferta in ofertas:
                if (perfil.nombre, oferta.id_externo) in vistas:
                    continue
                vistas.add((perfil.nombre, oferta.id_externo))
                resultado.encontradas += 1
                if motivo_descarte(oferta, perfil):
                    resultado.descartadas += 1
                    continue
                if db.guardar_oferta(conn, oferta, ejecucion_id, perfil.nombre, db.ahora()):
                    resultado.nuevas += 1
            conn.commit()
            if consulta_id is not None:  # ya están guardadas: la palabra pasa al final de la cola
                db.completar_consulta(conn, consulta_id)
        resultado.error = " · ".join(errores) or None
        resumen[fuente.nombre] = resultado

    resumen_dict = {nombre: asdict(r) for nombre, r in resumen.items()}
    db.cerrar_ejecucion(conn, ejecucion_id, db.ahora(), resumen_dict)
    return ejecucion_id, resumen_dict

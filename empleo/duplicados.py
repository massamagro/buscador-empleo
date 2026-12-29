"""Junta en pantalla las ofertas repetidas. No borra ni cambia nada en la base de datos.

Google da a veces varios identificadores a la misma oferta. Se consideran la misma si
coinciden puesto, empresa y ubicación y se encontraron con menos de DIAS de diferencia.
"""

import re
from datetime import datetime, timedelta

from empleo.fuentes.extensiones import normalizar
from empleo.fuentes.google_empleos import rango_enlace

DIAS = 60
PAISES = {"espana", "spain"}  # «Valencia» y «Valencia, España» son el mismo sitio


def _palabras(texto: str) -> tuple[str, ...]:
    return tuple(re.findall(r"\w+", normalizar(texto)))


def _huella(oferta: dict) -> tuple:
    empresa = _palabras(oferta["empresa"])
    if not empresa:  # sin empresa no hay forma de saber si es la misma
        return (oferta["id"],)
    ubicacion = tuple(p for p in _palabras(oferta["ubicacion"]) if p not in PAISES)
    return _palabras(oferta["titulo"]), empresa, ubicacion


def _antiguedad(oferta: dict) -> tuple:
    return oferta["primera_vez_vista"], oferta["id"]


def agrupar(ofertas: list[dict]) -> list[dict]:
    """Una fila por oferta distinta, de la más reciente a la más antigua.

    Cada oferta de entrada debe traer `oculta` (caducada o de un portal excluido).
    """
    grupos: dict[tuple, list[list[dict]]] = {}
    for oferta in sorted(ofertas, key=_antiguedad):
        tandas = grupos.setdefault(_huella(oferta), [])
        if tandas and _cerca(tandas[-1][0], oferta):
            tandas[-1].append(oferta)
        else:
            tandas.append([oferta])
    filas = [_fusionar(tanda) for tandas in grupos.values() for tanda in tandas]
    return sorted(filas, key=_antiguedad, reverse=True)


def _cerca(primera: dict, otra: dict) -> bool:
    fechas = [datetime.fromisoformat(o["primera_vez_vista"]) for o in (primera, otra)]
    return fechas[1] - fechas[0] <= timedelta(days=DIAS)


def _fusionar(grupo: list[dict]) -> dict:
    """`grupo` va de la más antigua a la más reciente."""
    visibles = [o for o in reversed(grupo) if not o["oculta"]] or grupo[::-1]
    visibles.sort(key=lambda o: rango_enlace(o["empresa"], "", o["url_final"] or o["url"]))
    fila = dict(visibles[0])
    for campo in ("modalidad", "salario", "fecha_publicacion", "descripcion"):
        fila[campo] = next((o[campo] for o in visibles if o[campo]), "")

    # Primero los enlaces principales, que son los que se comprueban, y luego el resto.
    enlaces = [o["url_final"] or o["url"] for o in visibles] + [o["url"] for o in visibles]
    for o in visibles:
        enlaces += o["enlaces_alternativos"].split("\n")

    decididas = [o for o in grupo if o["estado"] != "Sin revisar"]
    decision = max(decididas, key=lambda o: o["fecha_estado"]) if decididas else fila
    notas = dict.fromkeys(o["notas"] for o in grupo if o["notas"])
    return fila | {
        "id": grupo[0]["id"],  # no cambia aunque aparezcan más repetidas
        "ids": [o["id"] for o in grupo],
        "enlaces": [e for e in dict.fromkeys(enlaces) if e],
        "estado": decision["estado"],
        "fecha_estado": decision["fecha_estado"],
        "notas": "\n".join(notas),
        "primera_vez_vista": grupo[0]["primera_vez_vista"],
        "ejecucion_alta": grupo[0]["ejecucion_alta"],
        "oculta": all(o["oculta"] for o in grupo),
    }

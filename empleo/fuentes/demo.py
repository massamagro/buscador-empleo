"""Fuente de demostración: lee ofertas ficticias de un JSON local.

Sirve para probar la app sin gastar búsquedas. Actívala en config.yaml (fuentes.demo).
"""

import json
from pathlib import Path

from empleo.modelo import Oferta, Perfil


class Demo:
    nombre = "demo"

    def __init__(self, ruta: str | Path):
        self.ruta = Path(ruta)

    def buscar(self, perfil: Perfil) -> list[Oferta]:
        with open(self.ruta, encoding="utf-8") as f:
            return [Oferta(fuente=self.nombre, **o) for o in json.load(f)]

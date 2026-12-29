"""Lectura de config.yaml y de las claves privadas del fichero .env."""

import os
from dataclasses import dataclass
from pathlib import Path

import yaml
from dotenv import load_dotenv

from empleo.modelo import Perfil

RAIZ = Path(__file__).resolve().parent.parent


@dataclass
class Config:
    perfiles: list[Perfil]
    fuentes: dict
    carpeta_datos: Path

    @property
    def ruta_bd(self) -> Path:
        return self.carpeta_datos / "empleo.db"


def cargar_config(ruta: str | Path | None = None) -> Config:
    """Carga la configuración. La ruta puede venir de la variable EMPLEO_CONFIG."""
    ruta = Path(ruta or os.environ.get("EMPLEO_CONFIG") or RAIZ / "config.yaml")
    with open(ruta, encoding="utf-8") as f:
        datos = yaml.safe_load(f) or {}

    perfiles = [
        Perfil(
            nombre=p["nombre"],
            palabras_clave=list(p.get("palabras_clave") or []),
            ubicacion=p.get("ubicacion") or "",
            excluir=list(p.get("excluir") or []),
            ubicaciones_permitidas=list(p.get("ubicaciones_permitidas") or []),
            solo_remoto=bool(p.get("solo_remoto", False)),
            descartar_si_descripcion_contiene=list(
                p.get("descartar_si_descripcion_contiene") or []
            ),
            titulo_debe_contener=list(p.get("titulo_debe_contener") or []),
            ubicaciones_excluidas=list(p.get("ubicaciones_excluidas") or []),
            antiguedad_max_dias=p.get("antiguedad_max_dias"),
            ubicacion_google=p.get("ubicacion_google") or "",
        )
        for p in datos.get("perfiles") or []
    ]
    carpeta = Path(datos.get("datos") or "datos")
    if not carpeta.is_absolute():
        carpeta = ruta.parent / carpeta
    return Config(perfiles=perfiles, fuentes=datos.get("fuentes") or {}, carpeta_datos=carpeta)


def cargar_claves() -> dict[str, str]:
    """Lee las claves de .env (si existe) sin sobrescribir variables ya definidas."""
    load_dotenv(RAIZ / ".env", override=False)
    return {nombre: os.environ.get(nombre, "").strip()
            for nombre in ("SERPAPI_KEY", "DATOS_REPO", "DATOS_TOKEN")}

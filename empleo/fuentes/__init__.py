"""Conectores de fuentes de ofertas. Cada uno expone `nombre` y `buscar(perfil)`."""

from empleo.fuentes.demo import Demo
from empleo.fuentes.google_empleos import GoogleEmpleos


def construir_fuentes(config, claves: dict) -> tuple[list, list[str]]:
    """Crea las fuentes activas según config.yaml. Devuelve (fuentes, avisos)."""
    fuentes, avisos = [], []
    conf = config.fuentes

    ge = conf.get("google_empleos") or {}
    if ge.get("activa"):
        if claves.get("SERPAPI_KEY"):
            fuente = GoogleEmpleos(
                api_key=claves["SERPAPI_KEY"],
                paginas=int(ge.get("paginas", 2)),
                pais=ge.get("pais", "es"),
                idioma=ge.get("idioma", "es"),
                portales_excluidos=ge.get("portales_excluidos"),
                limite_diario=(int(ge["limite_diario"])
                               if ge.get("limite_diario") is not None else None),
            )
            # Última respuesta de cada consulta, para revisar qué devuelve Google.
            fuente.carpeta_respuestas = config.carpeta_datos / "respuestas"
            fuentes.append(fuente)
        else:
            avisos.append("Google Empleos está activa pero falta SERPAPI_KEY en el fichero .env.")

    demo = conf.get("demo") or {}
    if demo.get("activa"):
        ruta = config.carpeta_datos.parent / demo.get("fichero", "datos/demo_ofertas.json")
        fuentes.append(Demo(ruta))

    return fuentes, avisos

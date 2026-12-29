"""Lectura de las «extensiones» de Google Empleos: fecha, modalidad, jornada y salario.

Con el idioma en español, SerpApi no siempre rellena `detected_extensions`, así que
también se leen las etiquetas de texto (`extensions`), en español o en inglés:
«hace 3 días», «Teletrabajo», «Jornada completa», «30.000–36.000 € al año»…
"""

import re
import unicodedata
from datetime import date, timedelta

UNIDADES_DIAS = {
    "minuto": 0, "minute": 0, "hora": 0, "hour": 0,
    "dia": 1, "day": 1, "semana": 7, "week": 7, "mes": 30, "month": 30,
    "ano": 365, "year": 365,
}
RE_HACE = re.compile(
    r"(?:hace\s+)?(\d+|un|una|a|an)\s*\+?\s*"
    r"(minutos?|horas?|dias?|semanas?|mes(?:es)?|anos?|minutes?|hours?|days?|weeks?|months?|years?)"
    r"(?:\s+ago)?"
)
PALABRAS_REMOTO = ("teletrabajo", "remoto", "en remoto", "trabajo desde casa", "work from home",
                   "remote", "100% remoto")
PALABRAS_HIBRIDO = ("hibrido", "hibrida", "hybrid")
PALABRAS_PRESENCIAL = ("presencial", "on-site", "onsite", "in-office")
RE_SALARIO = re.compile(r"[€$£]|\beur\b|\bal ano\b|\bal mes\b|\ba la hora\b|\bper hour\b|"
                        r"\ba year\b|\bbrutos?\b")


def normalizar(texto: str) -> str:
    sin_tildes = unicodedata.normalize("NFKD", texto or "")
    return "".join(c for c in sin_tildes if not unicodedata.combining(c)).lower().strip()


def dias_desde(texto: str) -> int | None:
    """«hace 3 días» → 3, «2 weeks ago» → 14, «hace 1 mes» → 30. None si no es una fecha."""
    t = normalizar(texto)
    if t in ("hoy", "today", "ayer", "yesterday"):
        return 0 if t in ("hoy", "today") else 1
    m = RE_HACE.fullmatch(t)
    if not m:
        return None
    cantidad = 1 if m.group(1) in ("un", "una", "a", "an") else int(m.group(1))
    unidad = m.group(2)
    for clave, dias in UNIDADES_DIAS.items():
        if unidad.startswith(clave):
            return cantidad * dias
    return None


def _contiene(texto: str, palabras) -> bool:
    t = normalizar(texto)
    return any(re.search(r"\b" + re.escape(p) + r"\b", t) for p in palabras)


def modalidad(etiquetas: list[str], titulo: str, ubicacion: str, descripcion: str,
              desde_casa: bool = False) -> str:
    """Remoto, Híbrido, Presencial o "" si la oferta no lo dice."""
    cabecera = " ".join([titulo, ubicacion, *etiquetas])
    if _contiene(cabecera, PALABRAS_HIBRIDO):
        return "Híbrido"
    if desde_casa or _contiene(cabecera, PALABRAS_REMOTO):
        return "Remoto"
    if _contiene(cabecera, PALABRAS_PRESENCIAL):
        return "Presencial"
    # La descripción es menos fiable: solo se mira si la cabecera no dice nada.
    if _contiene(descripcion, PALABRAS_HIBRIDO):
        return "Híbrido"
    if _contiene(descripcion, ("100% remoto", "full remote", "fully remote", "teletrabajo 100%")):
        return "Remoto"
    return ""


def leer(r: dict, hoy: date) -> dict:
    """Extrae fecha de publicación (ISO, aproximada), modalidad, jornada y salario."""
    detectadas = r.get("detected_extensions") or {}
    etiquetas = [str(e) for e in r.get("extensions") or []]

    dias = None
    for texto in [detectadas.get("posted_at") or "", *etiquetas]:
        dias = dias_desde(texto)
        if dias is not None:
            break

    salario = str(detectadas.get("salary") or "")
    if not salario:
        salario = next((e for e in etiquetas
                        if RE_SALARIO.search(normalizar(e)) and re.search(r"\d", e)), "")

    return {
        "fecha_publicacion": (hoy - timedelta(days=dias)).isoformat() if dias is not None else "",
        "dias_publicada": dias,
        "modalidad": modalidad(etiquetas, r.get("title") or "", r.get("location") or "",
                               r.get("description") or "",
                               desde_casa=bool(detectadas.get("work_from_home"))),
        "salario": salario,
    }

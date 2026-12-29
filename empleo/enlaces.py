"""Comprueba si las ofertas guardadas siguen publicadas en su portal y adónde llevan."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timedelta
from urllib.parse import urlsplit

import requests

from empleo import db
from empleo.fuentes.google_empleos import es_agregador, limpiar_url

DIAS_ENTRE_COMPROBACIONES = 3
# Páginas intermedias que no son la oferta.
PALABRAS_ACCESO = {"login", "log-in", "signin", "sign-in", "authwall", "auth", "oauth", "sso",
                   "captcha", "checkpoint", "challenge", "consent", "account", "accounts",
                   "acceso"}


@dataclass
class Comprobacion:
    estado: int = 0  # código HTTP; 0 si no hubo respuesta
    final: str = ""  # dirección tras las redirecciones

    @property
    def no_existe(self) -> bool:
        """True solo si el portal confirma que la oferta no está (404 o 410).

        ponytail: los portales que bloquean la consulta (Jooble, BeBee, Indeed… dan 401/403)
        o que redirigen a un listado (JOB TODAY) se quedan como vigentes; si molestan,
        mejor añadirlos a `portales_excluidos` que intentar leer cada página.
        """
        return self.estado in (404, 410)

    @property
    def fiable(self) -> bool:
        """False si falló la red o el portal: se repite en la próxima búsqueda."""
        return self.estado != 0 and not 500 <= self.estado < 600

    @property
    def lleva_a_una_oferta(self) -> bool:
        return self.estado == 200 and not _es_generica(self.final)


def _es_generica(url: str) -> bool:
    """Portadas y páginas de acceso."""
    partes = urlsplit(url)
    ruta = partes.path.lower().strip("/")
    # Trozos completos: «/account» es una página de acceso y «/account-manager» una oferta.
    trozos = [*(t.split(".")[0] for t in ruta.split("/")), *partes.netloc.lower().split(".")]
    return not ruta or not PALABRAS_ACCESO.isdisjoint(trozos)


def _host(url: str) -> str:
    return urlsplit(url).netloc.lower().removeprefix("www.")


def comprobar(url: str) -> Comprobacion:
    try:
        with requests.get(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=15,
                          stream=True) as respuesta:
            return Comprobacion(respuesta.status_code, respuesta.url)
    except (requests.RequestException, ValueError):
        return Comprobacion()


def _revisar(oferta: dict) -> dict | None:
    """Cambios que hay que guardar en la oferta, o None si no se pudo comprobar."""
    url = oferta["url"]
    resultado = comprobar(url)
    if not resultado.fiable:
        return None
    alternativos = [e for e in oferta["enlaces_alternativos"].split("\n") if e]
    cambios = {"url": url, "portal": oferta["portal"], "alternativos": "\n".join(alternativos),
               "url_final": "", "no_existe": False}
    if resultado.no_existe:
        # Los agregadores mantienen ofertas ya cerradas: que respondan no demuestra nada.
        for otro in alternativos:
            if es_agregador("", otro):
                continue
            resultado = comprobar(otro)
            if resultado.lleva_a_una_oferta:
                resto = [e for e in alternativos if e != otro] + [url]
                cambios |= {"url": otro, "portal": _host(otro), "alternativos": "\n".join(resto)}
                break
        else:
            return cambios | {"no_existe": True}
    final = resultado.final
    if (resultado.lleva_a_una_oferta and _host(final) != _host(cambios["url"])
            and not es_agregador("", final)):
        cambios["url_final"] = limpiar_url(final)
    return cambios


def marcar_caducadas(conn) -> int:
    """Revisa los enlaces y anota las ofertas que ya no existen. Devuelve cuántas son.

    Cada oferta se revisa cada 3 días, salvo las descartadas. Las caducadas solo se revisan
    si una búsqueda las ha vuelto a encontrar.
    """
    ahora = db.ahora()
    limite = (datetime.fromisoformat(ahora)
              - timedelta(days=DIAS_ENTRE_COMPROBACIONES)).isoformat(timespec="seconds")
    filas = [dict(f) for f in conn.execute(
        """
        SELECT id, url, portal, enlaces_alternativos, caducada FROM ofertas
        WHERE fuente != 'demo' AND estado != 'Descartada'
        AND ((caducada = '' AND comprobada <= ?)
             OR (caducada != '' AND ultima_vez_vista > caducada))
        """, (limite,))]
    with ThreadPoolExecutor(10) as grupo:
        resultados = list(grupo.map(_revisar, filas))

    ahora = db.ahora()
    caducadas = 0
    for fila, cambios in zip(filas, resultados, strict=True):
        if cambios is None:
            continue
        no_existe = cambios["no_existe"]
        caducadas += no_existe and not fila["caducada"]
        conn.execute(
            """
            UPDATE ofertas SET url = ?, portal = ?, enlaces_alternativos = ?, url_final = ?,
                caducada = ?, comprobada = ? WHERE id = ?
            """,
            (cambios["url"], cambios["portal"], cambios["alternativos"], cambios["url_final"],
             ahora if no_existe else "", ahora, fila["id"]))
    conn.commit()
    return caducadas

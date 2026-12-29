"""Conector de Google Empleos a través de SerpApi (motor google_jobs).

Documentación: https://serpapi.com/google-jobs-api
Cada página devuelve hasta 10 ofertas y cuenta como 1 búsqueda del plan.
"""

import base64
import hashlib
import json
import logging
import re
import time
from datetime import date
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit, urlunsplit

import requests

from empleo.fuentes import extensiones
from empleo.fuentes.base import FuenteBloqueada, FuenteError, LimiteDiario
from empleo.modelo import Oferta, Perfil

log = logging.getLogger(__name__)

URL_API = "https://serpapi.com/search.json"

# Agregadores que copian ofertas de otros portales: sus enlaces caducan más a menudo,
# así que solo se usan si no hay otro. Se comparan sin mayúsculas, contra el portal
# que indica Google y contra el dominio del enlace.
AGREGADORES = (
    "jooble", "bebee", "jobijoba", "trabajo.org", "jobleads", "talent.com", "whatjobs",
    "buscojobs", "simplyhired", "empleoo", "jobtoday", "job today", "opcionempleo",
    "careerjet", "adzuna", "jobrapido", "jora", "mitula", "trovit", "neuvoo",
    "buscaycurra", "busca y curra", "jobgether", "mysmartpros", "univision",
)
# Plataformas donde las propias empresas reciben las candidaturas.
PLATAFORMAS = (
    "greenhouse.io", "lever.co", "myworkdayjobs.com", "teamtailor.com", "personio.com",
    "personio.de", "personio.es", "smartrecruiters.com", "ashbyhq.com", "recruitee.com",
    "workable.com", "bamboohr.com", "icims.com", "successfactors.com", "successfactors.eu",
    "jobvite.com", "factorialhr.com", "factorialhr.es", "bizneo.com", "bizneohr.com",
    "breezy.hr", "epreselec.com", "oraclecloud.com", "taleo.net",
)
SIN_RESULTADOS = "hasn't returned any results"


class GoogleEmpleos:
    nombre = "google_empleos"

    def __init__(self, api_key: str, paginas: int = 2, pais: str = "es", idioma: str = "es",
                 session: requests.Session | None = None, timeout: int = 45, reintentos: int = 1,
                 portales_excluidos: list[str] | None = None, limite_diario: int | None = None):
        self.api_key = api_key
        self.paginas = max(1, paginas)
        self.pais = pais
        self.idioma = idioma
        self.session = session or requests.Session()
        self.timeout = timeout
        self.reintentos = reintentos
        self.portales_excluidos = portales_excluidos or []
        self.limite_diario = limite_diario  # peticiones al día; None = sin límite
        self.reservar = None  # función que apunta una petición; False si no caben más hoy
        self.devolver = None  # función que la descuenta si SerpApi la rechaza
        self.avisos: list[str] = []  # fallos parciales que no detienen la búsqueda
        self.progreso = None  # función opcional que recibe un texto por cada consulta
        self.carpeta_respuestas: Path | None = None  # si se indica, guarda la última respuesta

    def buscar(self, perfil: Perfil) -> list[Oferta]:
        """Busca cada palabra clave. Si una consulta falla, se anota y se sigue con la siguiente.

        Solo se lanza error si fallan todas las consultas del perfil o si no se puede seguir.
        """
        ofertas: dict[str, Oferta] = {}
        fallos = []
        for palabra in perfil.palabras_clave:
            consulta = f"{palabra} {perfil.ubicacion}".strip()
            if self.progreso:
                self.progreso(f"Google Empleos: «{consulta}»")
            try:
                for oferta in self._buscar_consulta(consulta, perfil.ubicacion_google):
                    ofertas.setdefault(oferta.id_externo, oferta)
            except FuenteBloqueada:
                raise
            except FuenteError as error:
                log.warning("Consulta «%s» fallida: %s", consulta, error)
                fallos.append(f"«{consulta}»: {error}")
        if fallos and len(fallos) == len(perfil.palabras_clave):
            raise FuenteError(fallos[0])
        self.avisos.extend(fallos)
        return list(ofertas.values())

    def _buscar_consulta(self, consulta: str, ubicacion_google: str = "") -> list[Oferta]:
        ofertas = []
        token = None
        for _ in range(self.paginas):
            params = {"engine": "google_jobs", "q": consulta, "gl": self.pais,
                      "hl": self.idioma, "api_key": self.api_key}
            if ubicacion_google:
                params["location"] = ubicacion_google
            if token:
                params["next_page_token"] = token
            try:
                datos = self._pedir(params)
            except FuenteBloqueada:
                if token:  # las páginas anteriores ya están: se aprovechan
                    break
                raise
            self._guardar_respuesta(consulta, datos)
            hoy = date.today()
            for r in datos.get("jobs_results") or []:
                opciones = r.get("apply_options") or []
                quedan = [o for o in opciones if not es_de_portal(
                    o.get("title") or "", o.get("link") or "", self.portales_excluidos)]
                if opciones and not quedan:
                    continue  # solo está en portales excluidos
                ofertas.append(convertir(r | {"apply_options": quedan}, hoy))
            token = (datos.get("serpapi_pagination") or {}).get("next_page_token")
            if not token:
                break
        return ofertas

    def _guardar_respuesta(self, consulta: str, datos: dict) -> None:
        """Guarda la respuesta en bruto (sin la clave) para poder revisar qué devolvió Google."""
        if not self.carpeta_respuestas:
            return
        self.carpeta_respuestas.mkdir(parents=True, exist_ok=True)
        nombre = "".join(c if c.isalnum() else "_" for c in consulta)[:60] + ".json"
        limpio = {k: v for k, v in datos.items() if k in ("search_parameters", "jobs_results")}
        limpio.get("search_parameters", {}).pop("api_key", None)
        with open(self.carpeta_respuestas / nombre, "w", encoding="utf-8") as f:
            json.dump(limpio, f, ensure_ascii=False, indent=1)

    def _pedir(self, params: dict) -> dict:
        for intento in range(self.reintentos + 1):
            if self.reservar and not self.reservar():
                if intento:
                    raise FuenteError("SerpApi no respondió y hoy no quedan búsquedas "
                                      "para reintentarlo")
                raise LimiteDiario("Límite diario alcanzado")
            inicio = time.monotonic()
            try:
                respuesta = self.session.get(URL_API, params=params, timeout=self.timeout)
                break
            except requests.RequestException as error:
                # No se incluye el error original: su texto lleva la URL con la clave.
                tipo = type(error).__name__
                log.warning("SerpApi «%s»: %s tras %.0f s (intento %d)",
                            params["q"], tipo, time.monotonic() - inicio, intento + 1)
                if intento == self.reintentos:
                    raise FuenteError(f"No se pudo conectar con SerpApi ({tipo})") from None
        log.info("SerpApi «%s»: HTTP %s en %.1f s",
                 params["q"], respuesta.status_code, time.monotonic() - inicio)
        rechazada = respuesta.status_code in (401, 403, 429)  # clave o límite de uso
        if rechazada and self.devolver:
            self.devolver()
        try:
            datos = respuesta.json()
        except ValueError:
            if rechazada:
                raise FuenteBloqueada(f"SerpApi rechazó la búsqueda "
                                      f"(HTTP {respuesta.status_code})") from None
            raise FuenteError(f"SerpApi respondió con un formato inesperado "
                              f"(HTTP {respuesta.status_code})") from None
        mensaje = datos.get("error")
        if rechazada:
            raise FuenteBloqueada(f"SerpApi: {mensaje or f'HTTP {respuesta.status_code}'}")
        if mensaje:
            if SIN_RESULTADOS in mensaje:
                return {}
            raise FuenteError(f"SerpApi: {mensaje}")
        if respuesta.status_code != 200:
            raise FuenteError(f"SerpApi respondió HTTP {respuesta.status_code}")
        return datos


def convertir(r: dict, hoy: date | None = None) -> Oferta:
    extra = extensiones.leer(r, hoy or date.today())
    portal, url, alternativos = elegir_enlaces(r)
    return Oferta(
        fuente=GoogleEmpleos.nombre,
        id_externo=id_estable(r),
        url=url,
        titulo=(r.get("title") or "").strip(),
        empresa=(r.get("company_name") or "").strip(),
        ubicacion=(r.get("location") or "").strip(),
        modalidad=extra["modalidad"],
        salario=extra["salario"],
        fecha_publicacion=extra["fecha_publicacion"],
        dias_publicada=extra["dias_publicada"],
        descripcion=(r.get("description") or "").strip(),
        portal=portal,
        enlaces_alternativos=alternativos,
    )


def id_estable(r: dict) -> str:
    """Identificador que no cambia entre búsquedas.

    El job_id de Google codifica en base64 un JSON con el `htidocid` del anuncio;
    ese htidocid es lo estable. Si no se puede leer, se usa el del enlace de Google
    y, en último caso, una huella de título, empresa y ubicación.
    """
    job_id = r.get("job_id") or ""
    try:
        relleno = "=" * (-len(job_id) % 4)
        datos = json.loads(base64.urlsafe_b64decode(job_id + relleno))
        if datos.get("htidocid"):
            return datos["htidocid"]
    except (ValueError, TypeError):
        pass
    share = r.get("share_link") or ""
    htidocid = parse_qs(urlsplit(share).query).get("htidocid")
    if htidocid:
        return htidocid[0]
    campos = ("title", "company_name", "location")
    huella = "|".join((r.get(k) or "").strip().lower() for k in campos)
    return "h:" + hashlib.sha1(huella.encode()).hexdigest()


def es_de_portal(portal: str, url: str, nombres) -> bool:
    texto = f"{portal} {urlsplit(url).netloc}".lower()
    return any(n.lower() in texto for n in nombres)


def es_agregador(portal: str, url: str) -> bool:
    return es_de_portal(portal, url, AGREGADORES)


def es_web_de_empresa(empresa: str, url: str) -> bool:
    """«Grupo Acme» coincide con acme.es, careers.acme.com y grupo-acme.com."""
    partes = urlsplit(url).netloc.lower().split(":")[0].split(".")
    if len(partes) > 2 and partes[-2] in ("com", "co", "org") and len(partes[-1]) == 2:
        partes.pop()  # acme.com.es, acme.co.uk
    if len(partes) < 2:
        return False
    nombre = partes[-2].replace("-", "")
    palabras = re.findall(r"[a-z0-9]+", extensiones.normalizar(empresa))
    completo = "".join(palabras)
    return bool(completo) and (nombre == completo or len(nombre) >= 4 and nombre in palabras
                               or len(completo) >= 4 and nombre.startswith(completo))


def rango_enlace(empresa: str, portal: str, url: str) -> int:
    """Cuanto menor, más directo: empresa, plataforma de selección, portal y agregador."""
    try:
        if es_agregador(portal, url):
            return 3
        if es_web_de_empresa(empresa, url):
            return 0
        host = urlsplit(url).netloc.lower()
    except ValueError:  # enlace mal escrito
        return 3
    return 1 if any(host == p or host.endswith("." + p) for p in PLATAFORMAS) else 2


def elegir_enlaces(r: dict) -> tuple[str, str, list[str]]:
    """Devuelve (portal, enlace principal, enlaces alternativos).

    El principal es el más directo: la web de la empresa, después las plataformas de
    selección, los portales (LinkedIn, InfoJobs…) y por último los agregadores.
    Sin opciones, el de Google.
    """
    opciones = [(o.get("title") or "", limpiar_url(o["link"]))
                for o in r.get("apply_options") or [] if o.get("link")]
    via = (r.get("via") or "").removeprefix("via ").strip()
    if not opciones:
        return via, r.get("share_link") or "", []
    ordenadas = sorted(opciones, key=lambda o: rango_enlace(r.get("company_name") or "", *o))
    portal, url = ordenadas[0]
    return portal or via, url, [u for _, u in ordenadas[1:4]]


def limpiar_url(url: str) -> str:
    partes = urlsplit(url)
    query = [(k, v) for k, vs in parse_qs(partes.query, keep_blank_values=True).items()
             for v in vs if not k.startswith("utm_")]
    return urlunsplit(partes._replace(query=urlencode(query)))

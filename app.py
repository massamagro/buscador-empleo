"""App local: pulsa «Buscar ofertas» y revisa las ofertas guardadas.

Arranque:  uv run streamlit run app.py
"""

import logging
import re
from pathlib import Path
from urllib.parse import urlsplit

import pandas as pd
import streamlit as st

from empleo import db, historial
from empleo.config import RAIZ, cargar_claves, cargar_config
from empleo.ejecutar import ejecutar_busqueda
from empleo.enlaces import marcar_caducadas
from empleo.fuentes import construir_fuentes
from empleo.fuentes.google_empleos import es_de_portal

NOMBRES_FUENTES = {"google_empleos": "Google Empleos", "demo": "Demostración"}


@st.cache_resource
def configurar_log() -> None:
    """Registro en logs/app.log de lo que hace el paquete `empleo` (una vez por sesión)."""
    Path(RAIZ / "logs").mkdir(exist_ok=True)
    manejador = logging.FileHandler(RAIZ / "logs" / "app.log", encoding="utf-8")
    manejador.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    registro = logging.getLogger("empleo")
    registro.setLevel(logging.INFO)
    registro.addHandler(manejador)


configurar_log()

st.set_page_config(page_title="Buscador de empleo", layout="wide")

config = cargar_config()
claves = cargar_claves()
fuentes, avisos = construir_fuentes(config, claves)


@st.cache_resource(show_spinner="Recuperando el historial…")
def recuperar_historial(ruta_bd: Path, claves: dict) -> None:
    """Con caché para que dos visitas a la vez no lo descarguen dos veces."""
    historial.descargar(ruta_bd, claves)


try:
    recuperar_historial(config.ruta_bd, claves)
except historial.HistorialError as error:
    st.error(f"No se pudo recuperar el historial: {error}. Revisa DATOS_REPO y DATOS_TOKEN "
             "y recarga la página.")
    st.stop()
conn = db.conectar(config.ruta_bd)


def fecha_corta(iso: str | None) -> str:
    return iso.replace("T", " ")[:16] if iso else ""


def literal(texto: str) -> str:
    """Texto ajeno dentro de Markdown: se escapan los símbolos para que se vean tal cual."""
    return re.sub(r"([\\`*_{}\[\]()#+\-.!$~|<>:])", r"\\\1", " ".join(texto.split()))


def dominio(url: str) -> str | None:
    """Dominio de un enlace web, o None si no es http(s) o está mal escrito."""
    try:
        partes = urlsplit(url)
    except ValueError:
        return None
    if partes.scheme not in ("http", "https") or not partes.netloc:
        return None
    return partes.netloc.removeprefix("www.")


def elegir(id_oferta: int | None) -> None:
    """Abre una oferta en el panel. La tabla se vuelve a crear con esa fila marcada."""
    st.session_state["oferta_id"] = id_oferta
    st.session_state["version_tabla"] = st.session_state.get("version_tabla", 0) + 1


def mostrar_oferta(oferta: dict, ids: list[int]) -> None:
    """Panel de lectura: la oferta completa, sus enlaces y los botones para pasar a otra."""
    posicion = ids.index(oferta["id"])
    anterior, siguiente, cuenta = st.columns([2, 2, 1], vertical_alignment="center")
    anterior.button("Anterior", key="anterior", width="stretch", disabled=posicion == 0,
                    on_click=elegir, args=(ids[max(posicion - 1, 0)],))
    siguiente.button("Siguiente", key="siguiente", width="stretch",
                     disabled=posicion == len(ids) - 1,
                     on_click=elegir, args=(ids[min(posicion + 1, len(ids) - 1)],))
    cuenta.caption(f"{posicion + 1} de {len(ids)}")

    st.subheader(literal(oferta["titulo"]), anchor=False)
    datos = [oferta["empresa"], oferta["ubicacion"], oferta["modalidad"], oferta["salario"]]
    st.text(" · ".join(d for d in datos if d))
    if oferta["fecha_publicacion"]:
        st.caption(f"Publicada: {literal(oferta['fecha_publicacion'])}")

    # Los enlaces van antes de la descripción para no tener que bajar hasta el final.
    enlaces = dict.fromkeys([oferta["url"], *oferta["enlaces_alternativos"].split("\n")])
    validos = [(url, dominio(url)) for url in enlaces if dominio(url)]
    with st.container(horizontal=True):
        for i, (url, nombre) in enumerate(validos):
            st.link_button(f"Abrir en {nombre}", url, type="primary" if i == 0 else "secondary")
    if not validos:
        st.caption("Esta oferta no tiene ningún enlace válido.")

    with st.container(height=450):
        st.text(oferta["descripcion"] or "Esta oferta no trae descripción.")


# ---------- Barra lateral: lanzar la búsqueda ----------
with st.sidebar:
    st.header("Búsqueda")
    st.caption("Perfiles: " + (", ".join(p.nombre for p in config.perfiles) or "ninguno"))
    st.caption("Fuentes activas: "
               + (", ".join(NOMBRES_FUENTES.get(f.nombre, f.nombre) for f in fuentes) or "ninguna"))
    for aviso in avisos:
        st.warning(aviso)

    puede_buscar = bool(fuentes and config.perfiles)
    if st.button("Buscar ofertas", type="primary", disabled=not puede_buscar,
                 width="stretch"):
        with st.status("Buscando ofertas…", expanded=True) as estado:
            _, resumen = ejecutar_busqueda(conn, config.perfiles, fuentes, progreso=st.write)
            st.write("Comprobando qué ofertas siguen publicadas…")
            caducadas = marcar_caducadas(conn)
            nuevas = sum(r["nuevas"] for r in resumen.values())
            hay_errores = any(r["error"] for r in resumen.values())
            estado.update(label=f"Búsqueda terminada: {nuevas} ofertas nuevas, "
                                f"{caducadas} caducadas",
                          state="error" if hay_errores else "complete", expanded=False)
        try:
            historial.subir(conn, config.ruta_bd, claves)
        except historial.HistorialError as error:
            st.error(f"Las ofertas nuevas no se han copiado a GitHub: {error}. Se perderán si "
                     "la app se reinicia; vuelve a buscar para reintentarlo.")
        gastadas = sum(getattr(f, "busquedas_hechas", 0) for f in fuentes)
        if gastadas:
            st.session_state["busquedas_serpapi"] = gastadas

    ultima = db.ultima_ejecucion(conn)
    if ultima:
        st.subheader("Última búsqueda")
        st.caption(fecha_corta(ultima["fin"]))
        for nombre, r in ultima["resumen"].items():
            etiqueta = NOMBRES_FUENTES.get(nombre, nombre)
            if r.get("error"):
                st.warning(f"{etiqueta}, consultas con problemas: {r['error']}")
            st.write(f"**{etiqueta}**: {r['encontradas']} encontradas, {r['nuevas']} nuevas, "
                     f"{r['descartadas']} descartadas por tus filtros")
        if "busquedas_serpapi" in st.session_state:
            st.caption(f"Búsquedas de SerpApi gastadas: {st.session_state['busquedas_serpapi']}")

# ---------- Zona principal: ofertas guardadas ----------
st.title("Ofertas de empleo")

ofertas = pd.DataFrame(db.listar_ofertas(conn))
if ofertas.empty:
    st.info("Aún no hay ofertas guardadas. Pulsa «Buscar ofertas» en la barra lateral.")
    st.stop()

id_ultima = ultima["id"] if ultima else None
ofertas["nueva"] = ofertas["ejecucion_alta"] == id_ultima
excluidos = (config.fuentes.get("google_empleos") or {}).get("portales_excluidos") or []
oculta = (ofertas["caducada"] != "") | ofertas["url"].map(
    lambda url: es_de_portal("", url, excluidos))

c1, c2, c3 = st.columns(3)
c1.metric("Nuevas en la última búsqueda", int((ofertas["nueva"] & ~oculta).sum()))
c2.metric("Ofertas guardadas", len(ofertas))
c3.metric("Última búsqueda", fecha_corta(ultima["fin"]) if ultima else "—")

f1, f2, f3 = st.columns([1, 2, 2])
solo_nuevas = f1.checkbox("Solo nuevas", value=False)
mostrar_ocultas = f1.checkbox(
    f"Mostrar ocultas ({int(oculta.sum())})", value=False,
    help="Ofertas que ya no existen en su portal o que están en un portal excluido.")
portales = sorted(p for p in ofertas["portal"].unique() if p)
elegidos = f2.multiselect("Portal", portales)
texto = f3.text_input("Buscar en título o empresa")

vista = ofertas if mostrar_ocultas else ofertas[~oculta]
if solo_nuevas:
    vista = vista[vista["nueva"]]
if elegidos:
    vista = vista[vista["portal"].isin(elegidos)]
if texto:
    patron = texto.lower()
    vista = vista[(vista["titulo"] + " " + vista["empresa"]).str.lower().str.contains(
        patron, regex=False)]

def primera_alternativa(texto: str) -> str | None:
    return texto.split("\n")[0] if texto else None


vista = vista.assign(
    encontrada=vista["primera_vez_vista"].map(fecha_corta),
    alternativa=vista["enlaces_alternativos"].map(primera_alternativa),
    modalidad=vista["modalidad"].replace("", "No indicada"),
)
ids = [int(i) for i in vista["id"]]
if st.session_state.get("ids_vista") != ids:  # otros filtros u ofertas: cambian las filas
    st.session_state["ids_vista"] = ids
    actual = st.session_state.get("oferta_id")
    elegir(actual if actual in ids else None)
elegida = st.session_state["oferta_id"]
clave_tabla = f"tabla-{st.session_state['version_tabla']}"


def al_marcar_fila() -> None:
    """Guarda el id de la oferta, no el número de fila, que cambia con los filtros."""
    filas = st.session_state[clave_tabla]["selection"]["rows"]
    st.session_state["oferta_id"] = ids[filas[0]] if filas else None


zona_tabla, zona_oferta = st.columns([3, 2])
with zona_tabla:
    st.dataframe(
        vista[["nueva", "titulo", "empresa", "ubicacion", "modalidad", "salario", "portal",
               "fecha_publicacion", "encontrada", "url", "alternativa"]],
        hide_index=True,
        width="stretch",
        height=600,
        key=clave_tabla,
        on_select=al_marcar_fila,
        selection_mode="single-row",
        selection_default={"selection": {"rows": [ids.index(elegida)] if elegida else []}},
        column_config={
            "nueva": st.column_config.CheckboxColumn("Nueva", width="small"),
            "titulo": st.column_config.TextColumn("Puesto", width="medium"),
            "empresa": "Empresa",
            "ubicacion": "Ubicación",
            "modalidad": "Modalidad",
            "portal": "Portal",
            "salario": "Salario",
            "fecha_publicacion": st.column_config.TextColumn(
                "Publicada", help="Fecha aproximada: Google indica «hace N días»."),
            "encontrada": "Encontrada",
            "url": st.column_config.LinkColumn("Oferta", display_text="Abrir"),
            "alternativa": st.column_config.LinkColumn(
                "Otro enlace", display_text="Abrir",
                help="Otro portal con la misma oferta, por si el principal ya no está disponible."),
        },
    )
    st.caption(f"{len(vista)} de {len(ofertas)} ofertas")
with zona_oferta:
    if elegida:
        mostrar_oferta(ofertas[ofertas["id"] == elegida].iloc[0].to_dict(), ids)
    elif ids:
        st.info("Marca la casilla de una fila para leer aquí la oferta.")

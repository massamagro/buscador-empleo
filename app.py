"""App local: pulsa «Buscar ofertas» y revisa las ofertas guardadas.

El aspecto está en .streamlit/config.toml (tema) y en interfaz/ (estilos y piezas propias).

Arranque:  uv run streamlit run app.py
"""

import logging
import re
import time
from contextlib import closing
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

import pandas as pd
import streamlit as st

from empleo import db, historial
from empleo.config import RAIZ, cargar_claves, cargar_config
from empleo.duplicados import agrupar
from empleo.ejecutar import quedan_busquedas
from empleo.fuentes import construir_fuentes
from empleo.fuentes.google_empleos import es_de_portal
from empleo.segundo_plano import Buscador

NOMBRES_FUENTES = {"google_empleos": "Google Empleos", "demo": "Demostración"}
PENDIENTES = ("Sin revisar", "Interesa")
GRUPOS = {"Pendientes": "Pendientes", "Interesa": "Me interesan", "Aplicada": "Aplicadas",
          "Descartada": "Descartadas", "Todas": "Todas"}
BOTONES_ESTADO = {"Interesa": "Me interesa", "Aplicada": "Aplicada", "Descartada": "Descartar"}
ESTADO_VISIBLE = {"Interesa": "Me interesa", "Aplicada": "Aplicada", "Descartada": "Descartada"}
ATAJOS = {"Interesa": "I", "Aplicada": "A", "Descartada": "D"}
MENSAJES = {"Sin revisar": "La oferta vuelve a estar sin revisar",
            "Interesa": "Oferta guardada en «Me interesan»",
            "Aplicada": "Oferta guardada en «Aplicadas»",
            "Descartada": "Oferta descartada"}
FILTROS = {"solo_nuevas": False, "mostrar_ocultas": False, "sin_revisar": False,
           "portales": [], "texto": ""}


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
st.html(RAIZ / "interfaz" / "estilo.css")
with st.container(key="ben"):  # siempre a la vista, abajo a la derecha
    st.image(RAIZ / "interfaz" / "ben.gif", width="stretch")


def componente(nombre: str, html: str):
    """Pieza propia de la pantalla: su estilo y su código están en interfaz/."""
    css, js = ((RAIZ / "interfaz" / f"{nombre}.{tipo}").read_text(encoding="utf-8")
               for tipo in ("css", "js"))
    return st.components.v2.component(nombre, html=html, css=css, js=js)


lista_ofertas = componente("lista", "<ul></ul>")
pestanas_estado = componente("estados", '<nav aria-label="Ofertas por estado"></nav>')

config = cargar_config()
claves = cargar_claves()
fuentes, avisos = construir_fuentes(config, claves)


@st.cache_resource(show_spinner="Recuperando el historial…")
def recuperar_historial(ruta_bd: Path, claves: dict) -> None:
    """Con caché para que dos visitas a la vez no lo descarguen dos veces."""
    historial.descargar(ruta_bd, claves)


def literal(texto: str) -> str:
    """Texto ajeno dentro de Markdown: se escapan los símbolos para que se vean tal cual."""
    return re.sub(r"([\\`*_{}\[\]()#+\-.!$~|<>:])", r"\\\1", " ".join(texto.split()))


try:
    recuperar_historial(config.ruta_bd, claves)
except historial.HistorialError as error:
    st.title("No se han podido recuperar tus ofertas", anchor=False)
    st.error(f"{literal(str(error))}. Revisa DATOS_REPO y DATOS_TOKEN y vuelve a intentarlo. "
             "Tus datos siguen guardados en GitHub.")
    st.button("Reintentar", key="reintentar", type="primary")
    st.stop()
conn = db.conectar(config.ruta_bd)


@st.cache_resource
def crear_buscador(ruta_bd: Path, claves: dict) -> Buscador:
    """El mismo para todas las pestañas."""
    return Buscador(ruta_bd, claves)


buscador = crear_buscador(config.ruta_bd, claves)


def hace(fecha: str) -> str:
    """«2026-12-27» → «hace 2 días». Lo que no es una fecha se deja como está."""
    try:
        dia = date.fromisoformat(fecha[:10])
    except ValueError:
        return fecha
    dias = (date.fromisoformat(db.ahora()[:10]) - dia).days
    if dias < 0 or dias > 30:
        return dia.strftime("%d/%m/%Y")
    return {0: "hoy", 1: "ayer"}.get(dias, f"hace {dias} días")


def momento(iso: str) -> str:
    """«2026-12-27T09:12:00» → «hace 2 días a las 9:12»."""
    return f"{hace(iso)} a las {int(iso[11:13])}:{iso[14:16]}"


def cuantas(n: int, una: str, varias: str) -> str:
    return f"{n} {una if n == 1 else varias}"


def inicial_mayuscula(texto: str) -> str:
    return texto[:1].upper() + texto[1:]


def lugar(oferta: dict) -> str:
    return ", ".join(d for d in (oferta["ubicacion"], oferta["modalidad"].lower()) if d)


def dominio(url: str) -> str | None:
    """Dominio de un enlace web, o None si no es http(s) o está mal escrito."""
    try:
        partes = urlsplit(url)
    except ValueError:
        return None
    if partes.scheme not in ("http", "https") or not partes.netloc:
        return None
    return partes.netloc.removeprefix("www.")


def elegir(id_oferta: int | None, respaldo: int | None = None) -> None:
    """Abre una oferta. `respaldo` es la que se abre si esa ya no está en la lista."""
    st.session_state["oferta_id"] = id_oferta
    st.session_state["respaldo_id"] = respaldo
    st.session_state["abierta_id"] = None


def pasar_a(id_oferta: int) -> None:
    """Abre otra oferta a petición tuya. El aviso de «Deshacer» ya no hace falta."""
    cerrar_aviso()
    elegir(id_oferta)


def marcar(ids_oferta: list[int], estado: str, siguiente: int, respaldo: int) -> None:
    """Guarda el estado, también en las repetidas, y abre la oferta siguiente.

    Los botones se atienden en otro hilo, y SQLite no deja compartir la conexión: se abre otra.
    """
    with closing(db.conectar(config.ruta_bd)) as conexion:
        antes = db.leer_estados(conexion, ids_oferta)
        for id_oferta in ids_oferta:
            db.cambiar_estado(conexion, id_oferta, estado)
    st.session_state["sin_subir"] = time.monotonic()
    st.session_state["deshacer"] = {"antes": antes, "mensaje": MENSAJES[estado]}
    elegir(siguiente, respaldo)


def deshacer() -> None:
    """Devuelve a cada repetida el estado y la fecha que tenía, y vuelve a abrir la oferta."""
    antes = st.session_state.pop("deshacer")["antes"]
    with closing(db.conectar(config.ruta_bd)) as conexion:
        for id_oferta, estado, fecha in antes:
            db.cambiar_estado(conexion, id_oferta, estado, fecha)
    st.session_state["sin_subir"] = time.monotonic()
    elegir(antes[0][0])


def cerrar_aviso() -> None:
    st.session_state.pop("deshacer", None)


def abrir_enlace(id_oferta: int) -> None:
    """El enlace se abre en otra pestaña; aquí se pregunta si has enviado la solicitud."""
    st.session_state["abierta_id"] = id_oferta


def olvidar_abierta() -> None:
    st.session_state["abierta_id"] = None


def quitar_filtros() -> None:
    st.session_state.update(FILTROS)


def anotar(ids_oferta: list[int], clave: str) -> None:
    with closing(db.conectar(config.ruta_bd)) as conexion:
        for id_oferta in ids_oferta:
            db.guardar_notas(conexion, id_oferta, st.session_state[clave])
    st.session_state["sin_subir"] = time.monotonic()


def mostrar_oferta(oferta: dict, ids: list[int]) -> None:
    """Panel de lectura: arriba, qué es y qué hacer con ella; debajo, la descripción completa."""
    posicion = ids.index(oferta["id"])
    id_anterior, id_siguiente = ids[max(posicion - 1, 0)], ids[min(posicion + 1, len(ids) - 1)]
    validos = [(url, dominio(url)) for url in oferta["enlaces"] if dominio(url)]

    with st.container(key="cabecera", gap="small"):
        with st.container(key="paso", horizontal=True, vertical_alignment="center"):
            st.caption(f"Oferta {posicion + 1} de {len(ids)}", width="stretch")
            st.button("Anterior", key="anterior", type="tertiary", shortcut="Left",
                      disabled=posicion == 0, on_click=pasar_a, args=(id_anterior,))
            st.button("Siguiente", key="siguiente", type="tertiary", shortcut="Right",
                      disabled=posicion == len(ids) - 1, on_click=pasar_a, args=(id_siguiente,))

        with st.container(key="resumen", gap=None):
            st.subheader(literal(oferta["titulo"]), anchor=False)
            st.text(" · ".join(d for d in (oferta["empresa"], lugar(oferta)) if d))
            detalles = [oferta["salario"] or "Salario no indicado"]
            if oferta["fecha_publicacion"]:
                detalles.append(f"Publicada {hace(oferta['fecha_publicacion'])}")
            if oferta["caducada"]:
                detalles.append("El enlace principal ya no existe")
            st.caption(literal(" · ".join(detalles)))

        # El estado actual sale resaltado. Al marcar una oferta se pasa a la siguiente.
        with st.container(key="acciones", horizontal=True, vertical_alignment="center"):
            if validos:
                url, nombre = validos[0]
                st.link_button(f"Aplicar en {nombre}", url, type="primary", shortcut="O",
                               on_click=abrir_enlace, args=(oferta["id"],))
            for estado, etiqueta in BOTONES_ESTADO.items():
                actual = oferta["estado"] == estado
                st.button(etiqueta, key=f"marcar-{estado}", disabled=actual,
                          icon=":material/check:" if actual else None,
                          shortcut=ATAJOS[estado], on_click=marcar,
                          args=(oferta["ids"], estado, id_siguiente, id_anterior))
            if oferta["estado"] != "Sin revisar":
                st.button("Volver a sin revisar", key="marcar-Sin revisar", type="tertiary",
                          on_click=marcar,
                          args=(oferta["ids"], "Sin revisar", id_siguiente, id_anterior))
        if not validos:
            st.caption("Esta oferta no tiene ningún enlace válido.")

        if st.session_state["abierta_id"] == oferta["id"] and oferta["estado"] != "Aplicada":
            with st.container(key="pregunta", horizontal=True, vertical_alignment="center"):
                st.markdown("Oferta abierta en otra pestaña. ¿Has enviado la solicitud?",
                            width="content")
                st.button("Sí, marcar como aplicada", key="si-aplicada", on_click=marcar,
                          args=(oferta["ids"], "Aplicada", id_siguiente, id_anterior))
                st.button("Todavía no", key="no-aplicada", type="tertiary",
                          on_click=olvidar_abierta)

    with st.container(key="cuerpo", height=500, border=False):
        with st.container(key="columnas", horizontal=True, gap="large"):
            with st.container(key="descripcion"):
                st.text(oferta["descripcion"] or "Esta oferta no trae descripción.")
            with st.container(key="lado"):
                clave_notas = f"notas-{oferta['id']}"
                st.session_state.setdefault(clave_notas, oferta["notas"])
                st.text_area("Tus notas", key=clave_notas, height=120, on_change=anotar,
                             args=(oferta["ids"], clave_notas),
                             placeholder="Contacto, dudas, próxima llamada…")
                st.caption("Se guardan solas al salir del cuadro.")
                if len(validos) > 1:
                    with st.container(key="otros", gap=None):
                        st.caption("Publicada también en")
                        for i, (url, nombre) in enumerate(validos[1:]):
                            st.link_button(nombre, url, key=f"otro-{i}", type="tertiary",
                                           on_click=abrir_enlace, args=(oferta["id"],))
                with st.container(key="fechas", gap=None):
                    if len(oferta["ids"]) > 1:
                        st.caption(f"Se ha publicado {len(oferta['ids'])} veces.")
                    st.caption(f"Encontrada {hace(oferta['primera_vez_vista'])}.")
                    if oferta["fecha_estado"]:
                        st.caption(f"{ESTADO_VISIBLE[oferta['estado']]} desde "
                                   f"{hace(oferta['fecha_estado'])}.")


# ---------- Búsqueda: botón, detalles y avisos ----------
def puede_buscar(conexion) -> bool:
    return bool(config.perfiles) and any(quedan_busquedas(conexion, f) for f in fuentes)


def buscar() -> None:
    """El botón puede seguir activo en otra pestaña: se vuelve a mirar si quedan búsquedas."""
    with closing(db.conectar(config.ruta_bd)) as conexion:
        if puede_buscar(conexion) and buscador.lanzar(config.perfiles, fuentes):
            cerrar_aviso()


def guardar_en_github() -> None:
    try:
        with st.spinner("Guardando en GitHub…"):
            buscador.subir(conn)
    except historial.HistorialError:
        pass  # sale en la franja de avisos
    else:
        st.session_state["mensaje"] = "Estados y notas guardados en GitHub"
    st.rerun()


def descartar_franja(clave: str) -> None:
    st.session_state["franjas_vistas"] = st.session_state.get("franjas_vistas", set()) | {clave}


def franja(clave: str, texto: str, guardar: bool = False, cerrar: bool = False) -> None:
    """Problema que conviene ver, debajo de la barra superior."""
    if clave in st.session_state.get("franjas_vistas", set()):
        return
    with st.container(key=f"franja-{clave}", horizontal=True, vertical_alignment="center"):
        st.warning(literal(texto))
        if guardar and st.button("Guardar ahora", key="guardar-ahora", disabled=estaba_activa):
            guardar_en_github()
        if cerrar:
            st.button("Cerrar", key=f"cerrar-{clave}", type="tertiary",
                      on_click=descartar_franja, args=(clave,))


def mostrar_franjas() -> None:
    for i, texto_aviso in enumerate(avisos):
        franja(f"config-{i}", texto_aviso)
    if not config.perfiles:
        franja("perfiles", "No hay ningún perfil de búsqueda. Añade uno en config.yaml.")
    if not fuentes and not avisos:
        franja("fuentes", "No hay ninguna fuente activa. Actívala en config.yaml.")
    if buscador.fallo:
        franja(f"fallo-{buscador.terminadas}", cerrar=True,
               texto=f"La búsqueda se ha interrumpido: {buscador.fallo}. "
                     "Lo que había encontrado está guardado.")
    for nombre, r in (ultima["resumen"] if ultima else {}).items():
        if r.get("error"):
            franja(f"error-{ultima['id']}-{nombre}", cerrar=True,
                   texto=f"Algunas consultas de {NOMBRES_FUENTES.get(nombre, nombre)} "
                         f"han fallado: {r['error']}")
    if claves["DATOS_REPO"]:  # solo en la nube: en local ya está todo en el disco
        if buscador.error_subida:
            franja("github", f"No se ha podido guardar en GitHub: {buscador.error_subida}. "
                   "Lo nuevo se perderá si la app se reinicia.", guardar=True)
        elif st.session_state.get("sin_subir"):
            franja("github", "Tienes cambios sin guardar en GitHub. Se perderán si la app "
                   "se reinicia.", guardar=True)


def mostrar_gasto() -> None:
    for fuente in fuentes:
        if getattr(fuente, "limite_diario", None) is not None:
            usadas = db.peticiones_hoy(conn, fuente.nombre)
            st.text(f"Búsquedas de Google usadas hoy: {usadas} de {fuente.limite_diario}")
    if agotadas:
        st.info("Has usado las búsquedas de hoy. Podrás volver a buscar mañana, "
                "a partir de las 00:00 (hora de España).")


def mostrar_detalles() -> None:
    """Lo que se consulta de vez en cuando: resultado, gasto y configuración."""
    if ultima:
        st.markdown(f"**Última búsqueda, {momento(ultima['fin'])}**")
        for nombre, r in ultima["resumen"].items():
            st.text(f"{NOMBRES_FUENTES.get(nombre, nombre)}: "
                    f"{cuantas(r['encontradas'], 'encontrada', 'encontradas')}, "
                    f"{cuantas(r['nuevas'], 'nueva', 'nuevas')}, "
                    f"{cuantas(r['descartadas'], 'descartada', 'descartadas')} por tus filtros")
    mostrar_gasto()
    st.caption(f"Ofertas guardadas: {len(guardadas)}, contando las repetidas")
    st.caption(literal("Perfiles: " + (", ".join(p.nombre for p in config.perfiles)
                                       or "ninguno")))
    st.caption("Fuentes activas: " + (", ".join(
        NOMBRES_FUENTES.get(f.nombre, f.nombre) for f in fuentes) or "ninguna"))
    if claves["DATOS_REPO"] and st.button("Guardar estados y notas en GitHub",
                                          key="guardar", disabled=estaba_activa):
        guardar_en_github()


def boton_buscar(tipo: str) -> None:
    st.button("Buscando…" if estaba_activa else "Buscar ofertas", key="buscar", type=tipo,
              icon="spinner" if estaba_activa else None, on_click=buscar,
              disabled=estaba_activa or not puede_buscar(conn))


estaba_activa = buscador.activa  # se mira una sola vez: puede acabar mientras se pinta


@st.fragment(run_every=1 if estaba_activa else None)
def progreso_busqueda() -> None:
    """Mientras busca, se actualiza solo este texto. Al terminar, toda la página."""
    if buscador.activa:
        st.caption(literal(buscador.progreso or "Empezando la búsqueda"))
    elif estaba_activa:
        st.rerun()


ultima = db.ultima_ejecucion(conn)
guardadas = db.listar_ofertas(conn)
agotadas = any(not quedan_busquedas(conn, f) for f in fuentes)

subida = buscador.subida_desde
if subida is not None and (st.session_state.get("sin_subir") or subida) <= subida:
    st.session_state["sin_subir"] = None
if st.session_state.setdefault("terminadas", buscador.terminadas) != buscador.terminadas:
    st.session_state["terminadas"] = buscador.terminadas
    con_problemas = (buscador.fallo or buscador.error_subida
                     or any(r["error"] for r in (ultima["resumen"] if ultima else {}).values()))
    if not con_problemas:  # si los hay, los cuentan las franjas de aviso
        texto_fin = ("Búsqueda terminada: "
                     + cuantas(buscador.nuevas, "oferta nueva", "ofertas nuevas"))
        if buscador.caducadas:
            texto_fin += ", " + cuantas(buscador.caducadas, "ya no está publicada",
                                        "ya no están publicadas")
        st.session_state["mensaje"] = texto_fin
if st.session_state.get("mensaje"):
    st.toast(st.session_state.pop("mensaje"), icon=":material/check:")

# ---------- Primer uso: todavía no hay ofertas ----------
if not guardadas:
    with st.container(key="barra", horizontal=True, vertical_alignment="center"):
        st.title("Buscador de empleo", anchor=False, width="content")
    mostrar_franjas()
    with st.container(key="inicio"):
        st.subheader("Aún no hay ofertas guardadas", anchor=False)
        if ultima:
            encontradas = sum(r["encontradas"] for r in ultima["resumen"].values())
            st.text(f"La última búsqueda, {momento(ultima['fin'])}, "
                    + (f"encontró {cuantas(encontradas, 'oferta', 'ofertas')}, pero ninguna "
                       "encaja con los filtros de config.yaml." if encontradas
                       else "no encontró ninguna oferta."))
        elif not puede_buscar(conn) and not estaba_activa:
            st.text("Antes de buscar hay que terminar la configuración: mira el aviso de arriba.")
        else:
            st.text("Pulsa «Buscar ofertas» para traer las primeras. Se quedan "
                    "guardadas aquí.")
        boton_buscar("primary")
        progreso_busqueda()
        mostrar_gasto()
    st.stop()

# ---------- Zona principal: ofertas guardadas ----------
id_ultima = ultima["id"] if ultima else None
excluidos = (config.fuentes.get("google_empleos") or {}).get("portales_excluidos") or []
for guardada in guardadas:
    guardada["oculta"] = bool(guardada["caducada"]) or es_de_portal(
        "", guardada["url"], excluidos)
ofertas = pd.DataFrame(agrupar(guardadas))
ofertas["nueva"] = ofertas["ejecucion_alta"] == id_ultima
oculta = ofertas["oculta"]
oculta &= ofertas["estado"] != "Aplicada"  # lo que has solicitado no desaparece

for clave, valor in FILTROS.items():
    st.session_state.setdefault(clave, valor)
visibles = ofertas if st.session_state["mostrar_ocultas"] else ofertas[~oculta]


def del_grupo(tabla: pd.DataFrame, grupo: str) -> pd.DataFrame:
    if grupo == "Todas":
        return tabla
    return tabla[tabla["estado"].isin(PENDIENTES if grupo == "Pendientes" else (grupo,))]


def al_cambiar_grupo() -> None:
    cerrar_aviso()
    st.session_state["grupo"] = st.session_state["estados"].elegido
    elegir(None)


grupo = st.session_state.setdefault("grupo", "Pendientes")
with st.container(key="barra", horizontal=True, vertical_alignment="center", gap="medium"):
    st.title("Buscador de empleo", anchor=False, width="content")
    pestanas_estado(key="estados", on_elegido_change=al_cambiar_grupo, width="content", data={
        "actual": grupo,
        "grupos": [{"id": g, "nombre": nombre, "total": len(del_grupo(visibles, g))}
                   for g, nombre in GRUPOS.items()]})
    with st.container(key="busqueda", horizontal=True, vertical_alignment="center",
                      horizontal_alignment="right"):
        if estaba_activa:
            progreso_busqueda()
        else:
            with st.popover("Búsquedas de hoy agotadas" if agotadas
                            else f"Última búsqueda {momento(ultima['fin'])}" if ultima
                            else "Detalles", type="tertiary", key="detalles"):
                mostrar_detalles()
        boton_buscar("secondary")
mostrar_franjas()

zona_lista, zona_oferta = st.columns([2, 5], gap=None)
with zona_lista, st.container(key="filtros", horizontal=True, vertical_alignment="center"):
    texto = st.text_input("Buscar en título o empresa", key="texto", placeholder="Puesto o empresa",
                          label_visibility="collapsed")
    puestos = sum(st.session_state[c] != v for c, v in FILTROS.items() if c != "texto")
    with st.popover(f"Filtros ({puestos})" if puestos else "Filtros", key="panel-filtros"):
        nuevas = int((ofertas["nueva"] & ~oculta).sum())
        solo_nuevas = st.checkbox(f"Solo nuevas ({nuevas})", key="solo_nuevas",
                                  help="Las que trajo la última búsqueda.")
        st.checkbox(f"Mostrar ocultas ({int(oculta.sum())})", key="mostrar_ocultas",
                    help="Ofertas que ya no existen en su portal o de un portal excluido.")
        sin_revisar = st.checkbox("Solo sin revisar", key="sin_revisar")
        portales = sorted(p for p in ofertas["portal"].unique() if p)
        elegidos = st.multiselect("Portal", portales, key="portales", placeholder="Todos")

vista = del_grupo(visibles, grupo)
if solo_nuevas:
    vista = vista[vista["nueva"]]
if sin_revisar:
    vista = vista[vista["estado"] == "Sin revisar"]
if elegidos:
    vista = vista[vista["portal"].isin(elegidos)]
if texto:
    vista = vista[(vista["titulo"] + " " + vista["empresa"]).str.lower().str.contains(
        texto.lower(), regex=False)]

ids = [int(i) for i in vista["id"]]
elegida = st.session_state.get("oferta_id")
if elegida not in ids:  # al empezar, al cambiar los filtros o si ya no es de este grupo
    respaldo = st.session_state.get("respaldo_id")
    elegida = respaldo if respaldo in ids else (ids[0] if ids else None)
    elegir(elegida)


def marca(oferta: dict) -> str:
    """Lo único que se destaca de cada fila de la lista."""
    if oferta["oculta"] and oferta["estado"] != "Aplicada":
        return "Oculta"
    if oferta["estado"] == "Sin revisar":
        return "Nueva" if oferta["nueva"] else ""
    return ESTADO_VISIBLE[oferta["estado"]] if grupo in ("Pendientes", "Todas") else ""


def al_elegir() -> None:
    pasar_a(st.session_state["lista"].elegida)


with zona_lista:
    hay_filtros = any(st.session_state[clave] != valor for clave, valor in FILTROS.items())
    if hay_filtros:
        with st.container(key="filtrado", horizontal=True, vertical_alignment="center"):
            st.caption(f"Ofertas con estos filtros: {len(ids)}", width="stretch")
            st.button("Quitar filtros", type="tertiary", on_click=quitar_filtros)
    with st.container(key="ofertas", height=600, border=False):
        filas = [{"id": int(o["id"]), "titulo": o["titulo"], "empresa": o["empresa"],
                  "lugar": lugar(o), "marca": marca(o),
                  "fecha": inicial_mayuscula(hace(o["fecha_publicacion"]))}
                 for o in vista.to_dict("records")]
        if filas:
            lista_ofertas(key="lista", data={"filas": filas, "elegida": elegida},
                          on_elegida_change=al_elegir)
with zona_oferta, st.container(key="lector", gap=None):
    if elegida:
        mostrar_oferta(ofertas[ofertas["id"] == elegida].iloc[0].to_dict(), ids)
    else:
        with st.container(key="vacio"):
            st.subheader("No hay ofertas aquí", anchor=False)
            if hay_filtros:
                st.text("Ninguna coincide con los filtros. Puedes quitarlos encima de la lista.")
            elif grupo == "Pendientes":
                st.text("No te queda ninguna oferta pendiente.")
            else:
                st.text("Cuando marques ofertas con este estado, las verás en esta lista.")

if "deshacer" in st.session_state:
    with st.container(key="aviso", horizontal=True, vertical_alignment="center"):
        st.markdown(st.session_state["deshacer"]["mensaje"], width="content")
        st.button("Deshacer", key="deshacer-estado", type="tertiary", shortcut="Z",
                  on_click=deshacer)
        st.button("Cerrar", key="cerrar-aviso", type="tertiary", on_click=cerrar_aviso)

# Buscador de empleo

Herramienta personal que, al pulsar **Buscar ofertas**, consulta las fuentes configuradas, guarda cada oferta una sola vez en una base de datos local y la muestra con su enlace. Las búsquedas siguientes solo añaden lo nuevo: nunca sobrescriben lo ya guardado.

**Versión 0.1.1 (Fase 1 del plan):** fuente Google Empleos (vía SerpApi), base de datos SQLite, tabla con las ofertas nuevas marcadas y filtros por perfil (ubicaciones permitidas, solo remoto y restricciones de país).

## Instalación en macOS (una sola vez)

1. Abre la app **Terminal**.
2. Instala `uv`, que se encarga de Python y de las dependencias:

   ```bash
   curl -LsSf https://astral.sh/uv/install.sh | sh
   ```

   Cierra y vuelve a abrir Terminal.
3. Entra en la carpeta del proyecto (arrástrala a la ventana de Terminal después de escribir `cd `):

   ```bash
   cd ~/Documents/buscador-empleo
   uv sync
   ```

## Configuración

1. Crea una cuenta gratuita en [SerpApi](https://serpapi.com/users/sign_up) (250 búsquedas al mes) y copia tu clave.
2. Crea un fichero `.env` en la carpeta del proyecto:

   ```bash
   touch .env
   open -e .env
   ```

   Escribe esta línea con tu clave y guarda:

   ```text
   SERPAPI_KEY=tu_clave
   ```

3. Revisa `config.yaml`: ya trae tus dos perfiles (Valencia presencial o híbrido, y remoto contratable desde España). Cada palabra clave × perfil × página gasta 1 búsqueda de SerpApi.

La app gasta como máximo 8 búsquedas al día (`limite_diario`), para que las 250 del plan gratuito duren todo el mes. Con 10 palabras y 2 perfiles, cada combinación se repite cada 2 o 3 días, empezando por las que llevan más tiempo sin buscarse. Los reintentos cuentan. El límite se guarda en la base de datos: si usas la misma clave en otra copia de la app, cada una lleva su propia cuenta.

¿Quieres probar sin gastar búsquedas? En `config.yaml` pon `demo: activa: true` y `google_empleos: activa: false`.

## Uso

```bash
uv run streamlit run app.py
```

Se abre el navegador. Pulsa **Buscar ofertas**, arriba a la derecha. Puedes seguir leyendo mientras busca. En **Última búsqueda** están el resultado y las búsquedas gastadas hoy. Para cerrar, vuelve a Terminal y pulsa `Ctrl + C`.

Pulsa una oferta de la lista para leerla completa al lado. **Aplicar en…** abre su mejor enlace en otra pestaña y, al volver, te pregunta si has enviado la solicitud.

Marca cada oferta como **Me interesa**, **Aplicada** o **Descartar** y añade notas; se guardan solas. Al marcarla, la app pasa a la siguiente, y con **Deshacer** vuelve atrás. Las pestañas de arriba separan las ofertas por estado: **Pendientes** son las que están sin revisar y las que te interesan. Las aplicadas siguen visibles aunque el enlace caduque.

Atajos de teclado:

| Tecla | Acción |
|---|---|
| ← → | Oferta anterior o siguiente (dentro de la lista, también ↑ ↓) |
| O | Abrir el enlace para aplicar |
| I, A, D | Me interesa, Aplicada, Descartar |
| Z | Deshacer |

Cuando una versión nueva necesita cambiar la estructura de la base de datos, la app guarda antes una copia en `datos/copias/`.

Cada oferta abre el enlace más directo que haya: la web de la empresa, una plataforma de selección, un portal o, si no queda otra, un agregador.

Si la misma oferta (puesto, empresa y ubicación) aparece varias veces en 60 días, sale en una sola fila con todos sus enlaces. En la base de datos se conservan todas, y el estado y las notas se guardan en cada una.

Al terminar cada búsqueda, la app comprueba los enlaces (cada oferta, cada 3 días) y oculta las que ya no existen (el portal responde 404 o 410), salvo que otro de sus enlaces siga funcionando. No se borran: marca **Mostrar ocultas** en **Filtros** para verlas. Algunos portales (Jooble, BeBee, Indeed…) no permiten comprobarlo y sus ofertas se siguen mostrando. Para ignorar un portal entero, añádelo a `portales_excluidos` en `config.yaml`.

Las ofertas se guardan en `datos/empleo.db`. No borres esa carpeta si quieres conservar el historial.

## Publicar en Streamlit Community Cloud

El disco de Streamlit Cloud no es permanente, así que la app guarda una copia de `empleo.db` en un repositorio privado de GitHub: la descarga al arrancar y la actualiza tras cada búsqueda.

1. Crea un repositorio **privado** (por ejemplo `buscador-empleo-datos`) y sube a su raíz tu `datos/empleo.db`.
2. En GitHub, crea un [token de acceso detallado](https://github.com/settings/personal-access-tokens/new) solo para ese repositorio, con el permiso **Contents: Read and write**.
3. En [share.streamlit.io](https://share.streamlit.io), pulsa **Create app** y elige este repositorio, la rama `main` y el fichero `app.py`. En **Advanced settings** elige Python 3.13 y pega en **Secrets**:

   ```toml
   SERPAPI_KEY = "tu clave de SerpApi"
   DATOS_REPO = "tu_usuario/buscador-empleo-datos"
   DATOS_TOKEN = "el token del paso 2"
   ```

   Los estados y las notas se suben con cada búsqueda o al pulsar **Guardar ahora** en el aviso que sale cuando hay cambios sin guardar. Hazlo antes de cerrar la app.

4. En cuanto se publique, abre **Share** y limita la app a tu email. Si no, cualquiera con el enlace puede gastar tus búsquedas.

Usa la app desde un solo sitio: tu copia local y la de Streamlit Cloud no se sincronizan entre sí.

## Comprobación de la Fase 1

- [ ] La app arranca y no muestra avisos de clave.
- [ ] La primera búsqueda trae ofertas y todas aparecen como **Nueva**.
- [ ] El botón **Aplicar en…** de cada oferta abre la oferta en su portal.
- [ ] Una segunda búsqueda seguida no duplica ninguna oferta; solo las que no estaban salen como **Nueva**.

## Para desarrollo

```bash
uv run pytest      # pruebas, sin red
uv run ruff check  # estilo
```

Estructura:

```text
app.py                     interfaz Streamlit
config.yaml                perfiles y fuentes
.streamlit/config.toml     colores, letra y tamaños
interfaz/                  estilos, lista de ofertas y pestañas
static/                    tipografía Nunito Sans (licencia OFL)
empleo/ejecutar.py         orquestador de una búsqueda
empleo/segundo_plano.py    hace la búsqueda sin parar la pantalla
empleo/db.py               SQLite y regla de no sobrescritura
empleo/enlaces.py          detecta las ofertas que ya no existen y adónde llevan los enlaces
empleo/duplicados.py       junta las ofertas repetidas en pantalla
empleo/historial.py        copia de la base de datos en GitHub (solo en la nube)
empleo/fuentes/            un fichero por fuente
tests/                     pruebas con respuestas grabadas
```

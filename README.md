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
2. Copia `.env.example` como `.env` y pega la clave:

   ```bash
   cp .env.example .env
   open -e .env
   ```

3. Revisa `config.yaml`: ya trae tus dos perfiles (Valencia presencial o híbrido, y remoto contratable desde España). Cada palabra clave × perfil × página gasta 1 búsqueda de SerpApi.

¿Quieres probar sin gastar búsquedas? En `config.yaml` pon `demo: activa: true` y `google_empleos: activa: false`.

## Uso

```bash
uv run streamlit run app.py
```

Se abre el navegador. Pulsa **Buscar ofertas** en la barra lateral. Para cerrar, vuelve a Terminal y pulsa `Ctrl + C`.

Al terminar cada búsqueda, la app comprueba los enlaces guardados y oculta las ofertas que ya no existen (el portal responde 404 o 410). No se borran: marca **Mostrar ocultas** para verlas. Algunos portales (Jooble, BeBee, Indeed…) no permiten comprobarlo y sus ofertas se siguen mostrando. Para ignorar un portal entero, añádelo a `portales_excluidos` en `config.yaml`.

Las ofertas se guardan en `datos/empleo.db`. No borres esa carpeta si quieres conservar el historial.

## Comprobación de la Fase 1

- [ ] La app arranca y muestra la barra lateral sin avisos de clave.
- [ ] La primera búsqueda trae ofertas y todas aparecen como **Nueva**.
- [ ] El enlace **Abrir** de cada oferta abre la oferta en su portal.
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
empleo/ejecutar.py         orquestador de una búsqueda
empleo/db.py               SQLite y regla de no sobrescritura
empleo/enlaces.py          detecta las ofertas que ya no existen
empleo/fuentes/            un fichero por fuente
tests/                     pruebas con respuestas grabadas
```

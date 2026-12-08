import datetime as dt
import math
import textwrap

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import requests
import streamlit as st

# ---------------------------------------------------------------
# Configuración general
# ---------------------------------------------------------------
st.set_page_config(
    page_title="Asteroides cercanos a la Tierra",
    page_icon="☄️",
    layout="wide",
)

# Paleta del curso
GRIS = "#B9C3D1"      # contexto
AZUL = "#1C4C9A"      # lo que se destaca
EXTRA = ["#E69F00", "#56B4E9", "#009E73", "#0072B2"]

URL_API = "https://api.nasa.gov/neo/rest/v1/feed"
DIAS_TOTALES = 42          # ventana de datos que se descarga
DIAS_POR_PETICION = 7      # límite de la API por consulta
ORDEN_TAMANO = [
    "Pequeño (<50 m)",
    "Mediano (50–150 m)",
    "Grande (150–500 m)",
    "Muy grande (>500 m)",
]


class ErrorAPI(Exception):
    """Error con mensaje seguro para mostrar al usuario (sin token)."""


# ---------------------------------------------------------------
# Token (desde st.secrets, nunca escrito en el código)
# ---------------------------------------------------------------
def leer_token():
    try:
        token = st.secrets["mi_token"]
    except Exception:
        return None
    if not token or token == "AQUI_VA_TU_TOKEN":
        return None
    return token


# ---------------------------------------------------------------
# Consulta a la API (con caché)
# ---------------------------------------------------------------
@st.cache_data(ttl=3600, show_spinner="Consultando la API de la NASA…")
def descargar_asteroides(_token: str, dias: int = DIAS_TOTALES) -> pd.DataFrame:
    hoy = dt.datetime.now(dt.timezone.utc).date()
    cursor = hoy - dt.timedelta(days=dias - 1)
    filas = []

    while cursor <= hoy:
        fin = min(cursor + dt.timedelta(days=DIAS_POR_PETICION - 1), hoy)
        try:
            resp = requests.get(
                URL_API,
                params={
                    "start_date": cursor.isoformat(),
                    "end_date": fin.isoformat(),
                    "api_key": _token,
                },
                timeout=20,
            )
        except requests.exceptions.RequestException:
            raise ErrorAPI(
                "No se pudo conectar con la API de la NASA. "
                "Revisa tu conexión o inténtalo más tarde."
            ) from None

        if resp.status_code in (401, 403):
            raise ErrorAPI(
                "La API rechazó el token (inválido, vencido o revocado). "
                "Revisa el valor de mi_token en Secrets."
            )
        if resp.status_code == 429:
            raise ErrorAPI(
                "Se agotó el límite de peticiones de la API. "
                "Espera un rato y vuelve a intentar."
            )
        if resp.status_code != 200:
            raise ErrorAPI(f"La API respondió con el código {resp.status_code}.")

        try:
            datos = resp.json()["near_earth_objects"]
        except (ValueError, KeyError):
            raise ErrorAPI("La API devolvió una respuesta con formato inesperado.") from None

        for fecha, objetos in datos.items():
            for o in objetos:
                try:
                    aprox = o["close_approach_data"][0]
                    diam = o["estimated_diameter"]["meters"]
                    filas.append(
                        {
                            "id": o["id"],
                            "nombre": o["name"],
                            "fecha": fecha,
                            "diametro_m": (
                                float(diam["estimated_diameter_min"])
                                + float(diam["estimated_diameter_max"])
                            ) / 2,
                            "velocidad_kms": aprox["relative_velocity"]["kilometers_per_second"],
                            "distancia_lunar": aprox["miss_distance"]["lunar"],
                            "peligroso": bool(o["is_potentially_hazardous_asteroid"]),
                        }
                    )
                except (KeyError, IndexError, TypeError, ValueError):
                    continue  # registro incompleto: se omite

        cursor = fin + dt.timedelta(days=1)

    df = pd.DataFrame(filas)
    if df.empty:
        raise ErrorAPI("La API no devolvió registros para el periodo consultado.")

    # Limpieza
    df["fecha"] = pd.to_datetime(df["fecha"], errors="coerce")
    for col in ["diametro_m", "velocidad_kms", "distancia_lunar"]:
        df[col] = pd.to_numeric(df[col], errors="coerce")
    df = df.dropna(subset=["fecha", "diametro_m", "velocidad_kms", "distancia_lunar"])
    df = df.drop_duplicates(subset=["id", "fecha"]).reset_index(drop=True)
    if df.empty:
        raise ErrorAPI("Después de limpiar los datos no quedó ningún registro.")

    df["tamano"] = pd.cut(
        df["diametro_m"],
        bins=[0, 50, 150, 500, float("inf")],
        labels=ORDEN_TAMANO,
        right=False,
    )
    df["Potencialmente peligroso"] = df["peligroso"].map({True: "Sí", False: "No"})
    return df


# ---------------------------------------------------------------
# Utilidades de diseño
# ---------------------------------------------------------------
def estilo(fig, titulo, x, y):
    titulo = "<br>".join(textwrap.wrap(titulo, 55))
    fig.update_layout(
        title=dict(text=titulo, x=0, font=dict(size=16)),
        xaxis_title=x,
        yaxis_title=y,
        template="simple_white",
        margin=dict(t=90, l=10, r=10, b=10),
        height=420,
    )
    return fig


# ---------------------------------------------------------------
# Inicio de la app
# ---------------------------------------------------------------
st.title("☄️ Asteroides que pasan cerca de la Tierra")
st.caption("Datos: NASA NeoWs (Near Earth Object Web Service), últimos 42 días.")

token = leer_token()
if token is None:
    st.error(
        "Falta el token de la API. Agrega `mi_token` en `.streamlit/secrets.toml` "
        "(en tu equipo) o en la sección Secrets de Streamlit Cloud."
    )
    st.code('mi_token = "AQUI_VA_TU_TOKEN"', language="toml")
    st.stop()

try:
    df = descargar_asteroides(token)
except ErrorAPI as e:
    st.error(str(e))
    st.stop()
except Exception:
    st.error("Ocurrió un error inesperado al consultar la API. Inténtalo de nuevo más tarde.")
    st.stop()

# ---------------------------------------------------------------
# Barra lateral: controles
# ---------------------------------------------------------------
st.sidebar.header("Filtros")

f_min = df["fecha"].min().date()
f_max = df["fecha"].max().date()
rango = st.sidebar.date_input(
    "Rango de fechas",
    value=(f_min, f_max),
    min_value=f_min,
    max_value=f_max,
)
if not isinstance(rango, (tuple, list)) or len(rango) != 2:
    st.info("Selecciona la fecha inicial y la fecha final en la barra lateral.")
    st.stop()

tamanos = st.sidebar.multiselect("Categoría de tamaño", ORDEN_TAMANO, default=ORDEN_TAMANO)
solo_peligrosos = st.sidebar.checkbox("Solo potencialmente peligrosos")

dist_tope = float(math.ceil(df["distancia_lunar"].max()))
dist_max = st.sidebar.slider(
    "Distancia máxima a la Tierra (distancias lunares)",
    min_value=0.0,
    max_value=dist_tope,
    value=dist_tope,
    step=1.0,
)

# ---------------------------------------------------------------
# Aplicar filtros
# ---------------------------------------------------------------
f = df[
    (df["fecha"].dt.date >= rango[0])
    & (df["fecha"].dt.date <= rango[1])
    & (df["tamano"].isin(tamanos))
    & (df["distancia_lunar"] <= dist_max)
]
if solo_peligrosos:
    f = f[f["peligroso"]]

if f.empty:
    st.warning("No hay datos con los filtros elegidos. Amplía el rango de fechas o relaja los filtros.")
    st.stop()

# ---------------------------------------------------------------
# Indicadores
# ---------------------------------------------------------------
c1, c2, c3, c4 = st.columns(4)
c1.metric("Asteroides en vista", f"{len(f):,}", help=f"De {len(df):,} descargados")
c2.metric("Potencialmente peligrosos", f"{int(f['peligroso'].sum()):,}")
c3.metric("Velocidad promedio", f"{f['velocidad_kms'].mean():.1f} km/s")
c4.metric("Paso más cercano", f"{f['distancia_lunar'].min():.1f} dist. lunares")

st.divider()

col_a, col_b = st.columns(2)

# ---------------------------------------------------------------
# 1) DISTRIBUCIÓN: ¿cómo se reparten los tamaños? ¿hay extremos?
# ---------------------------------------------------------------
mediana = f["diametro_m"].median()
mayor = f["diametro_m"].max()
fig1 = px.histogram(f, x="diametro_m", nbins=30, color_discrete_sequence=[AZUL])
fig1.add_vline(
    x=mediana,
    line_dash="dash",
    line_color="#555555",
    annotation_text=f"Mediana: {mediana:.0f} m",
)
fig1 = estilo(
    fig1,
    f"La mitad de los asteroides mide menos de {mediana:.0f} m, "
    f"pero hay casos extremos de hasta {mayor:.0f} m",
    "Diámetro estimado (m)",
    "Número de asteroides",
)
col_a.plotly_chart(fig1, use_container_width=True)

# ---------------------------------------------------------------
# 2) COMPARACIÓN: ¿qué categoría de tamaño es más veloz?
# ---------------------------------------------------------------
g = f.groupby("tamano", observed=True)["velocidad_kms"].mean().reset_index()
top = g.loc[g["velocidad_kms"].idxmax()]
colores = [AZUL if t == top["tamano"] else GRIS for t in g["tamano"]]
fig2 = go.Figure(
    go.Bar(
        x=g["tamano"].astype(str),
        y=g["velocidad_kms"],
        marker_color=colores,
        text=g["velocidad_kms"].round(1),
        textposition="outside",
    )
)
fig2 = estilo(
    fig2,
    f"Los asteroides «{top['tamano']}» son los más veloces: "
    f"{top['velocidad_kms']:.1f} km/s en promedio",
    "Categoría de tamaño (diámetro estimado)",
    "Velocidad promedio (km/s)",
)
col_b.plotly_chart(fig2, use_container_width=True)

col_c, col_d = st.columns(2)

# ---------------------------------------------------------------
# 3) RELACIÓN: ¿tamaño y velocidad se mueven juntos?
# ---------------------------------------------------------------
r = f["diametro_m"].corr(f["velocidad_kms"])
if pd.isna(r):
    titulo3 = "No hay suficientes datos variados para medir la relación entre tamaño y velocidad"
elif abs(r) < 0.2:
    titulo3 = f"El tamaño casi no explica la velocidad (r = {r:.2f})"
elif abs(r) < 0.5:
    titulo3 = f"Tamaño y velocidad se mueven poco juntos (r = {r:.2f})"
else:
    sentido = "más" if r > 0 else "menos"
    titulo3 = f"Los asteroides más grandes tienden a ser {sentido} veloces (r = {r:.2f})"

fig3 = px.scatter(
    f,
    x="diametro_m",
    y="velocidad_kms",
    color="Potencialmente peligroso",
    color_discrete_map={"No": GRIS, "Sí": AZUL},
    category_orders={"Potencialmente peligroso": ["No", "Sí"]},
    log_x=True,
    opacity=0.75,
)
fig3 = estilo(
    fig3,
    titulo3,
    "Diámetro estimado (m, escala logarítmica)",
    "Velocidad relativa (km/s)",
)
col_c.plotly_chart(fig3, use_container_width=True)

# ---------------------------------------------------------------
# 4) EVOLUCIÓN: ¿cuántos asteroides pasan por día?
# ---------------------------------------------------------------
serie = f.groupby(f["fecha"].dt.normalize()).size()
serie = serie.reindex(pd.date_range(serie.index.min(), serie.index.max()), fill_value=0)
por_dia = serie.rename_axis("fecha").reset_index(name="n")
pico = por_dia.loc[por_dia["n"].idxmax()]
promedio = por_dia["n"].mean()

fig4 = px.line(por_dia, x="fecha", y="n", markers=True, color_discrete_sequence=[AZUL])
fig4.add_hline(
    y=promedio,
    line_color=GRIS,
    line_dash="dash",
    annotation_text=f"Promedio: {promedio:.1f}",
)
fig4 = estilo(
    fig4,
    f"El día con más visitas fue el {pico['fecha']:%d/%m/%Y}: "
    f"{int(pico['n'])} asteroides en un solo día",
    "Fecha de máxima aproximación",
    "Asteroides por día (número)",
)
col_d.plotly_chart(fig4, use_container_width=True)

st.caption(
    f"Registros descargados tras la limpieza: {len(df):,}. "
    "1 distancia lunar ≈ 384,400 km (distancia media Tierra–Luna)."
)
"""
Configuración central del dashboard, tokens del tema oscuro y plantilla personalizada de Plotly.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any
import plotly.graph_objects as go
import plotly.io as pio

# Rutas del proyecto
PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
DATA_DIR = PROJECT_ROOT / "data"
DASHBOARD_DATA_DIR = DATA_DIR / "dashboard"
ASSETS_DIR = PROJECT_ROOT / "assets"

DEFAULT_COUNTRY = "chile"

COUNTRY_DISPLAY_NAMES: dict[str, str] = {
    "chile": "Chile",
    "argentina": "Argentina",
    "bolivia": "Bolivia",
    "colombia": "Colombia",
    "costa_rica": "Costa Rica",
    "ecuador": "Ecuador",
    "espana": "España",
    "estados_unidos": "Estados Unidos",
    "guatemala": "Guatemala",
    "mexico": "México",
    "nicaragua": "Nicaragua",
    "panama": "Panamá",
    "peru": "Perú",
    "uruguay": "Uruguay",
    "venezuela": "Venezuela",
}

# Encuadres geográficos calibrados para scatter_geo por país
COUNTRY_GEO_VIEWPORTS: dict[str, dict[str, Any]] = {
    "chile": {
        "scope": "south america",
        "center": {"lat": -35.6751, "lon": -71.5430},
        "projection_scale": 2.7,
        "lonaxis": [-76, -66],
        "lataxis": [-56, -17],
    },
    "argentina": {
        "scope": "south america",
        "center": {"lat": -38.4161, "lon": -63.6167},
        "projection_scale": 2.4,
        "lonaxis": [-74, -53],
        "lataxis": [-56, -21],
    },
    "bolivia": {
        "scope": "south america",
        "center": {"lat": -16.2902, "lon": -63.5887},
        "projection_scale": 4.2,
        "lonaxis": [-70, -57],
        "lataxis": [-23, -9],
    },
    "colombia": {
        "scope": "south america",
        "center": {"lat": 4.5709, "lon": -74.2973},
        "projection_scale": 3.8,
        "lonaxis": [-80, -66],
        "lataxis": [-5, 13],
    },
    "costa_rica": {
        "scope": "north america",
        "center": {"lat": 9.7489, "lon": -83.7534},
        "projection_scale": 10.0,
        "lonaxis": [-86.5, -82],
        "lataxis": [8, 11.5],
    },
    "ecuador": {
        "scope": "south america",
        "center": {"lat": -1.8312, "lon": -78.1834},
        "projection_scale": 6.0,
        "lonaxis": [-82, -75],
        "lataxis": [-5.5, 2],
    },
    "espana": {
        "scope": "europe",
        "center": {"lat": 40.4637, "lon": -3.7492},
        "projection_scale": 4.2,
        "lonaxis": [-10, 5],
        "lataxis": [35.5, 44.5],
    },
    "estados_unidos": {
        "scope": "usa",
        "center": {"lat": 39.8283, "lon": -98.5795},
        "projection_scale": 1.1,
        "lonaxis": [-126, -66],
        "lataxis": [24, 50],
    },
    "guatemala": {
        "scope": "north america",
        "center": {"lat": 15.7835, "lon": -90.2308},
        "projection_scale": 9.5,
        "lonaxis": [-92.5, -88],
        "lataxis": [13.5, 18],
    },
    "mexico": {
        "scope": "north america",
        "center": {"lat": 23.6345, "lon": -102.5528},
        "projection_scale": 2.4,
        "lonaxis": [-118, -86],
        "lataxis": [14, 33],
    },
    "nicaragua": {
        "scope": "north america",
        "center": {"lat": 12.8654, "lon": -85.2072},
        "projection_scale": 9.5,
        "lonaxis": [-88, -82.5],
        "lataxis": [10.5, 15.5],
    },
    "panama": {
        "scope": "north america",
        "center": {"lat": 8.5380, "lon": -80.7821},
        "projection_scale": 9.5,
        "lonaxis": [-83.5, -77],
        "lataxis": [7, 10],
    },
    "peru": {
        "scope": "south america",
        "center": {"lat": -9.1900, "lon": -75.0152},
        "projection_scale": 3.4,
        "lonaxis": [-82, -68],
        "lataxis": [-19, 0.5],
    },
    "uruguay": {
        "scope": "south america",
        "center": {"lat": -32.5228, "lon": -55.7658},
        "projection_scale": 6.5,
        "lonaxis": [-59, -53],
        "lataxis": [-35.5, -29.5],
    },
    "venezuela": {
        "scope": "south america",
        "center": {"lat": 6.4238, "lon": -66.5897},
        "projection_scale": 4.2,
        "lonaxis": [-74, -59],
        "lataxis": [0.5, 12.5],
    },
}

# Tokens cromáticos del Modo Oscuro Contemporáneo (Dark Slate)
THEME_COLORS = {
    # Superficies y fondos
    "bg_base": "#0B0F19",       # Fondo principal de la ventana
    "bg_card": "#1E293B",       # Superficie de las tarjetas
    "bg_card_hover": "#243247", # Hover de tarjetas y filas
    "bg_input": "#0F172A",      # Fondo de controles, dropdowns e inputs
    # Bordes y divisores
    "border": "#334155",        # Borde estándar para tarjetas y ejes
    "border_card": "#334155",   # Borde de 1px sutil para tarjetas
    "border_focus": "#3B82F6",  # Borde al hacer foco
    "border_subtle": "#1E293B", # Divisores internos suaves
    # Textos
    "text_primary": "#F8FAFC",  # Títulos, valores de KPIs y texto destacado
    "text_secondary": "#94A3B8",# Subtítulos, descripciones y etiquetas
    "text_muted": "#64748B",    # Metadatos secundarios, placeholders y ticks
    # Acentos de series analíticas
    "accent_primary": "#3B82F6",   # Azul principal (series, enlaces, selección)
    "accent_blue": "#3B82F6",      # Alias de azul principal
    "accent_secondary": "#8B5CF6", # Violeta (segundas series, géneros)
    "accent_cyan": "#06B6D4",      # Turquesa (organizaciones, conectividad)
    "accent_indigo": "#6366F1",    # Índigo (autores)
    # Semántica de alertas e indicadores
    "status_success": "#10B981", # Verde esmeralda: volumen positivo, scrapers activos
    "status_warning": "#F59E0B", # Ámbar: advertencia, retrasos 24-72h
    "status_danger": "#EF4444",  # Carmesí: picos informativos, alertas, inactividad >72h
    # Paleta cualitativa para gráficos multiserie (máx 7 colores - Miller's Law)
    "series_palette": [
        "#3B82F6", # Azul
        "#10B981", # Esmeralda
        "#F59E0B", # Ámbar
        "#8B5CF6", # Violeta
        "#06B6D4", # Turquesa
        "#EC4899", # Rosa
        "#64748B", # Pizarra (neutro / otros)
    ],
}

# Template de Plotly personalizado: news_dark
# Diseñado para fundirse al 100% con las tarjetas HTML sin marcos ni bordes discordantes.
NEWS_DARK_LAYOUT = go.Layout(
    paper_bgcolor="rgba(0,0,0,0)",
    plot_bgcolor="rgba(0,0,0,0)",
    font=dict(
        family='Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif',
        size=12,
        color=THEME_COLORS["text_secondary"],
    ),
    title=dict(
        font=dict(
            family='Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif',
            size=14,
            color=THEME_COLORS["text_primary"],
        ),
        x=0.02,
        xanchor="left",
    ),
    margin=dict(l=40, r=20, t=35, b=30),
    xaxis=dict(
        gridcolor=THEME_COLORS["border_card"],
        gridwidth=1,
        zerolinecolor=THEME_COLORS["border_card"],
        zerolinewidth=1,
        tickfont=dict(color=THEME_COLORS["text_muted"], size=10),
        showline=False,
    ),
    yaxis=dict(
        gridcolor=THEME_COLORS["border_card"],
        gridwidth=1,
        zerolinecolor=THEME_COLORS["border_card"],
        zerolinewidth=1,
        tickfont=dict(color=THEME_COLORS["text_muted"], size=10),
        showline=False,
    ),
    colorway=THEME_COLORS["series_palette"],
    legend=dict(
        font=dict(color=THEME_COLORS["text_secondary"], size=11),
        bgcolor="rgba(0,0,0,0)",
        orientation="h",
        yanchor="bottom",
        y=1.02,
        xanchor="right",
        x=1,
    ),
    hoverlabel=dict(
        bgcolor=THEME_COLORS["bg_card"],
        bordercolor=THEME_COLORS["border_card"],
        font=dict(color=THEME_COLORS["text_primary"], size=12),
    ),
)

NEWS_DARK_TEMPLATE = go.layout.Template(layout=NEWS_DARK_LAYOUT)
pio.templates["news_dark"] = NEWS_DARK_TEMPLATE
pio.templates.default = "news_dark"


def apply_theme_to_figure(
    fig: go.Figure,
    height: int | None = None,
    title: str | None = None,
) -> go.Figure:
    """Aplica la plantilla y configuraciones consistentes a cualquier objeto Figure de Plotly."""
    layout_updates: dict[str, Any] = {
        "template": "news_dark",
        "paper_bgcolor": "rgba(0,0,0,0)",
        "plot_bgcolor": "rgba(0,0,0,0)",
    }
    if height is not None:
        layout_updates["height"] = height
    if title is not None:
        layout_updates["title"] = dict(
            text=title,
            font=dict(size=14, color=THEME_COLORS["text_primary"]),
            x=0.02,
            xanchor="left",
        )
    fig.update_layout(**layout_updates)
    return fig

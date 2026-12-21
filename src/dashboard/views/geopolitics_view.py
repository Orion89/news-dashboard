"""
Vista de Inteligencia Geopolítica: Mapa Dinámico por País y Radar de Protagonistas.
Presenta la geolocalización de noticias en ciudades/regiones mediante scatter_geo,
y el ranking de figuras públicas (PER) e instituciones/organizaciones (ORG) extraídas con spaCy NER.
"""
from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
from dash import html, dcc

from src.dashboard.config import (
    COUNTRY_DISPLAY_NAMES,
    COUNTRY_GEO_VIEWPORTS,
    DEFAULT_COUNTRY,
    THEME_COLORS,
    apply_theme_to_figure,
)
from src.dashboard.data_loader import (
    load_geopolitics_locations,
    load_geopolitics_protagonists,
)
from src.dashboard.components.kpi_card import create_kpi_card
from src.dashboard.components.empty_state import create_empty_state

_ENTITY_TYPE_ALIASES: dict[str, tuple[str, ...]] = {
    "PER": ("PER", "Persona (PER)"),
    "ORG": ("ORG", "Organización (ORG)"),
}


def _filter_by_entity_type(df_protagonists: pd.DataFrame, entity_type: str) -> pd.DataFrame:
    """Filtra protagonistas aceptando códigos canónicos ('PER'/'ORG') y etiquetas heredadas."""
    if df_protagonists.empty or "type" not in df_protagonists.columns:
        return df_protagonists.iloc[0:0].copy()
    valid_labels = _ENTITY_TYPE_ALIASES.get(entity_type, (entity_type,))
    return df_protagonists[df_protagonists["type"].isin(valid_labels)].copy()


def build_locations_map_figure(
    df_locations: pd.DataFrame,
    country: str = DEFAULT_COUNTRY,
) -> go.Figure:
    """Construye el mapa de dispersión geoespacial centrado dinámicamente en el país activo."""
    country_key = (country or DEFAULT_COUNTRY).lower().strip()
    country_label = COUNTRY_DISPLAY_NAMES.get(country_key, country_key.title())
    viewport = COUNTRY_GEO_VIEWPORTS.get(country_key, COUNTRY_GEO_VIEWPORTS[DEFAULT_COUNTRY])

    if df_locations.empty or "latitude" not in df_locations.columns:
        return apply_theme_to_figure(
            go.Figure(),
            title=f"Distribución Territorial de Noticias ({country_label})",
        )

    fig = go.Figure()

    max_mentions = df_locations["total_mentions"].max() if len(df_locations) > 0 else 1
    marker_sizes = [max(8, int(m / max_mentions * 28 + 6)) for m in df_locations["total_mentions"]]

    fig.add_trace(
        go.Scattergeo(
            lon=df_locations["longitude"],
            lat=df_locations["latitude"],
            text=df_locations["city"],
            mode="markers+text",
            textposition="top center",
            textfont=dict(color=THEME_COLORS["text_primary"], size=10, family="Inter, sans-serif"),
            marker=dict(
                size=marker_sizes,
                color=THEME_COLORS["accent_cyan"],
                opacity=0.88,
                line=dict(color="#FFFFFF", width=1.5),
                sizemode="diameter",
            ),
            customdata=list(zip(df_locations["region"], df_locations["total_mentions"])),
            hovertemplate="<b>%{text}</b><br>Región: %{customdata[0]}<br>Artículos con mención: <b>%{customdata[1]:,}</b><extra></extra>",
        )
    )

    fig = apply_theme_to_figure(fig, title=f"Distribución Territorial de Noticias ({country_label})")
    fig.update_geos(
        scope=viewport["scope"],
        fitbounds=False,
        center=viewport["center"],
        projection_scale=viewport["projection_scale"],
        showcountries=True,
        countrycolor=THEME_COLORS["border"],
        showland=True,
        landcolor="#1E293B",
        showocean=True,
        oceancolor="#0B0F19",
        showlakes=False,
        bgcolor="rgba(0,0,0,0)",
        lonaxis=dict(range=viewport["lonaxis"]),
        lataxis=dict(range=viewport["lataxis"]),
    )
    fig.update_layout(
        margin=dict(l=10, r=10, t=40, b=10),
        height=480,
    )
    return fig


def build_protagonists_figure(df_protagonists: pd.DataFrame, entity_type: str = "PER") -> go.Figure:
    """Construye un gráfico de barras horizontales de figuras públicas o instituciones."""
    title_suffix = "Figuras Públicas (PER)" if entity_type == "PER" else "Organizaciones e Instituciones (ORG)"
    bar_color = THEME_COLORS["accent_primary"] if entity_type == "PER" else THEME_COLORS["accent_cyan"]

    df_filtered = _filter_by_entity_type(df_protagonists, entity_type)
    if df_filtered.empty:
        return apply_theme_to_figure(go.Figure(), title=f"Top Protagonistas: {title_suffix}")

    df_top = df_filtered.sort_values(by="total_mentions", ascending=True).tail(10)

    fig = go.Figure()
    fig.add_trace(
        go.Bar(
            x=df_top["total_mentions"],
            y=df_top["entity"],
            orientation="h",
            marker=dict(color=bar_color, line=dict(color="rgba(255,255,255,0.15)", width=1)),
            customdata=df_top["dominant_category"],
            hovertemplate="<b>%{y}</b><br>Artículos: <b>%{x:,}</b><br>Categoría: %{customdata}<extra></extra>",
        )
    )

    fig = apply_theme_to_figure(fig, title=f"Top Protagonistas: {title_suffix}")
    fig.update_layout(
        xaxis=dict(
            rangemode="tozero",
            title="Artículos con Menciones en Leads",
            gridcolor=THEME_COLORS["border"],
        ),
        yaxis=dict(title="", showgrid=False, automargin=True),
        margin=dict(l=20, r=24, t=40, b=30),
    )
    return fig


def create_geopolitics_view(
    selected_media: str | None = None,
    country: str = DEFAULT_COUNTRY,
) -> html.Div:
    """
    Ensambla la vista analítica de 'Inteligencia Geopolítica' para el país seleccionado.
    Contiene mapa (scatter_geo) y radar de actores (PER y ORG) a nivel consolidado del país.
    """
    country_key = (country or DEFAULT_COUNTRY).lower().strip()
    country_label = COUNTRY_DISPLAY_NAMES.get(country_key, country_key.title())

    df_locations = load_geopolitics_locations(country=country_key)
    df_protagonists = load_geopolitics_protagonists(country=country_key)

    df_per = _filter_by_entity_type(df_protagonists, "PER")
    df_org = _filter_by_entity_type(df_protagonists, "ORG")

    # 1. BANs Strip
    total_locations = len(df_locations)
    total_per = len(df_per)
    total_org = len(df_org)
    per_mentions_sum = int(df_per["total_mentions"].sum()) if not df_per.empty else 0
    org_mentions_sum = int(df_org["total_mentions"].sum()) if not df_org.empty else 0

    top_per_name = "N/A"
    top_per_mentions = 0
    if not df_per.empty:
        top_row = df_per.sort_values(by="total_mentions", ascending=False).iloc[0]
        top_per_name = str(top_row["entity"])
        top_per_mentions = int(top_row["total_mentions"])

    ban_strip = html.Div(
        className="grid grid-cols-4",
        style={"marginBottom": "20px"},
        children=[
            create_kpi_card(
                label="Localidades Monitoreadas",
                value=total_locations,
                note=f"Ciudades y regiones de {country_label}",
                icon="📍",
            ),
            create_kpi_card(
                label="Líder Más Mencionado",
                value=top_per_name,
                note=f"{top_per_mentions:,} artículos con mención" if top_per_mentions else "Sin datos disponibles",
                icon="👤",
            ),
            create_kpi_card(
                label="Figuras Públicas (PER)",
                value=total_per,
                note=f"Top catalogadas • {per_mentions_sum:,} menciones",
                icon="🏛️",
            ),
            create_kpi_card(
                label="Organizaciones (ORG)",
                value=total_org,
                note=f"Top catalogadas • {org_mentions_sum:,} menciones",
                icon="🏢",
            ),
        ],
    )

    children_blocks: list = []
    if selected_media and selected_media != "ALL":
        children_blocks.append(
            html.Div(
                className="metadata-pill",
                style={
                    "marginBottom": "16px",
                    "borderColor": THEME_COLORS["border"],
                    "backgroundColor": "rgba(59, 130, 246, 0.08)",
                    "color": THEME_COLORS["text_primary"],
                },
                children=[
                    html.Span("ℹ️"),
                    html.Span(
                        f"Filtro '{selected_media}' activo: la vista de Geopolítica muestra el consolidado nacional de {country_label}.",
                    ),
                ],
            )
        )

    children_blocks.append(ban_strip)

    if df_locations.empty and df_protagonists.empty:
        children_blocks.append(
            create_empty_state(
                f"Sin datos geopolíticos para {country_label}",
                f"Ejecute el pipeline para '--country {country_key}' para poblar el mapa y el radar de actores.",
            )
        )
        return html.Div(className="view-container", children=children_blocks)

    # 2. Main Content: Map (col-5) + Protagonists (col-7)
    if df_locations.empty:
        map_card = create_empty_state(
            f"Sin localidades mapeadas en {country_label}",
            "No se detectaron ciudades del catálogo geográfico en las noticias recientes.",
        )
    else:
        fig_map = build_locations_map_figure(df_locations, country=country_key)
        map_card = html.Div(
            className="card",
            style={"padding": "16px", "height": "100%"},
            children=[
                dcc.Graph(
                    id="geopolitics-map-graph",
                    figure=fig_map,
                    config={"displayModeBar": False, "responsive": True},
                )
            ],
        )

    fig_per = build_protagonists_figure(df_protagonists, entity_type="PER")
    fig_org = build_protagonists_figure(df_protagonists, entity_type="ORG")

    per_card = html.Div(
        className="card",
        style={"marginBottom": "16px", "padding": "16px"},
        children=[
            dcc.Graph(
                id="geopolitics-per-graph",
                figure=fig_per,
                config={"displayModeBar": False, "responsive": True},
            )
        ],
    )

    org_card = html.Div(
        className="card",
        style={"padding": "16px"},
        children=[
            dcc.Graph(
                id="geopolitics-org-graph",
                figure=fig_org,
                config={"displayModeBar": False, "responsive": True},
            )
        ],
    )

    main_grid = html.Div(
        className="grid grid-cols-12",
        children=[
            html.Div(className="col-5", children=[map_card]),
            html.Div(className="col-7", children=[html.Div([per_card, org_card])]),
        ],
    )
    children_blocks.append(main_grid)

    return html.Div(
        className="view-container",
        children=children_blocks,
    )

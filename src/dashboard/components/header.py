"""
Componente Header y Barra Superior de Controles Globales.
Integra selector de país, selector de medios, metadatos de frescura y botón de restablecimiento.
"""
from __future__ import annotations

from typing import Any
from dash import dcc, html

from src.dashboard.config import COUNTRY_DISPLAY_NAMES, DEFAULT_COUNTRY


def format_freshness_children(manifest: dict[str, Any]) -> list:
    """Construye los nodos hijos de la píldora de ventana y fecha de actualización."""
    generated_at = manifest.get("generated_at", "")
    date_display = generated_at[:10] if generated_at else "Reciente"
    days = manifest.get("window_days", 7)
    country_key = str(manifest.get("country", DEFAULT_COUNTRY)).lower().strip()
    country_label = COUNTRY_DISPLAY_NAMES.get(country_key, country_key.title())

    return [
        html.Span(className="status-dot"),
        html.Span(f"{country_label} • {days} Días", style={"fontWeight": "700"}),
        html.Span(f"Actualizado: {date_display}", style={"opacity": "0.75"}),
    ]


def build_media_dropdown_options(media_options: list[str]) -> list[dict[str, str]]:
    """Construye las opciones del selector de medios para el país activo."""
    options = [{"label": "🌐 Todos los medios (Agregado)", "value": "ALL"}]
    for m in media_options:
        options.append({"label": m, "value": m})
    return options


def create_header(
    manifest: dict[str, Any],
    media_options: list[str],
    current_media: str = "ALL",
    country_options: list[dict[str, Any]] | None = None,
    current_country: str = DEFAULT_COUNTRY,
) -> html.Header:
    """
    Construye la barra superior fija con el branding, selector global de país,
    selector de medio, metadatos de frescura y botón de restablecimiento.
    """
    countries = country_options or [
        {"code": current_country, "label": COUNTRY_DISPLAY_NAMES.get(current_country, current_country.title())}
    ]
    country_dropdown_options = [
        {"label": c["label"], "value": c["code"]} for c in countries
    ]

    return html.Header(
        [
            # Branding & Título
            html.Div(
                [
                    html.Div("NP", className="brand-logo"),
                    html.Div(
                        [
                            html.H1("NewsPulse", className="brand-title"),
                            html.P("Monitoreo de Prensa Escrita & Análisis Semántico", className="brand-subtitle"),
                        ]
                    ),
                ],
                className="brand-section",
            ),
            # Filtros globales y metadatos
            html.Div(
                [
                    # Píldora dinámica de País, Ventana y Frescura
                    html.Div(
                        format_freshness_children(manifest),
                        id="header-freshness-badge",
                        className="metadata-pill",
                    ),
                    # Selector Global de País
                    html.Div(
                        [
                            html.Span("País:", className="filter-label"),
                            dcc.Dropdown(
                                id="global-country-filter",
                                options=country_dropdown_options,
                                value=current_country,
                                clearable=False,
                                searchable=True,
                                placeholder="Selecciona un país...",
                                style={"width": "175px"},
                            ),
                        ],
                        className="filter-item",
                        style={"minWidth": "175px"},
                    ),
                    # Selector de Medio
                    html.Div(
                        [
                            html.Span("Filtrar por Medio:", className="filter-label"),
                            dcc.Dropdown(
                                id="global-media-filter",
                                options=build_media_dropdown_options(media_options),
                                value=current_media,
                                clearable=False,
                                searchable=True,
                                placeholder="Selecciona un medio...",
                                style={"width": "240px"},
                            ),
                        ],
                        className="filter-item",
                    ),
                    # Botón de Restablecer Filtros
                    html.Button(
                        [
                            html.Span("↺", style={"fontSize": "14px"}),
                            html.Span("Restablecer"),
                        ],
                        id="btn-reset-filters",
                        className="btn-reset",
                        title="Restablece los filtros de medio al estado agregado del país",
                    ),
                ],
                className="filter-bar",
            ),
        ],
        className="dashboard-header",
    )

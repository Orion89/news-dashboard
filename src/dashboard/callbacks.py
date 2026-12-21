"""
Registro central de interactividad y callbacks de Plotly Dash.
Conecta el selector global de país, la navegación por pestañas y el filtro cruzado de medios.
"""
from __future__ import annotations

from dash import Dash, Input, Output, html

from src.dashboard.config import DEFAULT_COUNTRY
from src.dashboard.data_loader import get_available_media_list, load_manifest
from src.dashboard.components.header import (
    build_media_dropdown_options,
    format_freshness_children,
)
from src.dashboard.components.empty_state import create_empty_state
from src.dashboard.views.pulse_view import create_pulse_view
from src.dashboard.views.quality_view import create_quality_view
from src.dashboard.views.tone_view import create_tone_view
from src.dashboard.views.authorship_view import create_authorship_view
from src.dashboard.views.geopolitics_view import create_geopolitics_view


def update_country_context(selected_country: str) -> tuple[list[dict[str, str]], str, list]:
    """Al cambiar de país, recarga las opciones de medios, resetea el medio a ALL y actualiza la frescura."""
    country = (selected_country or DEFAULT_COUNTRY).lower().strip()
    media_list = get_available_media_list(country=country)
    manifest = load_manifest(country=country)
    return (
        build_media_dropdown_options(media_list),
        "ALL",
        format_freshness_children(manifest),
    )


def render_tab_content(
    active_tab: str,
    selected_country: str = DEFAULT_COUNTRY,
    selected_media: str = "ALL",
) -> html.Div:
    """Renderiza dinámicamente la vista seleccionada aplicando país y filtro de medio."""
    try:
        country = (selected_country or DEFAULT_COUNTRY).lower().strip()
        # Protección anti-race condition: validar que el medio pertenezca al país activo
        effective_media = selected_media or "ALL"
        if effective_media != "ALL":
            valid_media = get_available_media_list(country=country)
            if effective_media not in valid_media:
                effective_media = "ALL"

        if active_tab == "tab-pulse":
            return create_pulse_view(effective_media, country=country)
        elif active_tab == "tab-quality":
            return create_quality_view(effective_media, country=country)
        elif active_tab == "tab-tone":
            return create_tone_view(effective_media, country=country)
        elif active_tab == "tab-authorship":
            return create_authorship_view(effective_media, country=country)
        elif active_tab == "tab-geopolitics":
            return create_geopolitics_view(effective_media, country=country)
        else:
            return create_pulse_view(effective_media, country=country)
    except Exception as e:
        return create_empty_state(
            "Error de visualización",
            f"No fue posible cargar el módulo ({str(e)}). Restablezca los filtros para continuar.",
        )


def reset_media_filter(n_clicks: int) -> str:
    """Restablece el selector de medios al agregador consolidado 'ALL' del país activo."""
    return "ALL"


def register_callbacks(app: Dash) -> None:
    """Registra todos los callbacks interactivos de la aplicación Dash."""
    app.callback(
        [
            Output("global-media-filter", "options"),
            Output("global-media-filter", "value", allow_duplicate=True),
            Output("header-freshness-badge", "children"),
        ],
        Input("global-country-filter", "value"),
        prevent_initial_call=True,
    )(update_country_context)

    app.callback(
        Output("tab-content-container", "children"),
        [
            Input("main-tabs", "value"),
            Input("global-country-filter", "value"),
            Input("global-media-filter", "value"),
        ],
    )(render_tab_content)

    app.callback(
        Output("global-media-filter", "value", allow_duplicate=True),
        Input("btn-reset-filters", "n_clicks"),
        prevent_initial_call=True,
    )(reset_media_filter)

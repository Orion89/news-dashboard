"""
Vista de Análisis Semántico y Editorial: El Tono de la Cobertura.
Presenta la evolución temporal ponderada de emociones (RoBERTuito), el ranking de sensacionalismo,
el péndulo temporal Pasado vs Futuro y los n-gramas emergentes (trending topics).
"""
from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
from dash import html, dcc

from src.dashboard.config import DEFAULT_COUNTRY, THEME_COLORS, apply_theme_to_figure
from src.dashboard.data_loader import (
    load_tone_emotions_timeseries,
    load_tone_pendulum_daily,
    load_tone_sensationalism_ranking,
    load_tone_emerging_ngrams,
    filter_by_media,
)
from src.dashboard.components.kpi_card import create_kpi_card
from src.dashboard.components.empty_state import create_empty_state


# Paleta semántica fija para emociones (Miller's Law)
EMOTION_COLORS = {
    "alegria": "#10B981",    # Esmeralda
    "tristeza": "#3B82F6",   # Azul clásico
    "ira": "#EF4444",        # Rojo alerta
    "miedo": "#8B5CF6",      # Violeta
    "sorpresa": "#06B6D4",   # Turquesa
    "asco": "#F59E0B",       # Ámbar
    "otros": "#64748B",      # Pizarra / Neutro
}


def _weighted_emotion_agg(df_emotions: pd.DataFrame, group_cols: list[str]) -> pd.DataFrame:
    """Calcula la intensidad promedio ponderada por articles_count cuando está disponible."""
    if df_emotions.empty:
        return pd.DataFrame(columns=group_cols + ["intensity"])

    if "articles_count" in df_emotions.columns:
        df_tmp = df_emotions.copy()
        weights = df_tmp["articles_count"].fillna(1).clip(lower=1)
        df_tmp["_weighted_val"] = df_tmp["intensity"] * weights
        df_tmp["_w"] = weights
        grouped = df_tmp.groupby(group_cols, as_index=False)[["_weighted_val", "_w"]].sum()
        grouped["intensity"] = grouped["_weighted_val"] / grouped["_w"]
        return grouped[group_cols + ["intensity"]]

    return df_emotions.groupby(group_cols, as_index=False)["intensity"].mean()


def _compute_weighted_pendulum_score(df_pendulum: pd.DataFrame) -> float:
    """Calcula el balance Pasado (-100) vs Futuro (+100) ponderado por menciones reales."""
    if df_pendulum.empty:
        return 0.0
    if "total_past" in df_pendulum.columns and "total_future" in df_pendulum.columns:
        total_past = float(df_pendulum["total_past"].sum())
        total_future = float(df_pendulum["total_future"].sum())
        denom = total_past + total_future
        if denom > 0:
            return round(((total_future - total_past) / denom) * 100.0, 1)
    if "daily_pendulum_score" in df_pendulum.columns:
        return round(float(df_pendulum["daily_pendulum_score"].mean()), 1)
    return 0.0


def build_emotions_timeseries_figure(df_emotions: pd.DataFrame) -> go.Figure:
    """Construye un gráfico multilínea con la intensidad media diaria ponderada de emociones."""
    if df_emotions.empty or "emotion" not in df_emotions.columns:
        return apply_theme_to_figure(
            go.Figure(),
            title="Evolución Temporal de Emociones (Sin datos para la selección)",
        )

    df_agg = _weighted_emotion_agg(df_emotions, ["date_day", "emotion"]).sort_values(by="date_day")

    fig = go.Figure()
    for emotion_name, df_group in df_agg.groupby("emotion"):
        color = EMOTION_COLORS.get(emotion_name.lower(), "#94A3B8")
        label = emotion_name.capitalize()
        fig.add_trace(
            go.Scatter(
                x=df_group["date_day"],
                y=df_group["intensity"] * 100.0,
                mode="lines+markers",
                name=label,
                line=dict(color=color, width=2),
                marker=dict(size=5),
                hovertemplate=f"<b>{label}</b> (%{{x|%d %b}}): <b>%{{y:.2f}}%</b><extra></extra>",
            )
        )

    fig = apply_theme_to_figure(
        fig,
        title="Evolución Temporal de Emociones Afectivas (RoBERTuito • Excluye neutro)",
    )
    fig.update_layout(
        hovermode="x unified",
        legend=dict(
            orientation="h",
            yanchor="bottom",
            y=1.02,
            xanchor="right",
            x=1,
            bgcolor="rgba(0,0,0,0)",
        ),
        yaxis=dict(
            rangemode="tozero",
            title="Intensidad Promedio Ponderada (%)",
            ticksuffix="%",
            gridcolor=THEME_COLORS["border"],
        ),
        xaxis=dict(title="", showgrid=False, tickformat="%d %b"),
        margin=dict(l=40, r=24, t=40, b=30),
    )
    return fig


def build_sensationalism_ranking_figure(df_sensationalism: pd.DataFrame) -> go.Figure:
    """Construye un gráfico de barras horizontales con el ranking de sensacionalismo por medio."""
    if df_sensationalism.empty or "avg_sensationalism" not in df_sensationalism.columns:
        return apply_theme_to_figure(
            go.Figure(),
            title="Ranking de Sensacionalismo (Sin muestra suficiente para el medio)",
        )

    df_top = df_sensationalism.sort_values(by="avg_sensationalism", ascending=True).tail(10)

    fig = go.Figure()
    fig.add_trace(
        go.Bar(
            x=df_top["avg_sensationalism"],
            y=df_top["media_name"],
            orientation="h",
            marker=dict(
                color=THEME_COLORS["accent_secondary"],
                line=dict(color="rgba(255,255,255,0.15)", width=1),
            ),
            customdata=list(zip(df_top["avg_emotion"], df_top["avg_adjectives"], df_top["articles_count"])),
            hovertemplate="<b>%{y}</b><br>Sensacionalismo: <b>%{x:.1f} pts</b><br>Carga emocional: %{customdata[0]:.1f} | Adjetivación: %{customdata[1]:.1f}<br>Noticias analizadas: %{customdata[2]}<extra></extra>",
        )
    )

    fig = apply_theme_to_figure(fig, title="Ranking de Sensacionalismo Editorial (Top Medios)")
    fig.update_layout(
        xaxis=dict(
            rangemode="tozero",
            title="Índice Ponderado (0-100)",
            gridcolor=THEME_COLORS["border"],
        ),
        yaxis=dict(title="", showgrid=False, automargin=True),
        margin=dict(l=20, r=24, t=40, b=30),
    )
    return fig


def build_pendulum_gauge_figure(df_pendulum: pd.DataFrame) -> go.Figure:
    """Construye un indicador velocímetro del péndulo temporal Pasado (-100) vs Futuro (+100)."""
    score = _compute_weighted_pendulum_score(df_pendulum)

    fig = go.Figure(
        go.Indicator(
            mode="gauge+number",
            value=score,
            number={"suffix": " pts", "font": {"color": THEME_COLORS["text_primary"], "size": 32}},
            gauge={
                "axis": {"range": [-100, 100], "tickwidth": 1, "tickcolor": THEME_COLORS["text_muted"]},
                "bar": {"color": THEME_COLORS["accent_cyan"], "thickness": 0.25},
                "bgcolor": "#0F172A",
                "borderwidth": 1,
                "bordercolor": THEME_COLORS["border"],
                "steps": [
                    {"range": [-100, -20], "color": "rgba(239, 68, 68, 0.2)"},
                    {"range": [-20, 20], "color": "rgba(100, 116, 139, 0.2)"},
                    {"range": [20, 100], "color": "rgba(16, 185, 129, 0.2)"},
                ],
                "threshold": {
                    "line": {"color": "#FFFFFF", "width": 3},
                    "thickness": 0.75,
                    "value": score,
                },
            },
        )
    )

    fig = apply_theme_to_figure(fig, title="Péndulo Temporal: Pasado (-100) vs. Futuro (+100)")
    fig.update_layout(
        margin=dict(l=30, r=30, t=50, b=20),
        height=220,
    )
    return fig


def create_emerging_ngrams_component(df_ngrams: pd.DataFrame) -> html.Div:
    """Construye una grilla de etiquetas con los términos emergentes (Trending Topics)."""
    if df_ngrams.empty:
        return create_empty_state("Sin tendencias", "No se identificaron n-gramas con aceleración.")

    sample = df_ngrams.head(12).to_dict("records")

    badges = []
    for item in sample:
        term = item.get("ngram", "")
        growth = float(item.get("growth_ratio", 0.0))
        recent_cnt = int(item.get("recent_count", 0))

        badge = html.Div(
            style={
                "display": "inline-flex",
                "alignItems": "center",
                "gap": "6px",
                "padding": "6px 12px",
                "borderRadius": "16px",
                "backgroundColor": "#0F172A",
                "border": f"1px solid {THEME_COLORS['border']}",
                "margin": "4px",
                "fontSize": "12px",
            },
            title=f"Razón de aceleración {growth:.2f}x ({recent_cnt} artículos en las últimas 36h)",
            children=[
                html.Span(term, style={"color": THEME_COLORS["text_primary"], "fontWeight": "600"}),
                html.Span(
                    f"{growth:.1f}x",
                    style={"color": THEME_COLORS["status_success"], "fontWeight": "700", "fontSize": "11px"},
                ),
                html.Span(
                    f"({recent_cnt} arts)",
                    style={"color": THEME_COLORS["text_muted"], "fontSize": "10px"},
                ),
            ],
        )
        badges.append(badge)

    return html.Div(
        className="card",
        style={"padding": "18px", "height": "100%"},
        children=[
            html.Div(
                style={"display": "flex", "justifyContent": "space-between", "alignItems": "center", "marginBottom": "12px"},
                children=[
                    html.H4("Términos y N-Gramas Emergentes", style={"margin": "0", "fontSize": "14px", "fontWeight": "600"}),
                    html.Span("Últimas 36h vs base", style={"fontSize": "11px", "color": THEME_COLORS["text_muted"]}),
                ],
            ),
            html.Div(
                style={"display": "flex", "flexWrap": "wrap", "maxHeight": "200px", "overflowY": "auto"},
                children=badges,
            ),
        ],
    )


def create_tone_view(
    selected_media: str | None = None,
    country: str = DEFAULT_COUNTRY,
) -> html.Div:
    """
    Ensambla la vista analítica de 'El Tono'.
    Contiene BANs ponderados, evolución de emociones RoBERTuito, ranking de sensacionalismo,
    indicador del péndulo temporal y trending terms.
    """
    df_emotions = load_tone_emotions_timeseries(country=country)
    df_pendulum = load_tone_pendulum_daily(country=country)
    df_sensationalism = load_tone_sensationalism_ranking(country=country)
    df_ngrams = load_tone_emerging_ngrams(country=country)

    is_filtered = bool(selected_media and selected_media != "ALL")
    if is_filtered:
        df_emotions = filter_by_media(df_emotions, selected_media)
        df_pendulum = filter_by_media(df_pendulum, selected_media)
        df_sensationalism = filter_by_media(df_sensationalism, selected_media)

    # 1. BANs Strip (ponderado por volumen real de artículos)
    dominant_emotion = "Sin datos"
    dom_note = "Sin registros para la selección"
    if not df_emotions.empty and "emotion" in df_emotions.columns:
        df_dom = _weighted_emotion_agg(df_emotions, ["emotion"])
        if not df_dom.empty:
            top_row = df_dom.sort_values("intensity", ascending=False).iloc[0]
            dominant_emotion = str(top_row["emotion"]).capitalize()
            dom_note = f"RoBERTuito ({top_row['intensity'] * 100:.1f}%, excluye neutro)"

    avg_sens = 0.0
    sens_note = "Sin muestra mínima evaluada"
    if not df_sensationalism.empty and "avg_sensationalism" in df_sensationalism.columns:
        if "articles_count" in df_sensationalism.columns and df_sensationalism["articles_count"].sum() > 0:
            weights = df_sensationalism["articles_count"]
            avg_sens = float((df_sensationalism["avg_sensationalism"] * weights).sum() / weights.sum())
        else:
            avg_sens = float(df_sensationalism["avg_sensationalism"].mean())
        sens_note = f"{len(df_sensationalism)} medios evaluados (escala 0-100)"

    pendulum_score = _compute_weighted_pendulum_score(df_pendulum)
    total_ngrams = len(df_ngrams)

    pendulum_label = "Equilibrado"
    if pendulum_score > 15:
        pendulum_label = "Prospectivo (Futuro)"
    elif pendulum_score < -15:
        pendulum_label = "Forense (Pasado)"

    ban_strip = html.Div(
        className="grid grid-cols-4",
        style={"marginBottom": "20px"},
        children=[
            create_kpi_card(
                label="Emoción Dominante",
                value=dominant_emotion,
                note=dom_note,
                icon="🎭",
            ),
            create_kpi_card(
                label="Sensacionalismo Medio",
                value=f"{avg_sens:.1f} pts",
                note=sens_note,
                icon="🔥",
            ),
            create_kpi_card(
                label="Péndulo Temporal",
                value=f"{pendulum_score:+.1f}",
                note=f"Sesgo: {pendulum_label}",
                icon="⏳",
            ),
            create_kpi_card(
                label="Términos Emergentes",
                value=total_ngrams,
                note="Tendencia global últimas 36h",
                icon="⚡",
            ),
        ],
    )

    # 2. Main Emotions Timeline
    if df_emotions.empty:
        emotions_card = create_empty_state(
            "Sin registros emocionales",
            f"No hay artículos procesados en El Tono para '{selected_media}'." if is_filtered else "Ejecute el módulo El Tono.",
        )
    else:
        fig_emotions = build_emotions_timeseries_figure(df_emotions)
        emotions_card = html.Div(
            className="card",
            style={"marginBottom": "20px", "padding": "16px"},
            children=[
                dcc.Graph(
                    id="tone-emotions-graph",
                    figure=fig_emotions,
                    config={"displayModeBar": False, "responsive": True},
                )
            ],
        )

    # 3. Bottom Row: Sensationalism Ranking + Pendulum & Emerging N-Grams
    if df_sensationalism.empty:
        sens_card = create_empty_state(
            "Sin ranking disponible",
            f"El medio '{selected_media}' no alcanzó el umbral mínimo de artículos." if is_filtered else "Sin datos de sensacionalismo.",
        )
    else:
        fig_sens = build_sensationalism_ranking_figure(df_sensationalism)
        sens_card = html.Div(
            className="card",
            style={"padding": "16px"},
            children=[
                dcc.Graph(
                    id="tone-sensationalism-graph",
                    figure=fig_sens,
                    config={"displayModeBar": False, "responsive": True},
                )
            ],
        )

    fig_gauge = build_pendulum_gauge_figure(df_pendulum)
    gauge_card = html.Div(
        className="card",
        style={"padding": "16px", "marginBottom": "16px"},
        children=[
            dcc.Graph(
                id="tone-pendulum-gauge",
                figure=fig_gauge,
                config={"displayModeBar": False, "responsive": True},
            )
        ],
    )

    ngrams_comp = create_emerging_ngrams_component(df_ngrams)

    right_col = html.Div(
        children=[
            gauge_card,
            ngrams_comp,
        ]
    )

    bottom_row = html.Div(
        className="grid grid-cols-12",
        children=[
            html.Div(className="col-7", children=[sens_card]),
            html.Div(className="col-5", children=[right_col]),
        ],
    )

    return html.Div(
        className="view-container",
        children=[
            ban_strip,
            emotions_card,
            bottom_row,
        ],
    )

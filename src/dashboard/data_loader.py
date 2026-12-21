"""
Cargador de datos multi-país y proveedor en memoria para el frontend en Plotly Dash.
Carga los 19 datasets precalculados en data/dashboard/<country>/ y expone filtrado rápido por medio.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any
import pandas as pd

from src.dashboard.config import (
    COUNTRY_DISPLAY_NAMES,
    DASHBOARD_DATA_DIR,
    DEFAULT_COUNTRY,
)

# Caché en memoria indexada por (country, filename) para aislar países sin mezclar datos
_DATA_CACHE: dict[tuple[str, str], Any] = {}


def _resolve_country_file(country: str, filename: str) -> Path:
    """Resuelve la ruta de un dataset dentro de data/dashboard/<country>/ (con fallback heredado)."""
    country_key = (country or DEFAULT_COUNTRY).lower().strip()
    scoped_path = DASHBOARD_DATA_DIR / country_key / filename
    if scoped_path.exists():
        return scoped_path
    # Fallback únicamente si aún no se migró la estructura plana de Chile
    if country_key == DEFAULT_COUNTRY:
        legacy_path = DASHBOARD_DATA_DIR / filename
        if legacy_path.exists():
            return legacy_path
    return scoped_path


def _read_parquet_safe(filename: str, country: str = DEFAULT_COUNTRY) -> pd.DataFrame:
    """Lee un archivo parquet para el país indicado o retorna DataFrame vacío si no existe."""
    country_key = (country or DEFAULT_COUNTRY).lower().strip()
    cache_key = (country_key, filename)
    if cache_key in _DATA_CACHE:
        return _DATA_CACHE[cache_key].copy()

    filepath = _resolve_country_file(country_key, filename)
    if not filepath.exists():
        return pd.DataFrame()

    try:
        df = pd.read_parquet(filepath)
        _DATA_CACHE[cache_key] = df
        return df.copy()
    except Exception:
        return pd.DataFrame()


def _read_json_safe(filename: str, country: str = DEFAULT_COUNTRY) -> dict[str, Any]:
    """Lee un archivo JSON para el país indicado o retorna dict vacío si no existe."""
    country_key = (country or DEFAULT_COUNTRY).lower().strip()
    cache_key = (country_key, filename)
    if cache_key in _DATA_CACHE:
        return _DATA_CACHE[cache_key]

    filepath = _resolve_country_file(country_key, filename)
    if not filepath.exists():
        return {}

    try:
        with open(filepath, "r", encoding="utf-8") as f:
            data = json.load(f)
        _DATA_CACHE[cache_key] = data
        return data
    except Exception:
        return {}


def clear_cache() -> None:
    """Limpia la caché en memoria (útil tras refrescar el pipeline de datos)."""
    _DATA_CACHE.clear()


# ==============================================================================
# 0. Índice Multi-País, Manifiesto y Metadatos
# ==============================================================================
def get_available_countries() -> list[dict[str, Any]]:
    """
    Retorna los países procesados disponibles en data/dashboard/ ordenados con Chile primero.
    Cada elemento incluye {'code', 'label', 'window_days', 'generated_at'}.
    """
    index_path = DASHBOARD_DATA_DIR / "countries_index.json"
    if index_path.exists():
        try:
            with open(index_path, "r", encoding="utf-8") as f:
                payload = json.load(f)
            countries = payload.get("countries", [])
            if countries:
                return countries
        except Exception:
            pass

    # Fallback: escanear subdirectorios con data_manifest.json
    discovered: list[dict[str, Any]] = []
    if DASHBOARD_DATA_DIR.exists():
        for subdir in DASHBOARD_DATA_DIR.iterdir():
            if not subdir.is_dir():
                continue
            mpath = subdir / "data_manifest.json"
            if not mpath.exists():
                continue
            try:
                with open(mpath, "r", encoding="utf-8") as f:
                    m = json.load(f)
                code = str(m.get("country", subdir.name)).lower().strip()
                discovered.append({
                    "code": code,
                    "label": COUNTRY_DISPLAY_NAMES.get(code, code.title()),
                    "window_days": int(m.get("window_days", 7)),
                    "generated_at": m.get("generated_at", ""),
                })
            except Exception:
                continue

    if discovered:
        discovered.sort(key=lambda c: (0 if c["code"] == DEFAULT_COUNTRY else 1, c["label"]))
        return discovered

    return [{"code": DEFAULT_COUNTRY, "label": COUNTRY_DISPLAY_NAMES.get(DEFAULT_COUNTRY, "Chile"), "window_days": 7, "generated_at": ""}]


def load_manifest(country: str = DEFAULT_COUNTRY) -> dict[str, Any]:
    return _read_json_safe("data_manifest.json", country=country)


def get_available_media_list(country: str = DEFAULT_COUNTRY) -> list[str]:
    """Retorna la lista ordenada de medios de comunicación disponibles para el país indicado."""
    df_sources = _read_parquet_safe("quality_sources_health.parquet", country=country)
    if not df_sources.empty and "media_name" in df_sources.columns:
        valid_media = (
            df_sources["media_name"]
            .dropna()
            .loc[lambda m: m != "Desconocido"]
            .unique()
            .tolist()
        )
        return sorted(valid_media)
    return []


# ==============================================================================
# 1. Datasets de Módulo 1: El Pulso
# ==============================================================================
def load_pulse_kpis(country: str = DEFAULT_COUNTRY) -> dict[str, Any]:
    df = _read_parquet_safe("pulse_kpis.parquet", country=country)
    if not df.empty:
        return df.iloc[0].to_dict()
    return {}


def load_hourly_velocity(country: str = DEFAULT_COUNTRY) -> pd.DataFrame:
    return _read_parquet_safe("pulse_hourly_velocity.parquet", country=country)


def load_hourly_top_media(country: str = DEFAULT_COUNTRY) -> pd.DataFrame:
    return _read_parquet_safe("pulse_hourly_top_media.parquet", country=country)


def load_syndication_media(country: str = DEFAULT_COUNTRY) -> pd.DataFrame:
    return _read_parquet_safe("pulse_syndication_by_media.parquet", country=country)


def load_length_anomalies(country: str = DEFAULT_COUNTRY) -> pd.DataFrame:
    return _read_parquet_safe("pulse_length_anomalies.parquet", country=country)


# ==============================================================================
# 2. Datasets de Módulo 5: Calidad de Datos
# ==============================================================================
def load_quality_corpus_integrity(country: str = DEFAULT_COUNTRY) -> pd.DataFrame:
    return _read_parquet_safe("quality_corpus_integrity.parquet", country=country)


def load_quality_sources_health(country: str = DEFAULT_COUNTRY) -> pd.DataFrame:
    return _read_parquet_safe("quality_sources_health.parquet", country=country)


def load_quality_summary(country: str = DEFAULT_COUNTRY) -> dict[str, Any]:
    df = _read_parquet_safe("quality_summary.parquet", country=country)
    if not df.empty:
        return df.iloc[0].to_dict()
    return {}


# ==============================================================================
# 3. Datasets de Módulo 3: Autoría y Complejidad
# ==============================================================================
def load_authorship_sankey(country: str = DEFAULT_COUNTRY) -> dict[str, Any]:
    return _read_json_safe("authorship_sankey.json", country=country)


def load_authorship_gender_kpis(country: str = DEFAULT_COUNTRY) -> dict[str, Any]:
    df = _read_parquet_safe("authorship_gender_kpis.parquet", country=country)
    if not df.empty:
        return df.iloc[0].to_dict()
    return {}


def load_authorship_media_stats(country: str = DEFAULT_COUNTRY) -> pd.DataFrame:
    return _read_parquet_safe("authorship_media_stats.parquet", country=country)


def load_authorship_readability(country: str = DEFAULT_COUNTRY) -> pd.DataFrame:
    return _read_parquet_safe("authorship_readability.parquet", country=country)


def load_authorship_pos_distribution(country: str = DEFAULT_COUNTRY) -> pd.DataFrame:
    return _read_parquet_safe("authorship_pos_distribution.parquet", country=country)


# ==============================================================================
# 4. Datasets de Módulo 2: El Tono
# ==============================================================================
def load_tone_emotions_timeseries(country: str = DEFAULT_COUNTRY) -> pd.DataFrame:
    return _read_parquet_safe("tone_emotions_timeseries.parquet", country=country)


def load_tone_pendulum_daily(country: str = DEFAULT_COUNTRY) -> pd.DataFrame:
    return _read_parquet_safe("tone_pendulum_daily.parquet", country=country)


def load_tone_sensationalism_ranking(country: str = DEFAULT_COUNTRY) -> pd.DataFrame:
    return _read_parquet_safe("tone_sensationalism_ranking.parquet", country=country)


def load_tone_emerging_ngrams(country: str = DEFAULT_COUNTRY) -> pd.DataFrame:
    return _read_parquet_safe("tone_emerging_ngrams.parquet", country=country)


# ==============================================================================
# 5. Datasets de Módulo 4: Geopolítico
# ==============================================================================
def load_geopolitics_protagonists(country: str = DEFAULT_COUNTRY) -> pd.DataFrame:
    return _read_parquet_safe("geopolitics_protagonists.parquet", country=country)


def load_geopolitics_locations(country: str = DEFAULT_COUNTRY) -> pd.DataFrame:
    return _read_parquet_safe("geopolitics_locations.parquet", country=country)


# ==============================================================================
# Helper de filtrado por medio
# ==============================================================================
def filter_by_media(df: pd.DataFrame, media_name: str | None) -> pd.DataFrame:
    """Filtra un DataFrame por media_name si se especifica un medio puntual."""
    if df.empty or not media_name or media_name == "ALL" or "media_name" not in df.columns:
        return df
    return df[df["media_name"] == media_name].copy()

"""
Conector DuckDB a PostgreSQL y funciones de extracción sanitizada y cacheada.
"""
from __future__ import annotations

from datetime import datetime
import re
import duckdb
import pandas as pd

from .config import (
    AVAILABLE_COUNTRIES,
    MIN_VALID_YEAR,
    POSTGRES_URI,
    RAW_CACHE_DIR,
)
from .state import record_module_run

_SCHEME_RE = re.compile(r"^https?://", re.IGNORECASE)
_MIRROR_PREFIX_RE = re.compile(r"^(www|m|seguro|new)\.", re.IGNORECASE)
_EMPTY_RAW_COLUMNS = ["id", "media_name", "url", "date", "author", "body", "body_hash"]


def normalize_base_domain(media_name: str | None) -> str:
    """Normaliza media_name extrayendo el dominio base (sin subrutas ni prefijos espejo)."""
    if not media_name or not isinstance(media_name, str):
        return "Desconocido"
    cleaned = _SCHEME_RE.sub("", media_name.strip().lower())
    host = cleaned.split("/", 1)[0].split("?", 1)[0].strip()
    host = _MIRROR_PREFIX_RE.sub("", host)
    return host or "Desconocido"


def get_duckdb_connection(uri: str | None = None) -> duckdb.DuckDBPyConnection:
    """
    Inicializa una conexión de DuckDB y acopla la base de datos PostgreSQL en modo READ_ONLY.
    """
    target_uri = uri or POSTGRES_URI
    con = duckdb.connect()
    con.sql("INSTALL postgres;")
    con.sql("LOAD postgres;")
    con.sql(f"ATTACH '{target_uri}' AS news_db (TYPE postgres, READ_ONLY);")
    return con


def get_latest_valid_date(con: duckdb.DuckDBPyConnection, table_name: str) -> str:
    """
    Obtiene la fecha más reciente válida de la tabla (descartando fechas anómalas en el futuro).
    """
    query = f"""
        SELECT MAX(date) AS max_date
        FROM news_db.{table_name}
        WHERE date <= CURRENT_TIMESTAMP
          AND date >= '{MIN_VALID_YEAR}-01-01'
    """
    res = con.sql(query).fetchone()
    if not res or res[0] is None:
        raise ValueError(f"No se encontraron fechas válidas en la tabla {table_name}")

    val = res[0]
    if isinstance(val, datetime):
        return val.strftime("%Y-%m-%d %H:%M:%S")
    return str(val)


def extract_news(
    country: str = "chile",
    days: int = 7,
    force_refresh: bool | None = None,
    use_cache: bool = False,
    anchor_date: str | None = None,
) -> pd.DataFrame:
    """
    Extrae noticias sanitizadas desde PostgreSQL por defecto para obtener siempre
    datos frescos al ejecutar el procesamiento. Usa data/raw_cache/ únicamente cuando
    se solicita explícitamente use_cache=True.
    """
    country_key = country.lower().strip()
    if country_key not in AVAILABLE_COUNTRIES:
        raise KeyError(
            f"País '{country}' no reconocido. Opciones: {list(AVAILABLE_COUNTRIES.keys())}"
        )

    table_name = AVAILABLE_COUNTRIES[country_key]
    cache_file = RAW_CACHE_DIR / f"{country_key}_{days}d.parquet"

    should_use_cache = use_cache and (force_refresh is not True)
    if should_use_cache and cache_file.exists():
        df_cached = pd.read_parquet(cache_file)
        if "media_name" in df_cached.columns:
            df_cached["media_name"] = df_cached["media_name"].apply(normalize_base_domain)
        return df_cached

    con = get_duckdb_connection()
    try:
        try:
            effective_anchor = anchor_date or get_latest_valid_date(con, table_name)
        except ValueError:
            record_module_run(
                country=country_key,
                module_name="raw_extraction",
                status="empty",
                records_processed=0,
                metadata={"days": days, "reason": f"Tabla {table_name} sin fechas válidas"},
            )
            return pd.DataFrame(columns=_EMPTY_RAW_COLUMNS)

        query = f"""
            SELECT 
                id,
                media_name,
                url,
                date,
                author,
                body,
                body_hash
            FROM news_db.{table_name}
            WHERE date <= '{effective_anchor}'::TIMESTAMP
              AND date >= '{effective_anchor}'::TIMESTAMP - INTERVAL '{days} days'
              AND date >= '{MIN_VALID_YEAR}-01-01'::TIMESTAMP
              AND body IS NOT NULL
              AND length(trim(body)) > 0
              AND body_hash IS NOT NULL
            ORDER BY date ASC
        """
        df = con.sql(query).fetchdf()

        if df.empty:
            record_module_run(
                country=country_key,
                module_name="raw_extraction",
                status="empty",
                records_processed=0,
                metadata={"days": days, "anchor_date": effective_anchor},
            )
            return pd.DataFrame(columns=_EMPTY_RAW_COLUMNS)

        df = df.drop_duplicates(subset=["body_hash"]).reset_index(drop=True)
        df["media_name"] = df["media_name"].apply(normalize_base_domain)
        df["date"] = pd.to_datetime(df["date"])

        df.to_parquet(cache_file, index=False, engine="pyarrow", compression="snappy")

        record_module_run(
            country=country_key,
            module_name="raw_extraction",
            status="success",
            records_processed=len(df),
            metadata={
                "days": days,
                "anchor_date": effective_anchor,
                "cache_file": str(cache_file.name),
                "columns": list(df.columns),
                "unique_base_domains": int(df["media_name"].nunique()),
            },
        )

        return df
    finally:
        con.close()

"""
Módulo 2: Contenido y Encuadre ("El Tono" - Análisis Semántico).
Calcula:
1. Termómetro de Emociones: Inferencia con PySentimiento (RoBERTuito) con caché persistente por body_hash
   y ponderación por volumen de artículos.
2. El Péndulo Temporal: Balance semántico entre orientación al Pasado vs. Futuro (Gauge / Balanza).
3. Índice de Sensacionalismo: Cruce de intensidad emocional (ira/miedo), densidad morfológica y formato enfático.
4. N-gramas Emergentes: Bigramas y trigramas emergentes por frecuencia documental y cobertura multi-medio.
"""
from __future__ import annotations

import math
import re
import unicodedata
from collections import Counter, defaultdict
from datetime import timedelta
from typing import Any
import numpy as np
import pandas as pd
from nltk.corpus import stopwords
from nltk.tokenize import word_tokenize

from src.pipeline.config import CACHE_DIR, DEFAULT_COUNTRY, get_dashboard_dir
from src.pipeline.db import extract_news
from src.pipeline.state import record_module_run

EMOTIONS_CACHE_FILE = CACHE_DIR / "emotions_cache.parquet"

# Diccionarios semánticos para el Péndulo Temporal (marcadores temporales genuinos, sin verbos declarativos genéricos)
TERMINOS_PASADO_RE = re.compile(
    r"\b("
    r"historia|histórico|histórica|históricos|históricas|memoria|recuerdo|recordar|"
    r"antaño|nostalgia|tradición|tradicional|legado|orígenes|patrimonio|conmemoración|"
    r"aniversario|homenaje|retrospectiva|ayer|anoche|antier|anteayer|pasado|pasada|"
    r"pasados|pasadas|anterior|anteriores|antiguo|antigua|antiguos|antiguas|décadas|"
    r"siglo|época|antiguamente|previamente"
    r")\b",
    re.IGNORECASE,
)

TERMINOS_FUTURO_RE = re.compile(
    r"\b("
    r"futuro|futura|futuros|futuras|proyecto|proyectos|promesa|promesas|meta|metas|"
    r"plan|planes|proyección|proyecciones|desafío|desafíos|expectativa|expectativas|"
    r"innovación|innovaciones|modernización|transformación|mañana|próximo|próxima|"
    r"próximos|próximas|adelante|posterior|posteriormente|pronto|eventual|eventualmente|"
    r"será|serán|habrá|hará|harán|estará|estarán|deberá|deberán|podría|podrían|"
    r"espera|esperan|prevé|prevén|proyecta|proyectan"
    r")\b",
    re.IGNORECASE,
)

WORD_CLEAN_RE = re.compile(r"^[a-záéíóúñü]+$", re.IGNORECASE)

# Palabras adicionales a excluir en n-gramas (fechas, meses, agencias y boilerplate editorial)
_NGRAM_EXTRA_STOPWORDS = {
    "lunes", "martes", "miércoles", "miercoles", "jueves", "viernes", "sábado", "sabado", "domingo",
    "enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto",
    "septiembre", "setiembre", "octubre", "noviembre", "diciembre",
    "hora", "horas", "minuto", "minutos", "segundo", "segundos", "día", "días", "semana",
    "siguiente", "nota", "leer", "foto", "fotos", "video", "videos", "vivo", "página",
    "europa", "press", "reuters", "efe", "afp", "según", "tras", "luego", "además",
    "embargo", "país", "nacional", "región", "ver", "más", "saberlo",
}

# Términos exclusivos del país en proceso (nombres con/sin tilde, siglas de país y secuencias multipalabra)
_COUNTRY_NGRAM_FILTERS: dict[str, dict[str, Any]] = {
    "chile": {"unigrams": {"chile"}, "phrases": ()},
    "argentina": {"unigrams": {"argentina"}, "phrases": ()},
    "bolivia": {"unigrams": {"bolivia"}, "phrases": ()},
    "colombia": {"unigrams": {"colombia"}, "phrases": ()},
    "costa_rica": {"unigrams": set(), "phrases": (("costa", "rica"),)},
    "ecuador": {"unigrams": {"ecuador"}, "phrases": ()},
    "espana": {"unigrams": {"españa", "espana"}, "phrases": ()},
    "estados_unidos": {"unigrams": {"eeuu", "usa"}, "phrases": (("estados", "unidos"),)},
    "guatemala": {"unigrams": {"guatemala"}, "phrases": ()},
    "mexico": {"unigrams": {"méxico", "mexico"}, "phrases": ()},
    "nicaragua": {"unigrams": {"nicaragua"}, "phrases": ()},
    "panama": {"unigrams": {"panamá", "panama"}, "phrases": ()},
    "peru": {"unigrams": {"perú", "peru"}, "phrases": ()},
    "uruguay": {"unigrams": {"uruguay"}, "phrases": ()},
    "venezuela": {"unigrams": {"venezuela"}, "phrases": ()},
}


def _normalize_country_key(country: str | None) -> str:
    """Normaliza la clave de país a minúsculas sin tildes ni espacios."""
    if not country:
        return DEFAULT_COUNTRY
    folded = "".join(
        ch for ch in unicodedata.normalize("NFKD", country.strip().casefold())
        if not unicodedata.combining(ch)
    )
    return re.sub(r"\s+", "_", folded)


def _get_country_ngram_filters(country: str | None) -> tuple[set[str], tuple[tuple[str, ...], ...]]:
    """Retorna (unigramas, frases_multipalabra) a excluir solo para el país indicado."""
    spec = _COUNTRY_NGRAM_FILTERS.get(_normalize_country_key(country), {})
    return set(spec.get("unigrams", set())), tuple(spec.get("phrases", ()))


def _strip_phrase_tokens(
    tokens: list[str],
    phrases: tuple[tuple[str, ...], ...],
) -> list[str]:
    """Elimina ocurrencias contiguas exactas de frases multipalabra sin borrar palabras aisladas."""
    if not phrases or not tokens:
        return tokens
    result: list[str] = []
    i = 0
    n = len(tokens)
    while i < n:
        matched_len = 0
        for phrase in phrases:
            p_len = len(phrase)
            if i + p_len <= n and tuple(tokens[i : i + p_len]) == phrase:
                matched_len = max(matched_len, p_len)
        if matched_len:
            i += matched_len
        else:
            result.append(tokens[i])
            i += 1
    return result


def _filter_partial_boundary_days(df: pd.DataFrame) -> pd.DataFrame:
    """
    Excluye días de borde (inicio o fin de ventana) con volumen mínimo residual (< 5% de la mediana
    y < 30 artículos) cuando hay al menos 4 días, evitando picos ficticios en el extremo del eje X.
    """
    if df.empty or "date" not in df.columns:
        return df

    df_out = df.copy()
    df_out["_day"] = pd.to_datetime(df_out["date"]).dt.floor("D")
    day_counts = df_out["_day"].value_counts().sort_index()

    if len(day_counts) >= 4:
        median_count = float(day_counts.median())
        min_valid = max(20, int(0.05 * median_count))
        valid_days = day_counts[day_counts >= min_valid].index
        if len(valid_days) >= 3:
            df_out = df_out[df_out["_day"].isin(valid_days)].copy()

    return df_out.drop(columns=["_day"])


def extract_emotions_with_cache(
    df: pd.DataFrame,
    max_chars: int = 400,
    batch_size: int = 256,
    limit: int | None = None,
) -> pd.DataFrame:
    """
    Infiere emociones (miedo, ira, tristeza, alegría, sorpresa, asco, otros)
    utilizando PySentimiento con caché permanente indexada por body_hash.
    """
    if df.empty:
        return pd.DataFrame()

    df_target = df.copy()
    if limit is not None and limit > 0:
        df_target = df_target.head(limit).copy()

    df_cached = pd.DataFrame()
    cached_hashes = set()
    if EMOTIONS_CACHE_FILE.exists():
        try:
            df_cached = pd.read_parquet(EMOTIONS_CACHE_FILE)
            cached_hashes = set(df_cached["body_hash"].dropna())
        except Exception:
            df_cached = pd.DataFrame()
            cached_hashes = set()

    df_pending = df_target[~df_target["body_hash"].isin(cached_hashes)].copy()

    new_records = []
    if not df_pending.empty:
        from pysentimiento import create_analyzer

        analyzer = create_analyzer(task="emotion", lang="es")
        pending_texts = df_pending["body"].astype(str).str.slice(0, max_chars).tolist()
        pending_hashes = df_pending["body_hash"].tolist()
        pending_ids = df_pending["id"].tolist()

        n_batches = math.ceil(len(pending_texts) / batch_size)
        for i in range(n_batches):
            batch_slice = slice(i * batch_size, (i + 1) * batch_size)
            b_texts = pending_texts[batch_slice]
            b_hashes = pending_hashes[batch_slice]
            b_ids = pending_ids[batch_slice]

            outputs = analyzer.predict(b_texts)
            for out, h, item_id in zip(outputs, b_hashes, b_ids):
                p = out.probas
                new_records.append({
                    "id": item_id,
                    "body_hash": h,
                    "miedo": float(p.get("fear", 0.0)),
                    "ira": float(p.get("anger", 0.0)),
                    "tristeza": float(p.get("sadness", 0.0)),
                    "alegria": float(p.get("joy", 0.0)),
                    "sorpresa": float(p.get("surprise", 0.0)),
                    "asco": float(p.get("disgust", 0.0)),
                    "otros": float(p.get("others", 0.0)),
                })

        df_new = pd.DataFrame(new_records)
        if not df_cached.empty:
            df_combined = pd.concat([df_cached, df_new], ignore_index=True)
            df_combined = df_combined.drop_duplicates(subset=["body_hash"]).reset_index(drop=True)
        else:
            df_combined = df_new

        df_combined.to_parquet(EMOTIONS_CACHE_FILE, index=False, engine="pyarrow")
        df_cached = df_combined

    df_merged = df_target.merge(df_cached, on="body_hash", how="left", suffixes=("", "_cache"))
    if "id_cache" in df_merged.columns:
        df_merged = df_merged.drop(columns=["id_cache"])

    return df_merged


def calculate_temporal_pendulum(df: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """
    Calcula la orientación temporal de las noticias (Pasado vs. Futuro):
    Balance = (Futuro - Pasado) / (Futuro + Pasado) * 100 (-100 a +100)
    """
    empty_daily = pd.DataFrame(
        columns=["date_day", "media_name", "total_past", "total_future", "articles_count", "daily_pendulum_score"]
    )
    if df.empty:
        return pd.DataFrame(), empty_daily

    bodies = df["body"].astype(str).tolist()
    past_counts = [len(TERMINOS_PASADO_RE.findall(t)) for t in bodies]
    future_counts = [len(TERMINOS_FUTURO_RE.findall(t)) for t in bodies]

    df_pen = df[["id", "media_name", "date"]].copy()
    df_pen["past_mentions"] = past_counts
    df_pen["future_mentions"] = future_counts

    total_menc = df_pen["past_mentions"] + df_pen["future_mentions"]
    df_pen["pendulum_score"] = np.where(
        total_menc > 0,
        ((df_pen["future_mentions"] - df_pen["past_mentions"]) / total_menc) * 100.0,
        0.0,
    )
    df_pen["pendulum_score"] = df_pen["pendulum_score"].round(2)

    df_pen["date_day"] = pd.to_datetime(df_pen["date"]).dt.floor("D")
    daily_summary = (
        df_pen.groupby(["date_day", "media_name"])
        .agg(
            total_past=("past_mentions", "sum"),
            total_future=("future_mentions", "sum"),
            articles_count=("id", "count"),
        )
        .reset_index()
    )
    total_daily_menc = daily_summary["total_past"] + daily_summary["total_future"]
    daily_summary["daily_pendulum_score"] = np.where(
        total_daily_menc > 0,
        ((daily_summary["total_future"] - daily_summary["total_past"]) / total_daily_menc) * 100.0,
        0.0,
    ).round(2)

    return df_pen, daily_summary


def calculate_sensationalism_index(
    df_with_emotions: pd.DataFrame,
    top_n_media: int | None = None,
) -> pd.DataFrame:
    """
    Calcula el Índice de Sensacionalismo por medio (dominio base) cruzando:
    1. Intensidad Emocional: Peso de la indignación y el pánico (ira + miedo).
    2. Densidad Morfológica: Proporción de adjetivos calificativos en el lead/cuerpo.
    3. Estilo / Formato: Proporción de mayúsculas y exclamaciones (sin penalizar preguntas FAQ).
    """
    empty_ranking = pd.DataFrame(
        columns=[
            "media_name", "articles_count", "avg_sensationalism",
            "avg_emotion", "avg_adjectives", "avg_style", "rank",
        ]
    )
    if df_with_emotions.empty:
        return empty_ranking

    df_calc = df_with_emotions.copy()
    texts = df_calc["body"].astype(str)

    # 1. Dimensión Estilo y Formato: ponderar exclamaciones mucho más que signos interrogativos
    excl_count = texts.apply(lambda t: t.count("!") + t.count("¡"))
    quest_count = texts.apply(lambda t: t.count("?"))
    upper_ratios = texts.apply(
        lambda t: (sum(1 for c in t if c.isupper()) / max(len(t), 1))
    )

    # 2. Dimensión Morfológica
    adj_re = re.compile(
        r"\b[a-záéíóúñü]+(oso|osa|ible|able|ivo|iva|ado|ada|ante|ente|ual|ial)\b",
        re.IGNORECASE,
    )
    adj_counts = texts.apply(lambda t: len(adj_re.findall(t[:1500])))
    word_counts = texts.apply(lambda t: max(len(t[:1500].split()), 1))
    adj_density = (adj_counts / word_counts).clip(0.0, 0.5)

    # 3. Dimensión Emocional (Ira + Miedo)
    ira = df_calc.get("ira", pd.Series(0.0, index=df_calc.index)).fillna(0.0)
    miedo = df_calc.get("miedo", pd.Series(0.0, index=df_calc.index)).fillna(0.0)
    emotion_intensity = ((ira * 0.55) + (miedo * 0.45)).clip(0.0, 1.0)

    style_score = ((upper_ratios * 250.0) + (excl_count * 3.0) + (quest_count * 0.5)).clip(0.0, 100.0)
    morph_score = (adj_density * 300.0).clip(0.0, 100.0)
    emo_score = (emotion_intensity * 100.0).clip(0.0, 100.0)

    sensationalism = (0.45 * emo_score) + (0.30 * morph_score) + (0.25 * style_score)
    df_calc["sensationalism_score"] = sensationalism.round(2)
    df_calc["emotion_intensity"] = emo_score.round(2)
    df_calc["morph_intensity"] = morph_score.round(2)
    df_calc["style_intensity"] = style_score.round(2)

    media_ranking = (
        df_calc.groupby("media_name")
        .agg(
            articles_count=("id", "count"),
            avg_sensationalism=("sensationalism_score", "mean"),
            avg_emotion=("emotion_intensity", "mean"),
            avg_adjectives=("morph_intensity", "mean"),
            avg_style=("style_intensity", "mean"),
        )
        .reset_index()
    )

    if media_ranking.empty:
        return empty_ranking

    max_count = int(media_ranking["articles_count"].max())
    min_threshold = min(10, max(1, max_count // 5))
    media_ranking = media_ranking[media_ranking["articles_count"] >= min_threshold].copy()
    if media_ranking.empty:
        return empty_ranking

    media_ranking["avg_sensationalism"] = media_ranking["avg_sensationalism"].round(2)
    media_ranking = media_ranking.sort_values("avg_sensationalism", ascending=False)
    if top_n_media is not None and top_n_media > 0:
        media_ranking = media_ranking.head(top_n_media)

    media_ranking = media_ranking.reset_index(drop=True)
    media_ranking["rank"] = media_ranking.index + 1

    return media_ranking


def calculate_emerging_ngrams(
    df: pd.DataFrame,
    recent_hours: int = 36,
    top_k: int = 30,
    country: str = DEFAULT_COUNTRY,
) -> pd.DataFrame:
    """
    Detecta Trending Topics y N-gramas emergentes por frecuencia documental (1 conteo por artículo)
    comparando las últimas horas contra la ventana previa, exigiendo cobertura multi-medio
    y excluyendo el nombre del país en proceso sin suprimir referencias a otros países.
    """
    empty_ngrams = pd.DataFrame(
        columns=["ngram", "ngram_type", "recent_count", "baseline_count", "growth_ratio"]
    )
    if df.empty:
        return empty_ngrams

    latest_date = pd.to_datetime(df["date"]).max()
    threshold_t = latest_date - timedelta(hours=recent_hours)

    df_dates = pd.to_datetime(df["date"])
    recent_df = df[df_dates >= threshold_t]
    baseline_df = df[df_dates < threshold_t]

    country_unigrams, country_phrases = _get_country_ngram_filters(country)
    stop_words_es = set(stopwords.words("spanish")) | _NGRAM_EXTRA_STOPWORDS | country_unigrams

    def get_doc_ngrams_stats(
        df_subset: pd.DataFrame,
    ) -> tuple[Counter[str], dict[str, set[str]], dict[str, set[int]], int]:
        doc_counts: Counter[str] = Counter()
        media_sets: dict[str, set[str]] = defaultdict(set)
        doc_id_sets: dict[str, set[int]] = defaultdict(set)
        valid_docs = 0

        for _, row in df_subset.iterrows():
            body = row.get("body")
            if body is None or not str(body).strip():
                continue
            doc_idx = valid_docs
            valid_docs += 1
            media = str(row.get("media_name", "Desconocido"))
            raw_tokens = [
                w.lower() for w in word_tokenize(str(body)[:1200]) if WORD_CLEAN_RE.match(w)
            ]
            if country_phrases:
                raw_tokens = _strip_phrase_tokens(raw_tokens, country_phrases)
            words = [w for w in raw_tokens if w not in stop_words_es and len(w) > 2]

            doc_ngrams: set[str] = set()
            for i in range(len(words) - 1):
                doc_ngrams.add(f"{words[i]} {words[i + 1]}")
            for i in range(len(words) - 2):
                doc_ngrams.add(f"{words[i]} {words[i + 1]} {words[i + 2]}")

            for ng in doc_ngrams:
                doc_counts[ng] += 1
                media_sets[ng].add(media)
                doc_id_sets[ng].add(doc_idx)

        return doc_counts, media_sets, doc_id_sets, valid_docs

    recent_counts, recent_media_sets, recent_doc_ids, recent_docs = get_doc_ngrams_stats(recent_df)
    base_counts, _, _, base_docs = get_doc_ngrams_stats(baseline_df)

    recent_total = max(recent_docs, 1)
    base_total = max(base_docs, 1)

    unique_recent_media = int(recent_df["media_name"].nunique()) if not recent_df.empty else 0
    min_docs = min(4, max(2, recent_docs // 10)) if recent_docs > 0 else 1
    min_media = 1 if unique_recent_media < 2 else 2

    records = []
    for ngram, r_freq in recent_counts.items():
        if r_freq < min_docs:
            continue
        if len(recent_media_sets.get(ngram, ())) < min_media:
            continue

        b_freq = base_counts.get(ngram, 0)
        r_rate = (r_freq / recent_total) * 1000.0
        b_rate = (b_freq / base_total) * 1000.0

        growth = round((r_rate / max(b_rate, 0.5)), 2)
        records.append({
            "ngram": ngram,
            "ngram_type": "bigrama" if len(ngram.split()) == 2 else "trigrama",
            "recent_count": int(r_freq),
            "baseline_count": int(b_freq),
            "growth_ratio": float(growth),
        })

    if not records:
        return empty_ngrams

    df_sorted = pd.DataFrame(records).sort_values(
        ["growth_ratio", "recent_count"], ascending=[False, False]
    )

    # Deduplicar fragmentos redundantes que provienen del mismo grupo de artículos (p. ej. citas repetidas)
    selected_rows: list[dict[str, Any]] = []
    selected_doc_sets: list[set[int]] = []
    for row in df_sorted.to_dict("records"):
        cand_docs = recent_doc_ids[row["ngram"]]
        is_duplicate_cluster = False
        for prev_docs in selected_doc_sets:
            union_len = len(cand_docs | prev_docs)
            if union_len > 0 and (len(cand_docs & prev_docs) / union_len) >= 0.65:
                is_duplicate_cluster = True
                break
        if not is_duplicate_cluster:
            selected_rows.append(row)
            selected_doc_sets.append(cand_docs)
            if len(selected_rows) >= top_k:
                break

    return pd.DataFrame(selected_rows).reset_index(drop=True)


def process_tone(
    df: pd.DataFrame | None = None,
    country: str = "chile",
    days: int = 7,
    limit_emotions: int | None = None,
    batch_size: int = 256,
) -> dict[str, Any]:
    """
    Función orquestadora principal del Módulo 2.
    Ejecuta el análisis de emociones, péndulo temporal, sensacionalismo y n-gramas,
    exportando los datasets consolidados a data/dashboard/.
    """
    if df is None:
        df = extract_news(country=country, days=days)

    df_with_emotions = extract_emotions_with_cache(df, batch_size=batch_size, limit=limit_emotions)

    # Excluir días de borde residuales para las series temporales diarias
    df_series_input = _filter_partial_boundary_days(df_with_emotions)
    df_clean_dates = df_series_input.dropna(subset=["date", "media_name"]).copy()
    df_clean_dates["date_day"] = pd.to_datetime(df_clean_dates["date"]).dt.floor("D")

    emotion_cols = ["miedo", "ira", "tristeza", "alegria", "sorpresa", "asco"]
    available_emotions = [c for c in emotion_cols if c in df_clean_dates.columns]

    if not df_clean_dates.empty and available_emotions:
        agg_spec: dict[str, tuple[str, str]] = {"articles_count": ("id", "count")}
        for col in available_emotions:
            agg_spec[col] = (col, "mean")

        daily_emotions = (
            df_clean_dates.groupby(["date_day", "media_name"])
            .agg(**agg_spec)
            .reset_index()
        )
        daily_emotions_tidy = daily_emotions.melt(
            id_vars=["date_day", "media_name", "articles_count"],
            value_vars=available_emotions,
            var_name="emotion",
            value_name="intensity",
        ).sort_values(["media_name", "date_day", "emotion"]).reset_index(drop=True)
    else:
        daily_emotions_tidy = pd.DataFrame(
            columns=["date_day", "media_name", "articles_count", "emotion", "intensity"]
        )

    # 2. Péndulo Temporal (usando los mismos días limpios de borde para consistencia)
    _, df_pendulum_daily = calculate_temporal_pendulum(df_series_input)

    # 3. Índice de Sensacionalismo
    df_sensationalism_ranking = calculate_sensationalism_index(df_with_emotions)

    # 4. N-gramas Emergentes (filtrando solo el nombre del país en proceso)
    df_emerging_ngrams = calculate_emerging_ngrams(df, country=country)

    out_dir = get_dashboard_dir(country)
    daily_emotions_tidy.to_parquet(out_dir / "tone_emotions_timeseries.parquet", index=False)
    df_pendulum_daily.to_parquet(out_dir / "tone_pendulum_daily.parquet", index=False)
    df_sensationalism_ranking.to_parquet(out_dir / "tone_sensationalism_ranking.parquet", index=False)
    df_emerging_ngrams.to_parquet(out_dir / "tone_emerging_ngrams.parquet", index=False)

    record_module_run(
        country=country,
        module_name="tone",
        status="success",
        records_processed=len(df),
        metadata={
            "emotions_processed": len(df_with_emotions),
            "media_ranked_sensationalism": len(df_sensationalism_ranking),
            "emerging_ngrams_count": len(df_emerging_ngrams),
        },
    )

    return {
        "emotions_timeseries": daily_emotions_tidy,
        "pendulum_daily": df_pendulum_daily,
        "sensationalism_ranking": df_sensationalism_ranking,
        "emerging_ngrams": df_emerging_ngrams,
    }

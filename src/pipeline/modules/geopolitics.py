"""
Módulo 4: Geopolítico ("De Quién y Dónde se Habla").
Calcula:
1. Extracción de Entidades Nombradas (NER: PER, ORG, LOC) mediante spaCy (es_core_news_lg)
   con limpieza de ruido, preservación de siglas y caché por body_hash.
2. Mapa de Calor Geográfico: Geolocalización exacta de entidades LOC chilenas con catálogo regional.
3. Radar de Protagonistas: Figuras públicas (PER) y organizaciones (ORG) por frecuencia documental
   (conteo único por artículo) y consolidación básica de apellidos.
"""
from __future__ import annotations

import json
import re
import unicodedata
from collections import Counter, defaultdict
from typing import Any
import pandas as pd
import spacy

from src.pipeline.config import CACHE_DIR, DASHBOARD_DIR
from src.pipeline.db import extract_news
from src.pipeline.state import record_module_run

NER_CACHE_FILE = CACHE_DIR / "ner_cache.parquet"

_EDGE_PUNCT_CHARS = ".,;:!?¡¿\"'()[]{}«»—–-_/\\ \t\r\n"
_LOWER_CONNECTORS = {"de", "del", "la", "las", "los", "y", "e", "en", "a", "al"}

# Ruido general, artefactos de scraping y palabras genéricas (comparación case-insensitive)
STOP_ENTITIES_LOWER = {
    "el", "la", "los", "las", "un", "una", "unos", "unas", "este", "esta",
    "gobierno", "estado", "país", "año", "hoy", "ayer", "mañana", "semana",
    "mes", "mundo", "nacional", "internacional", "región", "ciudad", "noticias",
    "chile", "santiago de chile", "américa", "latinoamérica", "europa", "asia",
    "twitter", "facebook", "instagram", "youtube", "tiktok", "whatsapp", "google",
    "publicidad", "press", "emol", "reuters", "efe", "afp", "presupuesto",
    "ejecutivo", "leer más", "ver más",
}

# Sustantivos de cargo, medios o colectivos que spaCy etiqueta erróneamente como PER
NON_PERSON_PER_LOWER = {
    "presidente", "mandatario", "ministro", "ministra", "subsecretario",
    "subsecretaria", "diputado", "diputada", "senador", "senadora",
    "alcalde", "alcaldesa", "gobernador", "gobernadora", "juez", "fiscal",
    "carabinero", "carabineros", "camioneros", "hacienda", "interior",
    "justicia", "salud", "educación", "cámara", "senado", "congreso",
    "cadem", "criteria", "anfp", "pdg", "apec", "fifa", "uci", "faa",
}

# Coordenadas de referencia de las principales ciudades y regiones de Chile
CHILE_LOC_COORDINATES: dict[str, tuple[float, float, str]] = {
    "Santiago": (-33.4489, -70.6693, "Región Metropolitana"),
    "Valparaíso": (-33.0472, -71.6127, "Región de Valparaíso"),
    "Viña del Mar": (-33.0245, -71.5518, "Región de Valparaíso"),
    "Concepción": (-36.8270, -73.0503, "Región del Biobío"),
    "Antofagasta": (-23.6509, -70.3975, "Región de Antofagasta"),
    "Temuco": (-38.7359, -72.5904, "Región de La Araucanía"),
    "La Serena": (-29.9027, -71.2519, "Región de Coquimbo"),
    "Coquimbo": (-29.9533, -71.3436, "Región de Coquimbo"),
    "Iquique": (-20.2307, -70.1357, "Región de Tarapacá"),
    "Arica": (-18.4783, -70.3126, "Región de Arica y Parinacota"),
    "Rancagua": (-34.1708, -70.7444, "Región de O'Higgins"),
    "Talca": (-35.4264, -71.6554, "Región del Maule"),
    "Chillán": (-36.6066, -72.1034, "Región de Ñuble"),
    "Puerto Montt": (-41.4693, -72.9424, "Región de Los Lagos"),
    "Valdivia": (-39.8142, -73.2459, "Región de Los Ríos"),
    "Osorno": (-40.5739, -73.1335, "Región de Los Lagos"),
    "Coyhaique": (-45.5752, -72.0662, "Región de Aysén"),
    "Punta Arenas": (-53.1638, -70.9171, "Región de Magallanes"),
    "Calama": (-22.4544, -68.9294, "Región de Antofagasta"),
    "Copiapó": (-27.3668, -70.3323, "Región de Atacama"),
    "Quilpué": (-33.0489, -71.4428, "Región de Valparaíso"),
    "Curicó": (-34.9828, -71.2394, "Región del Maule"),
    "Los Ángeles": (-37.4697, -72.3537, "Región del Biobío"),
}

# Mapa canónico de coincidencia exacta para ciudades y patrones regionales explícitos
_CHILE_LOC_LOOKUP: dict[str, tuple[float, float, str, str]] = {}
for _city, _coords in CHILE_LOC_COORDINATES.items():
    _city_norm = _city.casefold()
    _info = (_coords[0], _coords[1], _coords[2], _city)
    for _pattern in (
        _city_norm,
        f"región de {_city_norm}",
        f"región del {_city_norm}",
        f"ciudad de {_city_norm}",
        f"comuna de {_city_norm}",
        f"provincia de {_city_norm}",
    ):
        _CHILE_LOC_LOOKUP[_pattern] = _info
_CHILE_LOC_LOOKUP["región metropolitana"] = (-33.4489, -70.6693, "Región Metropolitana", "Santiago")


def _clean_entity_name(raw_text: str) -> str:
    """Normaliza espacios y puntuación de borde preservando siglas cortas en mayúscula."""
    text = raw_text.replace("’", "'").strip(_EDGE_PUNCT_CHARS)
    text = re.sub(r"\s+", " ", text).strip(_EDGE_PUNCT_CHARS)
    if len(text) <= 2 or not any(ch.isalpha() for ch in text):
        return ""
    if any(bad in text.casefold() for bad in ("http", "www.", ":¿", "¿")):
        return ""

    tokens = text.split(" ")
    normalized_tokens: list[str] = []
    for idx, tok in enumerate(tokens):
        if tok.isupper() and tok.isalpha() and 2 <= len(tok) <= 6:
            normalized_tokens.append(tok)
        elif idx > 0 and tok.casefold() in _LOWER_CONNECTORS:
            normalized_tokens.append(tok.casefold())
        elif "'" in tok or "-" in tok:
            # Capitaliza subsegmentos en nombres compuestos como O'Higgins o Asia-Pacífico
            sub = re.split(r"(['-])", tok)
            normalized_tokens.append(
                "".join(part if part in ("'", "-") else part.capitalize() for part in sub)
            )
        else:
            normalized_tokens.append(tok.capitalize())

    return " ".join(normalized_tokens)


def _is_valid_entity(ent_clean: str, label: str) -> bool:
    """Filtra entidades vacías, stopwords generales y falsos positivos por tipo."""
    if not ent_clean or label not in ("PER", "ORG", "LOC"):
        return False
    lowered = ent_clean.casefold()
    if lowered in STOP_ENTITIES_LOWER:
        return False
    if label == "PER" and lowered in NON_PERSON_PER_LOWER:
        return False
    return True


def _fold_key(text: str) -> str:
    """Normaliza a minúsculas sin tildes para comparar variantes ortográficas de nombres."""
    return "".join(
        ch for ch in unicodedata.normalize("NFKD", text.casefold()) if not unicodedata.combining(ch)
    )


def _extract_surname_tokens(full_name: str) -> list[str]:
    """Obtiene posibles apellidos normalizados de un nombre propio multipalabra."""
    tokens = [_fold_key(t) for t in full_name.split() if t.casefold() not in _LOWER_CONNECTORS]
    if len(tokens) < 2:
        return []
    # Último token siempre es apellido; si hay 3+ tokens, el penúltimo suele ser primer apellido
    candidates = [tokens[-1]]
    if len(tokens) >= 3:
        candidates.append(tokens[-2])
    return candidates


def _consolidate_per_surnames(article_per_sets: list[set[str]]) -> list[set[str]]:
    """
    Consolida variantes ortográficas (tildes) y apellidos sueltos (1 palabra) hacia nombres completos:
    1. Correferencia intra-artículo cuando hay un único referente con ese apellido en la nota.
    2. Unificación de variantes con/sin tilde de nombres completos hacia su grafía más frecuente.
    3. Resolución global cuando un nombre completo domina inequívocamente (>=3 docs y >=75%).
    """
    # Paso 1: Correferencia intra-artículo
    resolved_articles: list[set[str]] = []
    for per_set in article_per_sets:
        multi_word = [name for name in per_set if len(name.split()) >= 2]
        surname_map: dict[str, list[str]] = defaultdict(list)
        for full_name in multi_word:
            for s_tok in _extract_surname_tokens(full_name):
                surname_map[s_tok].append(full_name)

        updated: set[str] = set()
        for name in per_set:
            if len(name.split()) == 1:
                matches = surname_map.get(_fold_key(name), [])
                if len(matches) == 1:
                    updated.add(matches[0])
                    continue
            updated.add(name)
        resolved_articles.append(updated)

    # Paso 2: Unificación de variantes diacríticas (ej. Vladímir Putin / Vladimir Putin)
    variant_counts: dict[str, Counter[str]] = defaultdict(Counter)
    for per_set in resolved_articles:
        for name in per_set:
            if len(name.split()) >= 2:
                variant_counts[_fold_key(name)][name] += 1

    canonical_spelling = {
        key: counts.most_common(1)[0][0] for key, counts in variant_counts.items()
    }

    full_name_counts: Counter[str] = Counter()
    normalized_articles: list[set[str]] = []
    for per_set in resolved_articles:
        norm_set: set[str] = set()
        for name in per_set:
            if len(name.split()) >= 2:
                canon = canonical_spelling.get(_fold_key(name), name)
                norm_set.add(canon)
                full_name_counts[canon] += 1
            else:
                norm_set.add(name)
        normalized_articles.append(norm_set)

    # Paso 3: Resolución global sobre nombres completos dominantes
    surname_candidates: dict[str, Counter[str]] = defaultdict(Counter)
    for full_name, cnt in full_name_counts.items():
        for s_tok in _extract_surname_tokens(full_name):
            surname_candidates[s_tok][full_name] += cnt

    dominant_surname_map: dict[str, str] = {}
    for s_tok, cand_counter in surname_candidates.items():
        total = sum(cand_counter.values())
        top_name, top_cnt = cand_counter.most_common(1)[0]
        if top_cnt >= 3 and (top_cnt / total) >= 0.75:
            dominant_surname_map[s_tok] = top_name

    final_articles: list[set[str]] = []
    for per_set in normalized_articles:
        updated = set()
        for name in per_set:
            if len(name.split()) == 1:
                mapped = dominant_surname_map.get(_fold_key(name))
                if mapped:
                    updated.add(mapped)
                    continue
            updated.add(name)
        final_articles.append(updated)

    return final_articles


def _match_chilean_city(loc_name: str) -> tuple[float, float, str, str] | None:
    """Resuelve una entidad LOC a su ciudad canónica chilena sin falsos positivos por subcadena."""
    cleaned = _clean_entity_name(loc_name)
    if not cleaned:
        return None
    return _CHILE_LOC_LOOKUP.get(cleaned.casefold())


def extract_ner_with_cache(
    df: pd.DataFrame,
    max_chars: int = 1000,
    batch_size: int = 256,
    limit: int | None = None,
    force_refresh: bool = False,
) -> pd.DataFrame:
    """
    Extrae entidades nombradas únicas por artículo (PER, ORG, LOC) usando spaCy
    con persistencia incremental por body_hash en Parquet.
    """
    if df.empty:
        return pd.DataFrame()

    df_target = df.copy()
    if limit is not None and limit > 0:
        df_target = df_target.head(limit).copy()

    # Cargar caché existente salvo regeneración forzada
    df_cached = pd.DataFrame()
    cached_hashes: set[str] = set()
    if NER_CACHE_FILE.exists() and not force_refresh:
        try:
            df_cached = pd.read_parquet(NER_CACHE_FILE)
            cached_hashes = set(df_cached["body_hash"].dropna())
        except Exception:
            df_cached = pd.DataFrame()
            cached_hashes = set()

    df_pending = df_target[~df_target["body_hash"].isin(cached_hashes)].copy()

    new_records = []
    if not df_pending.empty:
        # Deshabilitar componentes no necesarios para NER mejora el rendimiento sin afectar doc.ents
        disabled_pipes = ["morphologizer", "parser", "attribute_ruler", "lemmatizer"]
        try:
            nlp = spacy.load("es_core_news_lg", disable=disabled_pipes)
        except Exception:
            nlp = spacy.load("es_core_news_sm", disable=disabled_pipes)

        pending_texts = df_pending["body"].astype(str).str.slice(0, max_chars).tolist()
        pending_hashes = df_pending["body_hash"].tolist()
        pending_ids = df_pending["id"].tolist()
        pending_media = df_pending["media_name"].tolist()
        pending_dates = df_pending["date"].tolist()

        docs = nlp.pipe(pending_texts, batch_size=batch_size, n_process=1)

        for doc, h, item_id, media, d in zip(docs, pending_hashes, pending_ids, pending_media, pending_dates):
            seen_in_doc: set[tuple[str, str]] = set()
            ents_found: list[tuple[str, str]] = []
            for ent in doc.ents:
                ent_clean = _clean_entity_name(ent.text)
                if _is_valid_entity(ent_clean, ent.label_):
                    pair = (ent_clean, ent.label_)
                    if pair not in seen_in_doc:
                        seen_in_doc.add(pair)
                        ents_found.append(pair)

            new_records.append({
                "id": item_id,
                "body_hash": h,
                "media_name": media,
                "date": d,
                "entities_json": json.dumps(ents_found, ensure_ascii=False),
            })

        df_new = pd.DataFrame(new_records)
        if not df_cached.empty and not force_refresh:
            df_combined = pd.concat([df_cached, df_new], ignore_index=True)
            df_combined = df_combined.drop_duplicates(subset=["body_hash"]).reset_index(drop=True)
        else:
            df_combined = df_new

        df_combined.to_parquet(NER_CACHE_FILE, index=False, engine="pyarrow")
        df_cached = df_combined

    df_merged = df_target.merge(df_cached[["body_hash", "entities_json"]], on="body_hash", how="left")
    return df_merged


def calculate_protagonists_and_locations(
    df_with_ner: pd.DataFrame,
    country: str = "chile",
    top_k: int = 30,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """
    Desglosa entities_json con frecuencia documental (máximo 1 mención por artículo) para generar:
    1. Radar de Protagonistas (Top PER y ORG con consolidación básica de apellidos).
    2. Mapa de Calor Geográfico (Localidades chilenas mapeadas con latitud y longitud).
    """
    empty_protagonists = pd.DataFrame(
        columns=["entity", "type", "total_mentions", "dominant_category"]
    )
    empty_locations = pd.DataFrame(
        columns=["city", "region", "latitude", "longitude", "country", "total_mentions"]
    )

    if df_with_ner.empty or "entities_json" not in df_with_ner.columns:
        return empty_protagonists, empty_locations

    article_per_sets: list[set[str]] = []
    org_counter: Counter[str] = Counter()
    loc_city_counter: Counter[tuple[float, float, str, str]] = Counter()

    for _, row in df_with_ner.iterrows():
        raw_json = row.get("entities_json")
        if not raw_json or not isinstance(raw_json, str):
            continue
        try:
            ents = json.loads(raw_json)
        except Exception:
            continue

        doc_per: set[str] = set()
        doc_org: set[str] = set()
        doc_cities: set[tuple[float, float, str, str]] = set()

        for ent_name, label in ents:
            cleaned = _clean_entity_name(str(ent_name))
            if not _is_valid_entity(cleaned, str(label)):
                continue
            if label == "PER":
                doc_per.add(cleaned)
            elif label == "ORG":
                doc_org.add(cleaned)
            elif label == "LOC":
                matched = _match_chilean_city(cleaned)
                if matched:
                    doc_cities.add(matched)

        article_per_sets.append(doc_per)
        for org_name in doc_org:
            org_counter[org_name] += 1
        for city_info in doc_cities:
            loc_city_counter[city_info] += 1

    # Consolidación de apellidos y conteo documental de PER
    consolidated_per_sets = _consolidate_per_surnames(article_per_sets)
    per_counter: Counter[str] = Counter()
    for per_set in consolidated_per_sets:
        for person_name in per_set:
            per_counter[person_name] += 1

    # 1. Radar de Protagonistas (valores canónicos 'PER' y 'ORG')
    protagonists_records = []
    for ent, count in per_counter.most_common(top_k):
        protagonists_records.append({
            "entity": ent,
            "type": "PER",
            "total_mentions": int(count),
            "dominant_category": "Líder / Político / Figura Pública",
        })
    for ent, count in org_counter.most_common(top_k):
        protagonists_records.append({
            "entity": ent,
            "type": "ORG",
            "total_mentions": int(count),
            "dominant_category": "Institución / Empresa / Colectivo",
        })

    df_protagonists = (
        pd.DataFrame(protagonists_records) if protagonists_records else empty_protagonists
    )

    # 2. Mapa de Calor Geográfico (todas las localidades chilenas mapeadas, sin recorte previo)
    loc_records = [
        {
            "city": standard_name,
            "region": region,
            "latitude": lat,
            "longitude": lon,
            "country": country,
            "total_mentions": int(count),
        }
        for (lat, lon, region, standard_name), count in loc_city_counter.most_common()
    ]

    df_locations = (
        pd.DataFrame(loc_records)
        .sort_values("total_mentions", ascending=False)
        .reset_index(drop=True)
        if loc_records
        else empty_locations
    )

    return df_protagonists, df_locations


def process_geopolitics(
    df: pd.DataFrame | None = None,
    country: str = "chile",
    days: int = 7,
    limit_ner: int | None = None,
    batch_size: int = 256,
    force_refresh_ner: bool = False,
) -> dict[str, Any]:
    """
    Función orquestadora principal del Módulo 4.
    Ejecuta el pipeline NER y genera los datasets de protagonistas y geolocalización.
    """
    if df is None:
        df = extract_news(country=country, days=days)

    df_with_ner = extract_ner_with_cache(
        df,
        batch_size=batch_size,
        limit=limit_ner,
        force_refresh=force_refresh_ner,
    )

    df_protagonists, df_locations = calculate_protagonists_and_locations(df_with_ner, country=country)

    df_protagonists.to_parquet(DASHBOARD_DIR / "geopolitics_protagonists.parquet", index=False)
    df_locations.to_parquet(DASHBOARD_DIR / "geopolitics_locations.parquet", index=False)

    record_module_run(
        country=country,
        module_name="geopolitics",
        status="success",
        records_processed=len(df),
        metadata={
            "protagonists_count": len(df_protagonists),
            "locations_mapped": len(df_locations),
        },
    )

    return {
        "protagonists": df_protagonists,
        "locations": df_locations,
    }

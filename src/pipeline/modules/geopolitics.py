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

from src.pipeline.config import CACHE_DIR, get_dashboard_dir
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

# Nombres de países a excluir de PER/ORG para evitar ruido sin bloquear LOC
_COUNTRY_NAMES_LOWER = {
    "chile", "argentina", "bolivia", "colombia", "costa rica", "ecuador",
    "españa", "espana", "estados unidos", "eeuu", "ee.uu.", "guatemala",
    "méxico", "mexico", "nicaragua", "panamá", "panama", "perú", "peru",
    "uruguay", "venezuela", "santiago de chile",
}

# Coordenadas de referencia de las principales ciudades y regiones por país
COUNTRY_LOC_COORDINATES: dict[str, dict[str, tuple[float, float, str]]] = {
    "chile": {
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
    },
    "argentina": {
        "Buenos Aires": (-34.6037, -58.3816, "CABA / Buenos Aires"),
        "Córdoba": (-31.4201, -64.1888, "Provincia de Córdoba"),
        "Rosario": (-32.9442, -60.6505, "Provincia de Santa Fe"),
        "Mendoza": (-32.8895, -68.8458, "Provincia de Mendoza"),
        "La Plata": (-34.9205, -57.9536, "Provincia de Buenos Aires"),
        "Tucumán": (-26.8083, -65.2176, "Provincia de Tucumán"),
        "Mar del Plata": (-38.0055, -57.5426, "Provincia de Buenos Aires"),
        "Salta": (-24.7821, -65.4232, "Provincia de Salta"),
        "Santa Fe": (-31.6107, -60.6973, "Provincia de Santa Fe"),
        "San Juan": (-31.5375, -68.5364, "Provincia de San Juan"),
        "Neuquén": (-38.9516, -68.0591, "Provincia de Neuquén"),
        "Corrientes": (-27.4692, -58.8306, "Provincia de Corrientes"),
        "Bahía Blanca": (-38.7183, -62.2663, "Provincia de Buenos Aires"),
        "Posadas": (-27.3621, -55.9009, "Provincia de Misiones"),
        "Bariloche": (-41.1335, -71.3103, "Provincia de Río Negro"),
        "Ushuaia": (-54.8019, -68.3030, "Tierra del Fuego"),
    },
    "bolivia": {
        "La Paz": (-16.4897, -68.1193, "Departamento de La Paz"),
        "Santa Cruz": (-17.7833, -63.1821, "Departamento de Santa Cruz"),
        "Cochabamba": (-17.3895, -66.1568, "Departamento de Cochabamba"),
        "Sucre": (-19.0196, -65.2619, "Departamento de Chuquisaca"),
        "Oruro": (-17.9833, -67.1500, "Departamento de Oruro"),
        "Tarija": (-21.5355, -64.7296, "Departamento de Tarija"),
        "Potosí": (-19.5836, -65.7531, "Departamento de Potosí"),
        "El Alto": (-16.5049, -68.1633, "Departamento de La Paz"),
    },
    "colombia": {
        "Bogotá": (4.7110, -74.0721, "Cundinamarca / Distrito Capital"),
        "Medellín": (6.2442, -75.5812, "Antioquia"),
        "Cali": (3.4516, -76.5320, "Valle del Cauca"),
        "Barranquilla": (10.9685, -74.7813, "Atlántico"),
        "Cartagena": (10.3910, -75.4794, "Bolívar"),
        "Bucaramanga": (7.1193, -73.1227, "Santander"),
        "Pereira": (4.8133, -75.6961, "Risaralda"),
        "Santa Marta": (11.2408, -74.1990, "Magdalena"),
        "Cúcuta": (7.8939, -72.5078, "Norte de Santander"),
        "Manizales": (5.0703, -75.5138, "Caldas"),
    },
    "costa_rica": {
        "San José": (9.9281, -84.0907, "Provincia de San José"),
        "Alajuela": (10.0162, -84.2116, "Provincia de Alajuela"),
        "Cartago": (9.8644, -83.9194, "Provincia de Cartago"),
        "Heredia": (10.0024, -84.1165, "Provincia de Heredia"),
        "Liberia": (10.6350, -85.4377, "Provincia de Guanacaste"),
        "Puntarenas": (9.9762, -84.8384, "Provincia de Puntarenas"),
        "Limón": (9.9907, -83.0360, "Provincia de Limón"),
    },
    "ecuador": {
        "Quito": (-0.1807, -78.4678, "Pichincha"),
        "Guayaquil": (-2.1894, -79.8891, "Guayas"),
        "Cuenca": (-2.9001, -79.0059, "Azuay"),
        "Manta": (-0.9677, -80.7089, "Manabí"),
        "Ambato": (-1.2543, -78.6229, "Tungurahua"),
        "Machala": (-3.2581, -79.9554, "El Oro"),
        "Loja": (-3.9931, -79.2042, "Loja"),
        "Portoviejo": (-1.0546, -80.4544, "Manabí"),
    },
    "espana": {
        "Madrid": (40.4168, -3.7038, "Comunidad de Madrid"),
        "Barcelona": (41.3851, 2.1734, "Cataluña"),
        "Valencia": (39.4699, -0.3763, "Comunidad Valenciana"),
        "Sevilla": (37.3891, -5.9845, "Andalucía"),
        "Zaragoza": (41.6488, -0.8891, "Aragón"),
        "Málaga": (36.7213, -4.4214, "Andalucía"),
        "Bilbao": (43.2630, -2.9350, "País Vasco"),
        "Murcia": (37.9922, -1.1307, "Región de Murcia"),
        "Palma": (39.5696, 2.6502, "Islas Baleares"),
        "Alicante": (38.3452, -0.4810, "Comunidad Valenciana"),
        "Córdoba": (37.8882, -4.7794, "Andalucía"),
        "Valladolid": (41.6523, -4.7245, "Castilla y León"),
        "Vigo": (42.2406, -8.7207, "Galicia"),
        "Granada": (37.1773, -3.5986, "Andalucía"),
    },
    "estados_unidos": {
        "Nueva York": (40.7128, -74.0060, "Estado de Nueva York"),
        "Los Ángeles": (34.0522, -118.2437, "California"),
        "Miami": (25.7617, -80.1918, "Florida"),
        "Washington": (38.9072, -77.0369, "Distrito de Columbia"),
        "Chicago": (41.8781, -87.6298, "Illinois"),
        "Houston": (29.7604, -95.3698, "Texas"),
        "Dallas": (32.7767, -96.7970, "Texas"),
        "San Francisco": (37.7749, -122.4194, "California"),
        "Boston": (42.3601, -71.0589, "Massachusetts"),
        "Atlanta": (33.7490, -84.3880, "Georgia"),
        "Phoenix": (33.4484, -112.0740, "Arizona"),
        "California": (36.7783, -119.4179, "California"),
        "Texas": (31.9686, -99.9018, "Texas"),
        "Florida": (27.6648, -81.5158, "Florida"),
    },
    "guatemala": {
        "Ciudad de Guatemala": (14.6349, -90.5069, "Departamento de Guatemala"),
        "Quetzaltenango": (14.8333, -91.5167, "Departamento de Quetzaltenango"),
        "Antigua Guatemala": (14.5586, -90.7295, "Sacatepéquez"),
        "Escuintla": (14.3050, -90.7850, "Departamento de Escuintla"),
        "Huehuetenango": (15.3197, -91.4708, "Departamento de Huehuetenango"),
        "Cobán": (15.4722, -90.3708, "Alta Verapaz"),
    },
    "mexico": {
        "Ciudad de México": (19.4326, -99.1332, "Ciudad de México"),
        "Guadalajara": (20.6597, -103.3496, "Jalisco"),
        "Monterrey": (25.6866, -100.3161, "Nuevo León"),
        "Puebla": (19.0414, -98.2063, "Puebla"),
        "Tijuana": (32.5149, -117.0382, "Baja California"),
        "León": (21.1221, -101.6820, "Guanajuato"),
        "Cancún": (21.1619, -86.8515, "Quintana Roo"),
        "Mérida": (20.9674, -89.5926, "Yucatán"),
        "Querétaro": (20.5888, -100.3899, "Querétaro"),
        "Toluca": (19.2826, -99.6557, "Estado de México"),
        "Chihuahua": (28.6330, -106.0691, "Chihuahua"),
        "Veracruz": (19.1738, -96.1342, "Veracruz"),
        "Oaxaca": (17.0732, -96.7266, "Oaxaca"),
        "Sinaloa": (24.8091, -107.3940, "Sinaloa"),
    },
    "nicaragua": {
        "Managua": (12.1150, -86.2362, "Departamento de Managua"),
        "León": (12.4379, -86.8780, "Departamento de León"),
        "Granada": (11.9344, -85.9560, "Departamento de Granada"),
        "Masaya": (11.9744, -86.0942, "Departamento de Masaya"),
        "Estelí": (13.0918, -86.3538, "Departamento de Estelí"),
        "Matagalpa": (12.9256, -85.9175, "Departamento de Matagalpa"),
    },
    "panama": {
        "Ciudad de Panamá": (8.9824, -79.5199, "Provincia de Panamá"),
        "Colón": (9.3545, -79.9001, "Provincia de Colón"),
        "David": (8.4273, -82.4309, "Chiriquí"),
        "Santiago": (8.1000, -80.9833, "Veraguas"),
        "Chitré": (7.9614, -80.4294, "Herrera"),
    },
    "peru": {
        "Lima": (-12.0464, -77.0428, "Lima Metropolitana"),
        "Arequipa": (-16.4090, -71.5375, "Departamento de Arequipa"),
        "Trujillo": (-8.1116, -79.0288, "La Libertad"),
        "Cusco": (-13.5319, -71.9675, "Departamento del Cusco"),
        "Chiclayo": (-6.7714, -79.8409, "Lambayeque"),
        "Piura": (-5.1945, -80.6328, "Departamento de Piura"),
        "Iquitos": (-3.7437, -73.2516, "Loreto"),
        "Huancayo": (-12.0651, -75.2049, "Junín"),
        "Tacna": (-18.0146, -70.2536, "Departamento de Tacna"),
        "Callao": (-12.0566, -77.1181, "Provincia Constitucional del Callao"),
    },
    "uruguay": {
        "Montevideo": (-34.9011, -56.1645, "Departamento de Montevideo"),
        "Punta del Este": (-34.9632, -54.9439, "Maldonado"),
        "Salto": (-31.3833, -57.9667, "Departamento de Salto"),
        "Paysandú": (-32.3214, -58.0756, "Departamento de Paysandú"),
        "Maldonado": (-34.9089, -54.9583, "Departamento de Maldonado"),
        "Colonia": (-34.4626, -57.8397, "Departamento de Colonia"),
        "Canelones": (-34.5228, -56.2778, "Departamento de Canelones"),
    },
    "venezuela": {
        "Caracas": (10.4806, -66.9036, "Distrito Capital"),
        "Maracaibo": (10.6666, -71.6125, "Zulia"),
        "Valencia": (10.1620, -68.0077, "Carabobo"),
        "Barquisimeto": (10.0678, -69.3474, "Lara"),
        "Maracay": (10.2353, -67.5911, "Aragua"),
        "Puerto La Cruz": (10.2140, -64.6328, "Anzoátegui"),
        "Mérida": (8.5897, -71.1561, "Mérida"),
        "San Cristóbal": (7.7669, -72.2250, "Táchira"),
    },
}

# Alias retrospectivo y catálogo explícito de sinónimos regionales por país
CHILE_LOC_COORDINATES = COUNTRY_LOC_COORDINATES["chile"]

_COUNTRY_CITY_ALIASES: dict[str, dict[str, str]] = {
    "chile": {"región metropolitana": "Santiago"},
    "argentina": {
        "caba": "Buenos Aires",
        "capital federal": "Buenos Aires",
        "ciudad autónoma de buenos aires": "Buenos Aires",
        "amba": "Buenos Aires",
        "san miguel de tucumán": "Tucumán",
        "san carlos de bariloche": "Bariloche",
    },
    "mexico": {
        "cdmx": "Ciudad de México",
        "df": "Ciudad de México",
        "distrito federal": "Ciudad de México",
    },
    "estados_unidos": {
        "new york": "Nueva York",
        "nyc": "Nueva York",
        "washington d.c": "Washington",
        "washington dc": "Washington",
    },
    "guatemala": {"guatemala": "Ciudad de Guatemala"},
    "panama": {"panamá": "Ciudad de Panamá", "panama": "Ciudad de Panamá"},
    "peru": {"cuzco": "Cusco"},
    "colombia": {"bogota": "Bogotá", "medellin": "Medellín"},
}


def _build_loc_lookup(country: str) -> dict[str, tuple[float, float, str, str]]:
    """Construye el mapa canónico de localidades aislado para el país solicitado."""
    country_key = country.lower().strip()
    city_map = COUNTRY_LOC_COORDINATES.get(country_key, {})
    lookup: dict[str, tuple[float, float, str, str]] = {}

    for city, coords in city_map.items():
        city_norm = city.casefold()
        info = (coords[0], coords[1], coords[2], city)
        for pattern in (
            city_norm,
            f"región de {city_norm}",
            f"región del {city_norm}",
            f"provincia de {city_norm}",
            f"estado de {city_norm}",
            f"departamento de {city_norm}",
            f"departamento del {city_norm}",
            f"ciudad de {city_norm}",
            f"comuna de {city_norm}",
            f"municipio de {city_norm}",
        ):
            lookup[pattern] = info

    for alias_key, canonical_city in _COUNTRY_CITY_ALIASES.get(country_key, {}).items():
        if canonical_city in city_map:
            coords = city_map[canonical_city]
            lookup[alias_key.casefold()] = (coords[0], coords[1], coords[2], canonical_city)

    return lookup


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
    if label in ("PER", "ORG") and lowered in _COUNTRY_NAMES_LOWER:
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


def _match_country_city(
    loc_name: str,
    loc_lookup: dict[str, tuple[float, float, str, str]],
) -> tuple[float, float, str, str] | None:
    """Resuelve una entidad LOC a su ciudad canónica del país activo sin falsos positivos por subcadena."""
    cleaned = _clean_entity_name(loc_name)
    if not cleaned:
        return None
    return loc_lookup.get(cleaned.casefold())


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
    country_loc_lookup = _build_loc_lookup(country)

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
                matched = _match_country_city(cleaned, country_loc_lookup)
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

    out_dir = get_dashboard_dir(country)
    df_protagonists.to_parquet(out_dir / "geopolitics_protagonists.parquet", index=False)
    df_locations.to_parquet(out_dir / "geopolitics_locations.parquet", index=False)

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

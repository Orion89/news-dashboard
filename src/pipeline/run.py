"""
Orquestador CLI principal para el pipeline de procesamiento de datos del News Dashboard.
Permite ejecutar todo el pipeline o submódulos individuales para uno o varios países.
"""
from __future__ import annotations

import os

# Prevenir colisión de OpenMP runtime en Windows antes de importar torch o numpy
os.environ["KMP_DUPLICATE_LIB_OK"] = "TRUE"

import argparse
import sys
import time
from typing import Sequence
import torch

from src.pipeline.config import AVAILABLE_COUNTRIES, DEFAULT_COUNTRY, DEFAULT_WINDOW_DAYS
from src.pipeline.db import extract_news
from src.pipeline.export import (
    generate_countries_index,
    generate_manifest,
    print_dashboard_catalog,
    verify_dashboard_integrity,
)
from src.pipeline.modules.authorship import process_authorship
from src.pipeline.modules.geopolitics import process_geopolitics
from src.pipeline.modules.pulse import process_pulse
from src.pipeline.modules.quality import process_quality
from src.pipeline.modules.tone import process_tone
from src.pipeline.state import record_module_run


def get_hardware_info() -> str:
    """Detecta el dispositivo de aceleración de hardware disponible."""
    if torch.cuda.is_available():
        device_name = torch.cuda.get_device_name(0)
        return f"CUDA Acelerado ({device_name})"
    return "CPU (Sin aceleración CUDA)"


def _resolve_countries(country_arg: str | Sequence[str]) -> list[str]:
    """Expande 'all' o una secuencia de países a claves válidas normalizadas."""
    raw_list = [country_arg] if isinstance(country_arg, str) else list(country_arg)
    normalized = [c.lower().strip() for c in raw_list if c.strip()]
    if "all" in normalized:
        return list(AVAILABLE_COUNTRIES.keys())
    # Preservar orden eliminando duplicados
    return list(dict.fromkeys(normalized))


def _run_single_country(
    country_key: str,
    days: int,
    module: str,
    force_refresh: bool,
    use_cache: bool,
    limit_nlp: int | None,
    batch_size: int,
    verify: bool,
    hw_info: str,
) -> int:
    """Ejecuta el pipeline para un único país aislado en data/dashboard/<country>/."""
    start_total = time.time()

    print("=" * 80)
    print("NEWS DASHBOARD DATA PIPELINE - ORQUESTADOR")
    print(f"País: {country_key.upper()} | Ventana: {days} días | Módulo: {module.upper()} | Hardware: {hw_info}")
    print("=" * 80)

    if module == "export":
        manifest = generate_manifest(country=country_key, days=days)
        print_dashboard_catalog(manifest, country=country_key)
        is_valid, errors = verify_dashboard_integrity(country=country_key)
        if not is_valid:
            print("[ADVERTENCIA] Errores de integridad detectados:")
            for err in errors:
                print(f"  - {err}")
            return 1
        return 0

    t0 = time.time()
    effective_use_cache = use_cache and not force_refresh
    source_desc = "caché local" if effective_use_cache else "PostgreSQL en vivo"
    print(f"\n[1/6] Extrayendo datos sanitizados para {country_key} ({days} días, fuente: {source_desc})...")
    try:
        df = extract_news(
            country=country_key,
            days=days,
            force_refresh=force_refresh,
            use_cache=effective_use_cache,
        )
    except Exception as e:
        print(f"  ✗ Error en la extracción ({source_desc}): {e}")
        if not effective_use_cache:
            print("  ℹ Si deseas reprocesar sin conexión a PostgreSQL, ejecuta con --use-cache.")
        return 1

    if df.empty:
        print(f"  ⚠ [OMITIDO] No se encontraron noticias válidas para '{country_key}' en los últimos {days} días.")
        return 0

    print(f"  ✓ Datos cargados: {len(df):,} noticias ({df['media_name'].nunique()} dominios base, {time.time() - t0:.2f}s)")

    modules_to_run = (
        ["pulse", "quality", "authorship", "tone", "geopolitics"]
        if module == "all"
        else [module]
    )

    execution_stats: dict[str, float] = {}

    if "pulse" in modules_to_run:
        t_mod = time.time()
        print("\n[2/6] Ejecutando Módulo 1: El Pulso (Volumen, Velocidad, Sindicación, Longitud)...")
        try:
            pulse_res = process_pulse(df=df, country=country_key, days=days)
            kpis = pulse_res["kpis"]
            execution_stats["pulse"] = time.time() - t_mod
            print(f"  ✓ Pulso completado ({execution_stats['pulse']:.2f}s)")
            print(f"    - Volumen 24h: {kpis['recent_24h_volume']} (Delta: {kpis['delta_24h_pct']}%)")
            print(f"    - Tasa Sindicación: {kpis['syndication_rate_pct']}% ({kpis['syndicated_articles_count']} cables)")
        except Exception as e:
            print(f"  ✗ Error en El Pulso: {e}")
            return 1

    if "quality" in modules_to_run:
        t_mod = time.time()
        print("\n[3/6] Ejecutando Módulo 5: Calidad de Datos y Salud de Fuentes...")
        try:
            qual_res = process_quality(df=df, country=country_key, days=days)
            summary = qual_res["summary"]
            execution_stats["quality"] = time.time() - t_mod
            print(f"  ✓ Calidad completada ({execution_stats['quality']:.2f}s)")
            print(f"    - Fuentes evaluadas: {summary['total_sources_evaluated']} (Score: {summary['health_score_pct']}%)")
            print(f"    - Semáforo: Verde={summary['sources_green']} | Amarillo={summary['sources_yellow']} | Rojo={summary['sources_red']}")
        except Exception as e:
            print(f"  ✗ Error en Calidad: {e}")
            return 1

    if "authorship" in modules_to_run:
        t_mod = time.time()
        print("\n[4/6] Ejecutando Módulo 3: Autoría y Complejidad (Sankey, Género, INFLESZ, POS)...")
        try:
            auth_res = process_authorship(df=df, country=country_key, days=days)
            g_kpis = auth_res["gender_kpis"]
            execution_stats["authorship"] = time.time() - t_mod
            print(f"  ✓ Autoría completada ({execution_stats['authorship']:.2f}s)")
            print(f"    - Notas firmadas: {g_kpis['signed_pct']}% | Participación femenina: {g_kpis['female_ratio_pct']}%")
            print(f"    - Medios con legibilidad evaluada: {len(auth_res['readability'])}")
        except Exception as e:
            print(f"  ✗ Error en Autoría: {e}")
            return 1

    if "tone" in modules_to_run:
        t_mod = time.time()
        print(f"\n[5/6] Ejecutando Módulo 2: El Tono (Emociones RoBERTuito, Péndulo, Sensacionalismo, N-gramas)...")
        try:
            tone_res = process_tone(
                df=df,
                country=country_key,
                days=days,
                limit_emotions=limit_nlp,
                batch_size=batch_size,
            )
            execution_stats["tone"] = time.time() - t_mod
            print(f"  ✓ Tono completado ({execution_stats['tone']:.2f}s)")
            print(f"    - Trending topics detectados: {len(tone_res['emerging_ngrams'])}")
            print(f"    - Medios en ranking de sensacionalismo: {len(tone_res['sensationalism_ranking'])}")
        except Exception as e:
            print(f"  ✗ Error en El Tono: {e}")
            return 1

    if "geopolitics" in modules_to_run:
        t_mod = time.time()
        print(f"\n[6/6] Ejecutando Módulo 4: Geopolítico (NER spaCy, Localidades, Protagonistas)...")
        try:
            geo_res = process_geopolitics(
                df=df,
                country=country_key,
                days=days,
                limit_ner=limit_nlp,
                batch_size=batch_size,
                force_refresh_ner=force_refresh,
            )
            execution_stats["geopolitics"] = time.time() - t_mod
            print(f"  ✓ Geopolítico completado ({execution_stats['geopolitics']:.2f}s)")
            print(f"    - Protagonistas catalogados: {len(geo_res['protagonists'])}")
            print(f"    - Localidades georreferenciadas: {len(geo_res['locations'])}")
        except Exception as e:
            print(f"  ✗ Error en Geopolítico: {e}")
            return 1

    print(f"\n[Compilando catálogo y manifiesto de datos para {country_key.upper()}...]")
    manifest = generate_manifest(country=country_key, days=days)
    record_module_run(
        country=country_key,
        module_name="pipeline_full",
        status="success",
        records_processed=len(df),
        metadata={
            "days": days,
            "modules_executed": modules_to_run,
            "total_size_kb": manifest["total_size_kb"],
            "total_elapsed_seconds": round(time.time() - start_total, 2),
        },
    )

    if verify:
        is_valid, errors = verify_dashboard_integrity(country=country_key)
        if not is_valid:
            print("[ADVERTENCIA] Errores en la verificación de integridad:")
            for err in errors:
                print(f"  - {err}")
        else:
            print("  ✓ Integridad 100% verificada para todos los datasets del dashboard.")

    print_dashboard_catalog(manifest, country=country_key)
    total_time = time.time() - start_total
    print(f"\nPAÍS '{country_key.upper()}' FINALIZADO CON ÉXITO EN {total_time:.2f} SEGUNDOS.")
    print("=" * 80)
    return 0


def run_pipeline(
    country: str | Sequence[str] = DEFAULT_COUNTRY,
    days: int = DEFAULT_WINDOW_DAYS,
    module: str = "all",
    force_refresh: bool = False,
    use_cache: bool = False,
    limit_nlp: int | None = None,
    batch_size: int = 256,
    verify: bool = True,
) -> int:
    """
    Ejecuta el pipeline de procesamiento para uno o varios países (o 'all').
    Retorna 0 si todos los países solicitados finalizaron sin error, o != 0 si hubo fallos.
    """
    countries = _resolve_countries(country)
    invalid = [c for c in countries if c not in AVAILABLE_COUNTRIES]
    if invalid:
        print(f"[ERROR] Países no válidos: {invalid}. Opciones: {list(AVAILABLE_COUNTRIES.keys())}")
        return 1

    hw_info = get_hardware_info()
    overall_exit = 0

    for country_key in countries:
        code = _run_single_country(
            country_key=country_key,
            days=days,
            module=module,
            force_refresh=force_refresh,
            use_cache=use_cache,
            limit_nlp=limit_nlp,
            batch_size=batch_size,
            verify=verify,
            hw_info=hw_info,
        )
        if code != 0:
            overall_exit = code

    # Actualizar índice maestro multi-país en data/dashboard/countries_index.json
    index_data = generate_countries_index()
    print(f"\n[Índice Multi-País] Países disponibles en dashboard: {[c['code'] for c in index_data['countries']]}")
    return overall_exit


def main() -> None:
    """Punto de entrada de línea de comandos."""
    parser = argparse.ArgumentParser(
        description="Orquestador CLI para el procesamiento de datos del News Dashboard."
    )
    parser.add_argument(
        "--country",
        nargs="+",
        default=[DEFAULT_COUNTRY],
        help=f"Uno o más países a procesar (o 'all'). Por defecto: {DEFAULT_COUNTRY}.",
    )
    parser.add_argument(
        "--days",
        type=int,
        default=DEFAULT_WINDOW_DAYS,
        help=f"Ventana de días a analizar. Por defecto: {DEFAULT_WINDOW_DAYS}.",
    )
    parser.add_argument(
        "--module",
        choices=["all", "pulse", "quality", "authorship", "tone", "geopolitics", "export"],
        default="all",
        help="Módulo específico a ejecutar (o 'all' para el flujo completo).",
    )
    parser.add_argument(
        "--use-cache",
        action="store_true",
        help="Reutiliza la caché cruda local (data/raw_cache/) sin consultar PostgreSQL.",
    )
    parser.add_argument(
        "--force-refresh",
        action="store_true",
        help="Fuerza la re-extracción desde PostgreSQL (comportamiento activo por defecto).",
    )
    parser.add_argument(
        "--limit-nlp",
        type=int,
        default=None,
        help="Límite opcional de noticias para inferencia pesada (útil para pruebas rápidas).",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=256,
        help="Tamaño de lote para modelos de Deep Learning (PySentimiento y spaCy).",
    )
    parser.add_argument(
        "--no-verify",
        action="store_true",
        help="Omite la verificación final de integridad de datasets.",
    )

    args = parser.parse_args()

    exit_code = run_pipeline(
        country=args.country,
        days=args.days,
        module=args.module,
        force_refresh=args.force_refresh,
        use_cache=args.use_cache,
        limit_nlp=args.limit_nlp,
        batch_size=args.batch_size,
        verify=not args.no_verify,
    )
    sys.exit(exit_code)


if __name__ == "__main__":
    main()

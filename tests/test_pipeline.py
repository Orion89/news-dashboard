"""
Pruebas automatizadas de consistencia, configuración, estado y módulos analíticos.
Utiliza el módulo estándar unittest.
"""
import unittest
from pathlib import Path
import pandas as pd

from src.pipeline.config import (
    AVAILABLE_COUNTRIES,
    CACHE_DIR,
    DASHBOARD_DIR,
    RAW_CACHE_DIR,
    get_dashboard_dir,
)
from src.pipeline.state import (
    load_state,
    record_module_run,
    get_module_status,
)
from src.pipeline.db import (
    get_duckdb_connection,
    get_latest_valid_date,
    extract_news,
    normalize_base_domain,
)
from src.pipeline.modules.pulse import (
    process_pulse,
    calculate_volume_and_deltas,
    calculate_hourly_velocity,
    calculate_syndication,
    calculate_length_anomalies,
)
from src.pipeline.modules.quality import (
    process_quality,
    calculate_corpus_integrity,
    calculate_source_health,
)
from src.pipeline.modules.authorship import (
    process_authorship,
    calculate_authorship_and_gender,
    calculate_readability,
    calculate_discourse_pos,
)
from src.pipeline.modules.tone import (
    process_tone,
    extract_emotions_with_cache,
    calculate_temporal_pendulum,
    calculate_sensationalism_index,
    calculate_emerging_ngrams,
)
from src.pipeline.modules.geopolitics import (
    process_geopolitics,
    extract_ner_with_cache,
    calculate_protagonists_and_locations,
)
from src.pipeline.export import (
    generate_countries_index,
    generate_manifest,
    verify_dashboard_integrity,
    REQUIRED_DATASETS,
)
from src.pipeline.run import run_pipeline


class TestPipeline(unittest.TestCase):

    def test_directory_structure(self):
        """Valida que los directorios esenciales existan."""
        self.assertTrue(RAW_CACHE_DIR.exists())
        self.assertTrue(CACHE_DIR.exists())
        self.assertTrue(DASHBOARD_DIR.exists())

    def test_state_management(self):
        """Valida el ciclo de vida de registro y lectura de checkpoints de ejecución."""
        test_country = "test_country"
        test_module = "test_module"

        record_module_run(
            country=test_country,
            module_name=test_module,
            status="success",
            records_processed=42,
            metadata={"note": "unit_test"},
        )

        status = get_module_status(test_country, test_module)
        self.assertIsNotNone(status)
        self.assertEqual(status["status"], "success")
        self.assertEqual(status["records_processed"], 42)

    def test_db_connection_and_date_sanitization(self):
        """Valida que la conexión a PostgreSQL funcione y descarte fechas corruptas."""
        con = get_duckdb_connection()
        try:
            latest_date = get_latest_valid_date(con, "news_chile")
            self.assertIsNotNone(latest_date)
            self.assertTrue(latest_date.startswith("202"))
        finally:
            con.close()

    def test_extract_news_sanitized_and_cached(self):
        """Valida normalización a dominio base y carga cacheada/fresca sanitizada."""
        self.assertEqual(normalize_base_domain("www.meganoticias.cl/shorts"), "meganoticias.cl")
        self.assertEqual(normalize_base_domain("https://seguro.adnradio.cl/desconectar"), "adnradio.cl")
        self.assertEqual(normalize_base_domain("diariotalca.cl/bienesnacionales"), "diariotalca.cl")

        df = extract_news(country="chile", days=7, use_cache=True)

        self.assertIsInstance(df, pd.DataFrame)
        self.assertGreater(len(df), 0)
        self.assertIn("body_hash", df.columns)
        self.assertEqual(df["body_hash"].duplicated().sum(), 0)
        self.assertFalse(df["media_name"].str.contains("/").any())

        cache_file = RAW_CACHE_DIR / "chile_7d.parquet"
        self.assertTrue(cache_file.exists())

    def test_pulse_module(self):
        """Valida la ejecución y consistencia del Módulo 1 (El Pulso)."""
        df = extract_news(country="chile", days=7, use_cache=True)
        results = process_pulse(df=df, country="chile", days=7)

        # 1. Validar KPIs
        kpis = results["kpis"]
        self.assertIn("recent_24h_volume", kpis)
        self.assertIn("delta_24h_pct", kpis)
        self.assertIn("syndication_rate_pct", kpis)
        self.assertGreater(kpis["recent_24h_volume"], 0)

        # 2. Validar velocidad horaria
        df_hourly = results["hourly_overall"]
        self.assertFalse(df_hourly.empty)
        self.assertIn("is_peak", df_hourly.columns)
        self.assertIn("news_count", df_hourly.columns)

        # 3. Validar archivos en data/dashboard/chile/
        chile_dir = get_dashboard_dir("chile")
        self.assertTrue((chile_dir / "pulse_kpis.parquet").exists())
        self.assertTrue((chile_dir / "pulse_hourly_velocity.parquet").exists())
        self.assertTrue((chile_dir / "pulse_hourly_top_media.parquet").exists())
        self.assertTrue((chile_dir / "pulse_syndication_by_media.parquet").exists())
        self.assertTrue((chile_dir / "pulse_length_anomalies.parquet").exists())

    def test_quality_module(self):
        """Valida la ejecución y consistencia del Módulo 5 (Calidad de Datos)."""
        df = extract_news(country="chile", days=7, use_cache=True)
        results = process_quality(df=df, country="chile", days=7)

        # 1. Validar integridad
        df_integ = results["integrity"]
        self.assertFalse(df_integ.empty)
        self.assertIn("null_pct", df_integ.columns)

        # 2. Validar salud de fuentes (semáforo)
        df_sources = results["sources_health"]
        self.assertFalse(df_sources.empty)
        self.assertIn("status", df_sources.columns)

        # 3. Validar archivos en data/dashboard/chile/
        chile_dir = get_dashboard_dir("chile")
        self.assertTrue((chile_dir / "quality_corpus_integrity.parquet").exists())
        self.assertTrue((chile_dir / "quality_sources_health.parquet").exists())
        self.assertTrue((chile_dir / "quality_summary.parquet").exists())

    def test_authorship_module(self):
        """Valida la ejecución y consistencia del Módulo 3 (Autoría y Complejidad)."""
        df = extract_news(country="chile", days=7, use_cache=True)
        results = process_authorship(df=df, country="chile", days=7)

        # 1. Validar Sankey
        sankey = results["sankey"]
        self.assertEqual(len(sankey["nodes"]), 7)
        self.assertEqual(len(sankey["links"]), 6)

        # 2. Validar archivos en data/dashboard/chile/
        chile_dir = get_dashboard_dir("chile")
        self.assertTrue((chile_dir / "authorship_sankey.json").exists())
        self.assertTrue((chile_dir / "authorship_gender_kpis.parquet").exists())
        self.assertTrue((chile_dir / "authorship_media_stats.parquet").exists())
        self.assertTrue((chile_dir / "authorship_readability.parquet").exists())
        self.assertTrue((chile_dir / "authorship_pos_distribution.parquet").exists())

    def test_tone_module(self):
        """Valida la ejecución y consistencia del Módulo 2 (El Tono)."""
        # 1. Validación unitaria de reglas de péndulo, sensacionalismo, n-gramas y empty guard
        syn_df = pd.DataFrame([
            {
                "id": 1,
                "media_name": "medio1.cl",
                "date": pd.Timestamp("2026-12-12 10:00:00"),
                "body": "El ministro dijo y señaló que el próximo proyecto será clave para el futuro.",
                "ira": 0.01,
                "miedo": 0.01,
            },
            {
                "id": 2,
                "media_name": "medio1.cl",
                "date": pd.Timestamp("2026-12-13 10:00:00"),
                "body": "¿Qué ocurrió? ¿Cómo funciona? reforma tributaria avanza hoy.",
                "ira": 0.01,
                "miedo": 0.01,
            },
            {
                "id": 3,
                "media_name": "medio2.cl",
                "date": pd.Timestamp("2026-12-13 11:00:00"),
                "body": "¡ESCÁNDALO TOTAL! Crisis extrema y reforma tributaria urgente ¡ALERTA!",
                "ira": 0.80,
                "miedo": 0.60,
            },
            {
                "id": 4,
                "media_name": "medio2.cl",
                "date": pd.Timestamp("2026-12-13 12:00:00"),
                "body": "reforma tributaria debate lunes noviembre siguiente nota.",
                "ira": 0.10,
                "miedo": 0.10,
            },
        ])
        _, df_pen_syn = calculate_temporal_pendulum(syn_df)
        # 'dijo'/'señaló' ya no sesgan hacia pasado; predomina futuro ('próximo', 'proyecto', 'será', 'futuro')
        self.assertGreater(df_pen_syn["total_future"].sum(), df_pen_syn["total_past"].sum())

        df_sen_syn = calculate_sensationalism_index(syn_df)
        score_m1 = df_sen_syn[df_sen_syn["media_name"] == "medio1.cl"]["avg_sensationalism"].iloc[0]
        score_m2 = df_sen_syn[df_sen_syn["media_name"] == "medio2.cl"]["avg_sensationalism"].iloc[0]
        self.assertGreater(score_m2, score_m1)

        df_ng_syn = calculate_emerging_ngrams(syn_df)
        self.assertIn("reforma tributaria", df_ng_syn["ngram"].values)
        self.assertNotIn("lunes noviembre", df_ng_syn["ngram"].values)
        self.assertNotIn("siguiente nota", df_ng_syn["ngram"].values)

        # 1b. Aislamiento por país en N-gramas (tildes, multipalabra, siglas y conservación de gentilicios)
        country_ngram_df = pd.DataFrame([
            {
                "id": 10,
                "media_name": "m1",
                "date": pd.Timestamp("2026-12-13 10:00:00"),
                "body": "Gobierno Chile anuncia decretos hoy.",
            },
            {
                "id": 11,
                "media_name": "m2",
                "date": pd.Timestamp("2026-12-13 10:30:00"),
                "body": "Gobierno Chile firma proyectos ahora.",
            },
            {
                "id": 12,
                "media_name": "m1",
                "date": pd.Timestamp("2026-12-13 11:00:00"),
                "body": "Economía chilena crece con fuerza este trimestre.",
            },
            {
                "id": 13,
                "media_name": "m2",
                "date": pd.Timestamp("2026-12-13 11:30:00"),
                "body": "Economía chilena consolida inversión regional.",
            },
            {
                "id": 14,
                "media_name": "m1",
                "date": pd.Timestamp("2026-12-13 12:00:00"),
                "body": "Acuerdo Perú mejora intercambio México directo.",
            },
            {
                "id": 15,
                "media_name": "m2",
                "date": pd.Timestamp("2026-12-13 12:30:00"),
                "body": "Acuerdo Perú impulsa comercio mexico activo.",
            },
            {
                "id": 16,
                "media_name": "m1",
                "date": pd.Timestamp("2026-12-13 13:00:00"),
                "body": "Presidente de Costa Rica destaca turismo costa pacífica.",
            },
            {
                "id": 17,
                "media_name": "m2",
                "date": pd.Timestamp("2026-12-13 13:30:00"),
                "body": "Autoridades de Costa Rica impulsan costa pacífica.",
            },
            {
                "id": 18,
                "media_name": "m1",
                "date": pd.Timestamp("2026-12-13 14:00:00"),
                "body": "Estados Unidos y EEUU revisan USA reforma fiscal hoy.",
            },
            {
                "id": 19,
                "media_name": "m2",
                "date": pd.Timestamp("2026-12-13 14:30:00"),
                "body": "Gobierno Estados Unidos junto EEUU USA impulsa reforma fiscal ahora.",
            },
            {
                "id": 20,
                "media_name": "m1",
                "date": pd.Timestamp("2026-12-13 15:00:00"),
                "body": "Acuerdo Argentina eleva comercio bilateral hoy.",
            },
            {
                "id": 21,
                "media_name": "m2",
                "date": pd.Timestamp("2026-12-13 15:30:00"),
                "body": "Acuerdo Argentina impulsa exportaciones regionales ahora.",
            },
            {
                "id": 22,
                "media_name": "m1",
                "date": pd.Timestamp("2026-12-13 16:00:00"),
                "body": "Trabajadores unidos convocan asamblea gremial.",
            },
            {
                "id": 23,
                "media_name": "m2",
                "date": pd.Timestamp("2026-12-13 16:30:00"),
                "body": "Trabajadores unidos presentan pliego salarial.",
            },
        ])

        ng_chile = set(calculate_emerging_ngrams(country_ngram_df, country="chile")["ngram"])
        self.assertFalse(any("chile" in ng.split() for ng in ng_chile))
        self.assertIn("acuerdo argentina", ng_chile)
        self.assertIn("economía chilena", ng_chile)

        ng_argentina = set(calculate_emerging_ngrams(country_ngram_df, country="argentina")["ngram"])
        self.assertFalse(any("argentina" in ng.split() for ng in ng_argentina))
        self.assertIn("gobierno chile", ng_argentina)
        self.assertIn("acuerdo perú", ng_argentina)

        ng_mexico = set(calculate_emerging_ngrams(country_ngram_df, country="mexico")["ngram"])
        self.assertFalse(any(bool({"méxico", "mexico"} & set(ng.split())) for ng in ng_mexico))
        self.assertIn("acuerdo argentina", ng_mexico)
        self.assertIn("acuerdo perú", ng_mexico)

        ng_cr = set(calculate_emerging_ngrams(country_ngram_df, country="costa_rica")["ngram"])
        self.assertFalse(any("costa rica" in ng or "presidente costa" in ng or "autoridades costa" in ng for ng in ng_cr))
        self.assertIn("costa pacífica", ng_cr)

        ng_us = set(calculate_emerging_ngrams(country_ngram_df, country="estados_unidos")["ngram"])
        self.assertFalse(any(bool({"eeuu", "usa"} & set(ng.split())) or "estados unidos" in ng for ng in ng_us))
        self.assertNotIn("gobierno unidos", ng_us)
        self.assertIn("reforma fiscal", ng_us)
        self.assertIn("trabajadores unidos", ng_us)

        empty_ng = calculate_emerging_ngrams(pd.DataFrame())
        self.assertTrue(empty_ng.empty)
        self.assertIn("growth_ratio", empty_ng.columns)

        # 2. Validar ejecución completa sobre el corpus cacheado (sin truncar data/dashboard a 100 filas)
        df = extract_news(country="chile", days=7, use_cache=True)
        results = process_tone(df=df, country="chile", days=7)

        df_emo = results["emotions_timeseries"]
        self.assertFalse(df_emo.empty)
        self.assertIn("emotion", df_emo.columns)
        self.assertIn("intensity", df_emo.columns)
        self.assertIn("articles_count", df_emo.columns)

        # Validar archivos en data/dashboard/chile/
        chile_dir = get_dashboard_dir("chile")
        self.assertTrue((chile_dir / "tone_emotions_timeseries.parquet").exists())
        self.assertTrue((chile_dir / "tone_pendulum_daily.parquet").exists())
        self.assertTrue((chile_dir / "tone_sensationalism_ranking.parquet").exists())
        self.assertTrue((chile_dir / "tone_emerging_ngrams.parquet").exists())

    def test_geopolitics_module(self):
        """Valida la ejecución y consistencia del Módulo 4 (Geopolítico)."""
        import json

        # 1. Validación unitaria de limpieza, conteo único por artículo, apellidos y geolocalización
        synthetic_df = pd.DataFrame([
            {
                "id": 1,
                "body_hash": "h1",
                "media_name": "m1",
                "entities_json": json.dumps([
                    ["José Antonio Kast", "PER"],
                    ["Kast", "PER"],
                    ["José Antonio Kast", "PER"],
                    ["ANFP", "ORG"],
                    ["Banco De Concepción", "LOC"],
                    ["Puerto Montt", "LOC"],
                ]),
            },
            {
                "id": 2,
                "body_hash": "h2",
                "media_name": "m2",
                "entities_json": json.dumps([
                    ["José Antonio Kast", "PER"],
                    ["Publicidad", "ORG"],
                    ["Presidente", "PER"],
                    ["Concepción", "LOC"],
                ]),
            },
            {
                "id": 3,
                "body_hash": "h3",
                "media_name": "m3",
                "entities_json": json.dumps([
                    ["José Antonio Kast", "PER"],
                ]),
            },
            {
                "id": 4,
                "body_hash": "h4",
                "media_name": "m4",
                "entities_json": json.dumps([
                    ["Kast", "PER"],
                ]),
            },
        ])
        df_syn_prot, df_syn_loc = calculate_protagonists_and_locations(synthetic_df, country="chile")
        self.assertEqual(set(df_syn_prot["type"].unique()), {"PER", "ORG"})
        kast_row = df_syn_prot[df_syn_prot["entity"] == "José Antonio Kast"].iloc[0]
        # 4 artículos distintos (3 con nombre completo + 1 solo apellido consolidado)
        self.assertEqual(kast_row["total_mentions"], 4)
        self.assertNotIn("Publicidad", df_syn_prot["entity"].values)
        self.assertNotIn("Presidente", df_syn_prot["entity"].values)
        self.assertIn("ANFP", df_syn_prot["entity"].values)
        # Concepción debe contar 1 (solo id=2, nunca Banco De Concepción de id=1)
        conc_row = df_syn_loc[df_syn_loc["city"] == "Concepción"].iloc[0]
        self.assertEqual(conc_row["total_mentions"], 1)
        self.assertIn("Puerto Montt", df_syn_loc["city"].values)

        # Validación de esquema vacío seguro
        empty_prot, empty_loc = calculate_protagonists_and_locations(pd.DataFrame())
        self.assertTrue(empty_prot.empty)
        self.assertTrue(empty_loc.empty)
        self.assertIn("type", empty_prot.columns)
        self.assertIn("city", empty_loc.columns)

        # 2. Validar ejecución completa sobre el corpus cacheado (sin recortar dashboard a 100 filas)
        df = extract_news(country="chile", days=7, use_cache=True)
        results = process_geopolitics(df=df, country="chile", days=7)

        df_prot = results["protagonists"]
        self.assertIn("entity", df_prot.columns)
        self.assertIn("type", df_prot.columns)
        self.assertIn("total_mentions", df_prot.columns)
        self.assertIn("PER", df_prot["type"].values)
        self.assertIn("ORG", df_prot["type"].values)

        df_loc = results["locations"]
        self.assertGreater(len(df_loc), 14)

        # Validación de aislamiento de homónimos geográficos por país ('Córdoba' en Argentina vs España)
        homonym_df = pd.DataFrame([
            {
                "id": 10,
                "body_hash": "hom1",
                "media_name": "m_arg",
                "entities_json": json.dumps([["Córdoba", "LOC"], ["Buenos Aires", "LOC"]]),
            }
        ])
        _, loc_arg = calculate_protagonists_and_locations(homonym_df, country="argentina")
        _, loc_esp = calculate_protagonists_and_locations(homonym_df, country="espana")
        self.assertEqual(loc_arg[loc_arg["city"] == "Córdoba"].iloc[0]["region"], "Provincia de Córdoba")
        self.assertEqual(loc_esp[loc_esp["city"] == "Córdoba"].iloc[0]["region"], "Andalucía")
        self.assertNotIn("Buenos Aires", loc_esp["city"].values)

        # 3. Validar archivos en data/dashboard/chile/
        chile_dir = get_dashboard_dir("chile")
        self.assertTrue((chile_dir / "geopolitics_protagonists.parquet").exists())
        self.assertTrue((chile_dir / "geopolitics_locations.parquet").exists())

    def test_export_manifest(self):
        """Valida la generación del manifiesto por país, índice maestro y verificación de integridad."""
        self.assertEqual(len(AVAILABLE_COUNTRIES), 15)
        self.assertNotIn("rep_dominicana", AVAILABLE_COUNTRIES)
        self.assertNotIn("tecnologia", AVAILABLE_COUNTRIES)

        manifest = generate_manifest(country="chile", days=7)
        self.assertIn("datasets", manifest)
        self.assertEqual(manifest["total_datasets"], len(REQUIRED_DATASETS))
        self.assertGreater(manifest["total_size_kb"], 0)

        manifest_file = get_dashboard_dir("chile") / "data_manifest.json"
        self.assertTrue(manifest_file.exists())

        is_valid, errors = verify_dashboard_integrity(country="chile")
        self.assertTrue(is_valid, f"Errores de integridad detectados: {errors}")

        index_data = generate_countries_index()
        self.assertEqual(index_data["default_country"], "chile")
        self.assertGreaterEqual(index_data["total_countries"], 1)
        self.assertTrue((DASHBOARD_DIR / "countries_index.json").exists())

    def test_cli_runner(self):
        """Valida la invocación programática del orquestador CLI."""
        exit_code = run_pipeline(country="chile", days=7, module="export", verify=True)
        self.assertEqual(exit_code, 0)


if __name__ == "__main__":
    unittest.main()

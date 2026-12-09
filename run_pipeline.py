import sys
import argparse
from pathlib import Path
from jinja2 import Environment, FileSystemLoader

# 1. Anchor all paths to the directory containing run_pipeline.py
BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

# 2. Import core pipeline logic (supports src/ package or root folder fallback)
try:
    from src.dq_csv_pipeline import load_csv_data, run_high_level_dq_analysis
except ModuleNotFoundError:
    from dq_csv_pipeline import load_csv_data, run_high_level_dq_analysis


def get_latest_csv_in_folder(folder_path: Path) -> Path:
    """Finds the most recently modified CSV file in the specified folder."""
    csv_files = list(folder_path.glob("*.csv"))
    if not csv_files:
        raise FileNotFoundError(f"No .csv files found in folder: {folder_path}")
    return max(csv_files, key=lambda p: p.stat().st_mtime)


def main():
    parser = argparse.ArgumentParser(description="PepsiCo Daily Retail Data Quality Report Generator")
    parser.add_argument(
        "--mode",
        choices=["demo", "prod"],
        default="demo",
        help="'demo' runs on tracked anonymized CSV; 'prod' runs on untracked real CSV in data/raw/"
    )
    parser.add_argument(
        "--lang",
        choices=["en", "es"],
        default="en",
        help="Report language: 'en' (English) or 'es' (Spanish for LatAm executives)"
    )
    parser.add_argument(
        "--input-csv",
        type=str,
        default=None,
        help="Optional explicit path to a CSV file (overrides default folder lookup)"
    )
    args = parser.parse_args()

    is_spanish = args.lang == "es"
    template_name = "report_template_es.html" if is_spanish else "report_template.html"
    lang_suffix = "_es" if is_spanish else ""

    try:
        # Resolve input CSV path and display label based on mode
        if args.mode == "demo":
            csv_path = (
                Path(args.input_csv)
                if args.input_csv
                else (BASE_DIR / "data" / "sample" / "Daily_BR_Review_Highly_Anonymized.csv")
            )
            run_mode_label = (
                "DEMO (Datos Anonimizados de Portafolio)"
                if is_spanish
                else "DEMO (Anonymized Portfolio Dataset)"
            )
        else:
            csv_path = (
                Path(args.input_csv)
                if args.input_csv
                else get_latest_csv_in_folder(BASE_DIR / "data" / "raw")
            )
            run_mode_label = (
                "PRODUCCIÓN (Cargas Reales Diarias)"
                if is_spanish
                else "PRODUCTION (Live Retailer Extracts)"
            )

        print(f"[INFO] Mode: {args.mode.upper()} | Lang: {args.lang.upper()} | Loading CSV: {csv_path}")
        df = load_csv_data(str(csv_path))

        # Resolve output HTML path
        if args.mode == "demo":
            output_html = BASE_DIR / "output" / f"demo_report{lang_suffix}.html"
        else:
            latest_date = df["Date"].max()
            output_html = (
                BASE_DIR / "output" / "production" / f"pepsico_dq_report_{latest_date}{lang_suffix}.html"
            )

        # Pass `lang=args.lang` so alerts, fallback notes, weekdays, and cells are localized
        results = run_high_level_dq_analysis(df, window_days=14, lang=args.lang)

        # Render Jinja2 HTML template
        template_dir = BASE_DIR / "templates"
        env = Environment(loader=FileSystemLoader(str(template_dir)), autoescape=True)
        template = env.get_template(template_name)

        rendered_html = template.render(
            run_mode=run_mode_label,
            window_dates=results["window_dates"],
            window_labels=results["window_labels"],
            banner=results["banner"],
            heatmap_rows=results["heatmap_rows"],
            chart_series=results["chart_series"]
        )

        output_html.parent.mkdir(parents=True, exist_ok=True)
        output_html.write_text(rendered_html, encoding="utf-8")

        print(f"[SUCCESS] Report generated: {output_html}")
        print(
            f"[SUMMARY] Active Alerts: {results['banner']['alert_count']} | "
            f"Fallback Notes: {len(results['banner']['fallback_notes'])}"
        )
    except Exception as exc:
        print(f"[ERROR] Pipeline failed: {exc}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
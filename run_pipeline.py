import os
import glob
import argparse
from jinja2 import Environment, FileSystemLoader
from src.dq_csv_pipeline import load_csv_data, run_high_level_dq_analysis


def get_latest_csv_in_folder(folder_path: str) -> str:
    """Finds the most recently modified CSV file in the specified folder."""
    csv_files = glob.glob(os.path.join(folder_path, "*.csv"))
    if not csv_files:
        raise FileNotFoundError(f"No .csv files found in folder: {folder_path}")
    return max(csv_files, key=os.path.getmtime)


def main():
    parser = argparse.ArgumentParser(description="PepsiCo Daily Retail Data Quality Report Generator")
    parser.add_argument(
        "--mode",
        choices=["demo", "prod"],
        default="demo",
        help="'demo' runs on tracked anonymized CSV; 'prod' runs on untracked real CSV in data/raw/"
    )
    parser.add_argument(
        "--input-csv",
        type=str,
        default=None,
        help="Optional explicit path to a CSV file (overrides default folder lookup)"
    )
    args = parser.parse_args()

    # Resolve input CSV and output HTML paths based on mode
    if args.mode == "demo":
        csv_path = args.input_csv or os.path.join("data", "sample", "Daily_BR_Review_Highly_Anonymized.csv")
        output_html = os.path.join("output", "demo_report.html")
        run_mode_label = "DEMO (Anonymized Portfolio Dataset)"
    else:
        csv_path = args.input_csv or get_latest_csv_in_folder(os.path.join("data", "raw"))
        df_preview = load_csv_data(csv_path)
        latest_date = df_preview["Date"].max()
        output_html = os.path.join("output", "production", f"pepsico_dq_report_{latest_date}.html")
        run_mode_label = "PRODUCTION (Live Retailer Extracts)"

    print(f"[INFO] Mode: {args.mode.upper()} | Loading CSV: {csv_path}")
    df = load_csv_data(csv_path)
    results = run_high_level_dq_analysis(df, window_days=14)

    # Render HTML Report
    env = Environment(loader=FileSystemLoader("templates"), autoescape=True)
    template = env.get_template("report_template.html")
    rendered_html = template.render(
        run_mode=run_mode_label,
        window_dates=results["window_dates"],
        window_labels=results["window_labels"],
        banner=results["banner"],
        heatmap_rows=results["heatmap_rows"],
        chart_series=results["chart_series"]
    )

    os.makedirs(os.path.dirname(output_html), exist_ok=True)
    with open(output_html, "w", encoding="utf-8") as f:
        f.write(rendered_html)

    print(f"[SUCCESS] Report generated: {os.path.abspath(output_html)}")
    print(f"[SUMMARY] Active Alerts: {results['banner']['alert_count']} | Fallback Notes: {len(results['banner']['fallback_notes'])}")


if __name__ == "__main__":
    main()
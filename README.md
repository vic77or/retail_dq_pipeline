# Retail POS & Inventory Data Quality Pipeline

![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)
![Pandas](https://img.shields.io/badge/Pandas-Data%20Engineering-150458?logo=pandas&logoColor=white)
![Jinja2](https://img.shields.io/badge/Jinja2-HTML%20Automation-B41717?logo=jinja&logoColor=white)
![Chart.js](https://img.shields.io/badge/Chart.js-Interactive%20BI-FF6384?logo=chartdotjs&logoColor=white)

An automated, end-to-end Python data engineering and Business Intelligence (BI) pipeline built for **FMCG retail analytics**. It ingests daily Point-of-Sale (POS) and Store-On-Hand (SOH) inventory extracts across multiple retailers, performs automated anomaly detection and SLA latency monitoring, and generates a self-contained, interactive executive HTML dashboard in **English** or **Spanish**.

---

## Business Problem & Impact

In high-volume FMCG retail reporting, Account Managers rely on daily POS and inventory feeds from 10 to 20+ retail chains, each with different delivery latencies (`T-1`, `T-2`, `T-6`), store schedules, and schema completeness.

Without automated data quality monitoring:
* **Silent file drops** or partial store loads distort executive sales trends.
* **Corrupted daily loads** (e.g., negative sales or store counts) trigger false Out-of-Stock (OOS) alerts.
* **Upstream system outages** are mistakenly escalated as individual retailer SLA breaches.

**Solution:** This pipeline automates daily file ingestion from shared network folders, validates data health against rolling **Day-of-Week (DOW)** baselines, automatically resolves a **Last Healthy POS Date** fallback for broken loads, and delivers a clean, interactive HTML report ready for executive review.

---

## Key Engineering Features

* **Automated Shared-Folder Ingestion (`src/daily_file_copy.py`):** Safely copies daily files matching configured prefixes using atomic `.tmp` writes, file-age checks (to avoid copying in-progress uploads), `--dry-run` support, and daily rotating logs.
* **Day-of-Week (DOW) Baseline Engine (`src/dq_csv_pipeline.py`):** Evaluates each retailer's `Unique Stores Scanning` against its rolling 14-day same-day-of-week average, flagging drops $>10\%$ (`STORE_DROP`).
* **Smart Anomaly & Schedule Classification:**
  * **`NEGATIVE_ANOMALY`:** Flags corrupted loads containing negative values across any of the 8 volume, value, or scanning metrics.
  * **`SUNDAY_CLOSED`:** Automatically profiles retailers with recurring Sunday store closures (zero POS sales, valid SOH inventory snapshots) so they do not trigger false alarms.
  * **`SYS OUTAGE` vs. `MISSING`:** Distinguishes synchronized upstream pipeline outages ($\ge 80\%$ of retailers empty on the same date) from isolated retailer SLA misses.
* **Broken-Day Fallback Resolution:** When a retailer's latest load is corrupted or closed, the engine automatically steps back to the `Last Healthy POS Date` and logs an executive audit note for downstream store-product exception analysis.
* **Multi-Metric Retention & Interactive BI (`templates/`):** Preserves all 8 raw metrics (`Units`, `Cases`, `Amount`, `Stores`, `Items`) without forced standardization. Account Managers can dynamically toggle retailers and metric bases in Chart.js and inspect all 8 metrics via heatmap cell tooltips.
* **Bilingual Executive Output (`--lang en | es`):** Generates reports in English or Spanish for LatAm leadership.
* **Enterprise Data Governance:** Strict `.gitignore` isolation ensures proprietary client CSVs, internal UNC paths (`config/config.json`), daily logs, and production HTML reports never enter version control, while an anonymized sample dataset powers the public portfolio demo.

---

## Architecture & Data Flow

```text
Shared Network Folder (UNC)
          │
          ▼  src/daily_file_copy.py (Atomic copy + logging)
   data/raw/*.csv  (Untracked / Production)
          │
          ▼  run_pipeline.py (--mode prod | demo, --lang en | es)
src/dq_csv_pipeline.py (DOW Baselines, Negative Flags, Fallback Dates)
          │
          ▼  Jinja2 + Chart.js
output/production/*.html  (Interactive Executive Dashboard)
```

---

## Project Structure

```text
dailyReview/
├── config/
│   ├── config.example.json          # Tracked template for shared-folder ingestion
│   └── config.json                  # UNTRACKED: Local production UNC paths & prefixes
├── data/
│   ├── sample/                      # Tracked: Anonymized 90-day portfolio dataset
│   │   └── Daily_BR_Review_Highly_Anonymized.csv
│   └── raw/                         # UNTRACKED: Daily production CSV extracts
├── logs/                            # UNTRACKED: Daily ingestion log files
├── output/
│   ├── demo_report.html             # Tracked: English portfolio demo output
│   ├── demo_report_es.html          # Tracked: Spanish portfolio demo output
│   └── production/                  # UNTRACKED: Daily production HTML reports
├── src/
│   ├── __init__.py
│   ├── daily_file_copy.py           # Automated daily file pull utility
│   └── dq_csv_pipeline.py           # Core Pandas data quality & fallback engine
├── templates/
│   ├── report_template.html         # English interactive HTML/CSS/JS template
│   └── report_template_es.html      # Spanish interactive HTML/CSS/JS template (LatAm)
├── .gitignore                       # Strict data & credential protection rules
├── requirements.txt
├── run_pipeline.py                  # Main CLI entrypoint
└── README.md
```

---

## Quick Start

### 1. Install Dependencies
```bash
pip install pandas numpy jinja2
```

### 2. Run the Portfolio Demo (Anonymized Data)
Generate the interactive HTML report in **English**:
```bash
python run_pipeline.py --mode demo --lang en
```

Generate the interactive HTML report in **Spanish (LatAm)**:
```bash
python run_pipeline.py --mode demo --lang es
```

Open `output/demo_report.html` or `output/demo_report_es.html` in any web browser.

### 3. Production Execution (Local / Scheduled)
1. Copy `config/config.example.json` to `config/config.json` and set your `source_folder` and `file_prefixes`.
2. Pull today's daily CSV into `data/raw/` (test with `--dry-run` first):
   ```bash
   python src/daily_file_copy.py --dry-run
   python src/daily_file_copy.py
   ```
3. Generate the production executive report:
   ```bash
   python run_pipeline.py --mode prod --lang es
   ```

---

## Roadmap
- [x] High-level 14-day Data Quality Heatmap & DOW Baseline Engine
- [x] Automated shared-folder file ingestion with atomic writes & logging
- [x] Bilingual executive HTML reporting (English & Spanish)
- [ ] Low-level (`Day-Store-Product`) exception module: Phantom Inventory & Out-of-Stock Risk
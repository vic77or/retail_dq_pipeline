import os
import pandas as pd
import numpy as np
from typing import Dict, List, Any

# Canonical list of the 8 retail metrics present in the CSV schema
ALL_METRICS = [
    "Total Sales Units",
    "Total Sales Cases",
    "Total Sales Amount",
    "Store On Hand Units",
    "Store On Hand Cases",
    "Store On Hand Amount",
    "Unique Items Scanning",
    "Unique Stores Scanning",
]

# Localization dictionaries (English and Spanish) for dynamic report strings
DOW_MAP = {
    "en": {
        "Monday": ("Monday", "Mon"),
        "Tuesday": ("Tuesday", "Tue"),
        "Wednesday": ("Wednesday", "Wed"),
        "Thursday": ("Thursday", "Thu"),
        "Friday": ("Friday", "Fri"),
        "Saturday": ("Saturday", "Sat"),
        "Sunday": ("Sunday", "Sun"),
    },
    "es": {
        "Monday": ("Lunes", "Lun"),
        "Tuesday": ("Martes", "Mar"),
        "Wednesday": ("Miércoles", "Mié"),
        "Thursday": ("Jueves", "Jue"),
        "Friday": ("Viernes", "Vie"),
        "Saturday": ("Sábado", "Sáb"),
        "Sunday": ("Domingo", "Dom"),
    },
}

METRIC_LABELS = {
    "en": {m: m for m in ALL_METRICS},
    "es": {
        "Total Sales Units": "Ventas (Unidades)",
        "Total Sales Cases": "Ventas (Cajas)",
        "Total Sales Amount": "Ventas ($)",
        "Store On Hand Units": "Inventario (Unidades)",
        "Store On Hand Cases": "Inventario (Cajas)",
        "Store On Hand Amount": "Inventario ($)",
        "Unique Items Scanning": "Artículos Únicos",
        "Unique Stores Scanning": "Tiendas Únicas",
    },
}

STATUS_LABELS = {
    "en": {
        "COMPLETE": "Complete",
        "STORE_DROP": "Store Count Drop (>10%)",
        "SUNDAY_CLOSED": "Sunday Closed (SOH Only)",
        "NEGATIVE_ANOMALY": "Negative Value / Broken Load",
        "PARTIAL_METRIC": "Partial Metric Dropout",
        "MISSING": "Missing Feed",
        "SYSTEM_OUTAGE": "System-Wide Outage",
        "LAG_EXPECTED": "Expected Delivery Lag",
    },
    "es": {
        "COMPLETE": "Completo",
        "STORE_DROP": "Caída de Tiendas (>10%)",
        "SUNDAY_CLOSED": "Cierre Dominical (Solo Inventario)",
        "NEGATIVE_ANOMALY": "Valores Negativos / Carga Dañada",
        "PARTIAL_METRIC": "Faltante Parcial de Métricas",
        "MISSING": "Archivo Faltante",
        "SYSTEM_OUTAGE": "Caída General del Sistema",
        "LAG_EXPECTED": "Rezago Esperado de Entrega",
    },
}


def load_csv_data(
    filepath: str,
    base_start_date: str = "20260723",
    block_size: int = 90
) -> pd.DataFrame:
    """
    Loads the daily retail CSV file, strips whitespace from headers ('Retailer ' -> 'Retailer'),
    preserves all 8 metrics intact, and normalizes dates into YYYYMMDD format.
    - Sequential integers (1..900 from the anonymized sample) are mapped to calendar dates
      starting at `base_start_date`.
    - Native 8-digit YYYYMMDD dates are parsed directly.
    """
    if not os.path.exists(filepath):
        raise FileNotFoundError(f"CSV file not found at: {filepath}")

    df = pd.read_csv(filepath)
    df.columns = df.columns.str.strip()

    for col in ALL_METRICS:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")
        else:
            df[col] = np.nan

    sample_date = str(df["Date"].dropna().iloc[0]).strip().split(".")[0]
    if len(sample_date) == 8 and sample_date.isdigit():
        df["Date_YYYYMMDD"] = df["Date"].astype(str).str.strip().str.split(".").str[0]
        df["Date_dt"] = pd.to_datetime(df["Date_YYYYMMDD"], format="%Y%m%d")
    else:
        start_dt = pd.to_datetime(base_start_date, format="%Y%m%d")
        rel_day = ((pd.to_numeric(df["Date"], errors="coerce").astype(int) - 1) % block_size) + 1
        df["Date_dt"] = start_dt + pd.to_timedelta(rel_day - 1, unit="D")
        df["Date_YYYYMMDD"] = df["Date_dt"].dt.strftime("%Y%m%d")

    df["Date"] = df["Date_YYYYMMDD"]
    df["DOW_Name"] = df["Date_dt"].dt.day_name()
    df["DOW_Short"] = df["DOW_Name"].str[:3]

    return df.sort_values(["Retailer", "Date_YYYYMMDD"]).reset_index(drop=True)


def run_high_level_dq_analysis(
    df: pd.DataFrame,
    window_days: int = 14,
    store_drop_warn: float = 0.10,
    store_drop_severe: float = 0.50,
    lang: str = "en"
) -> Dict[str, Any]:
    """
    Runs the high-level data quality evaluation over a 14-day rolling window.
    Generates localized banner alerts, fallback notes, weekday labels, and heatmap
    cell text according to `lang` ('en' or 'es').
    """
    lang = "es" if lang == "es" else "en"
    is_es = lang == "es"
    dow_dict = DOW_MAP[lang]
    metric_dict = METRIC_LABELS[lang]
    status_dict = STATUS_LABELS[lang]

    all_dates = sorted(df["Date_YYYYMMDD"].unique())
    window_dates = all_dates[-window_days:]

    # Map each date to its localized short weekday label (e.g., 'Mon' or 'Lun')
    date_to_dow_en = df.drop_duplicates("Date_YYYYMMDD").set_index("Date_YYYYMMDD")["DOW_Name"].to_dict()
    date_to_dow_short = {d: dow_dict[date_to_dow_en[d]][1] for d in window_dates}

    df = df.copy()
    df["Is_Empty"] = df[ALL_METRICS].isna().all(axis=1)

    # Detect system-wide outage dates (>=80% of retailers completely empty prior to T-2)
    empty_ratio = df.groupby("Date_YYYYMMDD")["Is_Empty"].mean()
    system_outage_dates = set(
        empty_ratio[(empty_ratio >= 0.80) & (empty_ratio.index < all_dates[-2])].index
    )

    # Compute positive store count baselines by Retailer + Day-of-Week (DOW)
    df_pos = df[df["Unique Stores Scanning"] > 0]
    df_14_pos = df_pos[df_pos["Date_YYYYMMDD"].isin(window_dates)]

    dow_base_14 = df_14_pos.groupby(["Retailer", "DOW_Name"])["Unique Stores Scanning"].mean().to_dict()
    dow_base_hist = df_pos.groupby(["Retailer", "DOW_Name"])["Unique Stores Scanning"].mean().to_dict()
    overall_med_stores = df_pos.groupby("Retailer")["Unique Stores Scanning"].median().to_dict()

    retailers = list(dict.fromkeys(df["Retailer"]))
    heatmap_rows = []
    banner_alerts = []
    fallback_notes = []
    healthy_pos_dates = {}
    chart_series_by_retailer = {}
    healthy_pairs = []

    for ret in retailers:
        sub_all = df[df["Retailer"] == ret].set_index("Date_YYYYMMDD")
        med_st = overall_med_stores.get(ret, 1.0)

        # Profile active metrics for this retailer (>10% populated across history)
        active_metrics = [m for m in ALL_METRICS if sub_all[m].notna().mean() > 0.10]

        # Detect recurring Sunday POS closure (0 Sunday POS sales, but valid Sunday SOH)
        sun_rows = sub_all[sub_all["DOW_Name"] == "Sunday"]
        closes_on_sunday = (
            len(sun_rows) > 0
            and sun_rows["Total Sales Units"].notna().sum() == 0
            and sun_rows["Store On Hand Units"].notna().sum() > 0
        )

        # Resolve latest raw date vs. latest validated healthy POS date
        non_empty = sub_all[~sub_all["Is_Empty"]]
        last_raw_date = non_empty.index[-1] if len(non_empty) > 0 else None

        healthy_dates = []
        for dt_str, row in non_empty.iterrows():
            has_neg = any(pd.notna(row[m]) and row[m] < 0 for m in ALL_METRICS)
            has_sales = pd.notna(row["Total Sales Units"]) and row["Total Sales Units"] > 0
            has_stores = (
                pd.notna(row["Unique Stores Scanning"])
                and row["Unique Stores Scanning"] >= (1.0 - store_drop_severe) * med_st
            )
            if (not has_neg) and has_sales and has_stores:
                healthy_dates.append(dt_str)

        last_healthy_date = healthy_dates[-1] if healthy_dates else None
        healthy_pos_dates[ret] = last_healthy_date
        effective_lag = len(all_dates) - 1 - all_dates.index(last_raw_date) if last_raw_date else 99

        # Build localized fallback notes and broken-load banner alerts
        note_str = ""
        if last_raw_date and last_raw_date != last_healthy_date:
            raw_row = non_empty.loc[last_raw_date]
            if isinstance(raw_row, pd.DataFrame):
                raw_row = raw_row.iloc[-1]

            neg_cols = [
                f"{metric_dict[m]}={raw_row[m]:.2f}"
                for m in ALL_METRICS
                if pd.notna(raw_row[m]) and raw_row[m] < 0
            ]
            if closes_on_sunday and raw_row["DOW_Name"] == "Sunday":
                soh_val = raw_row["Store On Hand Units"]
                if is_es:
                    note_str = (
                        f"{ret}: Tiendas cerradas el domingo {last_raw_date} "
                        f"(Inventario={soh_val:.0f} u válido). Respaldo de ventas -> {last_healthy_date}."
                    )
                else:
                    note_str = (
                        f"{ret}: Stores closed Sunday {last_raw_date} "
                        f"(SOH={soh_val:.0f} u valid). POS fallback -> {last_healthy_date}."
                    )
            elif neg_cols:
                if is_es:
                    note_str = (
                        f"{ret}: Carga dañada/negativa el {last_raw_date} ({', '.join(neg_cols)}). "
                        f"Respaldo -> {last_healthy_date}."
                    )
                    banner_alerts.append(f"CARGA DAÑADA / VALORES NEGATIVOS: {note_str}")
                else:
                    note_str = (
                        f"{ret}: Broken/Negative load on {last_raw_date} ({', '.join(neg_cols)}). "
                        f"Fallback -> {last_healthy_date}."
                    )
                    banner_alerts.append(f"NEGATIVE / BROKEN LOAD: {note_str}")
            else:
                if is_es:
                    note_str = f"{ret}: Carga incompleta el {last_raw_date}. Respaldo -> {last_healthy_date}."
                    banner_alerts.append(f"CARGA INCOMPLETA: {note_str}")
                else:
                    note_str = f"{ret}: Incomplete load on {last_raw_date}. Fallback -> {last_healthy_date}."
                    banner_alerts.append(f"INCOMPLETE LOAD: {note_str}")
            fallback_notes.append(note_str)

        cells = []
        ret_series = {m: [] for m in ALL_METRICS}

        for dt_str in window_dates:
            row = sub_all.loc[dt_str] if dt_str in sub_all.index else None
            if isinstance(row, pd.DataFrame):
                row = row.iloc[-1]

            dow_en = row["DOW_Name"] if row is not None else pd.to_datetime(dt_str, format="%Y%m%d").day_name()
            dow_full_local, dow_short_local = dow_dict[dow_en]
            baseline = dow_base_14.get((ret, dow_en), dow_base_hist.get((ret, dow_en), med_st))
            days_from_end = len(all_dates) - 1 - all_dates.index(dt_str)

            for m in ALL_METRICS:
                val = None if (row is None or pd.isna(row[m])) else round(float(row[m]), 2)
                ret_series[m].append(val)

            if row is None or row["Is_Empty"]:
                if dt_str in system_outage_dates:
                    status = "SYSTEM_OUTAGE"
                    display = "CAÍDA SIS." if is_es else "SYS OUTAGE"
                elif days_from_end < 2:
                    status = "LAG_EXPECTED"
                    display = f"Rezago T-{days_from_end}" if is_es else f"T-{days_from_end} Lag"
                else:
                    status = "MISSING"
                    display = "FALTANTE" if is_es else "MISSING"
                    if dt_str == all_dates[-3]:
                        if is_es:
                            banner_alerts.append(
                                f"ARCHIVO FALTANTE: {ret} no tiene datos en la fecha esperada {dt_str} "
                                f"(Último dato recibido: {last_raw_date}, Rezago: T-{effective_lag})."
                            )
                        else:
                            banner_alerts.append(
                                f"MISSING FEED: {ret} has no data on expected date {dt_str} "
                                f"(Last raw data: {last_raw_date}, Lag: T-{effective_lag})."
                            )
            else:
                neg_metrics = [f"{metric_dict[m]}={row[m]:.2f}" for m in ALL_METRICS if pd.notna(row[m]) and row[m] < 0]
                stores = row["Unique Stores Scanning"]
                soh_u = row["Store On Hand Units"]

                if neg_metrics:
                    status = "NEGATIVE_ANOMALY"
                    display = f"NEG ({len(neg_metrics)})"
                elif closes_on_sunday and dow_en == "Sunday" and pd.isna(row["Total Sales Units"]) and pd.notna(soh_u):
                    status = "SUNDAY_CLOSED"
                    display = f"DOM (INV:{soh_u:.0f})" if is_es else f"SUN (SOH:{soh_u:.0f})"
                    healthy_pairs.append((ret, dt_str))
                elif pd.isna(row["Total Sales Units"]) or pd.isna(soh_u):
                    status = "PARTIAL_METRIC"
                    display = "COL PARCIAL" if is_es else "PARTIAL COL"
                elif stores < (1.0 - store_drop_warn) * baseline:
                    status = "STORE_DROP"
                    pct = (stores / baseline) * 100.0 if baseline > 0 else 0.0
                    display = f"{stores:.0f} ({pct:.0f}%)"
                    healthy_pairs.append((ret, dt_str))
                    if dt_str == all_dates[-3]:
                        if is_es:
                            banner_alerts.append(
                                f"CAÍDA DE TIENDAS (>10%): {ret} reportó {stores:.0f} tiendas el {dt_str} "
                                f"frente a una base de {baseline:.0f} para {dow_full_local} ({pct - 100:.1f}%)."
                            )
                        else:
                            banner_alerts.append(
                                f"STORE DROP (>10%): {ret} reported {stores:.0f} stores on {dt_str} "
                                f"vs {baseline:.0f} {dow_full_local} baseline ({pct - 100:.1f}%)."
                            )
                else:
                    status = "COMPLETE"
                    display = f"{stores:.0f}"
                    healthy_pairs.append((ret, dt_str))

            cells.append({
                "date": dt_str,
                "dow": dow_short_local,
                "status": status,                      # Internal CSS class key
                "status_label": status_dict[status],   # Human-readable localized status
                "display_text": display,
                "baseline_stores": round(baseline, 1),
                "metrics": {
                    m: (None if row is None or pd.isna(row[m]) else round(float(row[m]), 2))
                    for m in ALL_METRICS
                }
            })

        chart_series_by_retailer[ret] = ret_series
        heatmap_rows.append({
            "retailer": ret,
            "effective_lag": f"T-{effective_lag}",
            "active_metrics_count": f"{len(active_metrics)}/8",
            "closes_on_sunday": closes_on_sunday,
            "last_raw_date": last_raw_date,
            "last_healthy_pos_date": last_healthy_date,
            "fallback_note": note_str,
            "cells": cells
        })

    # Aggregate across validated healthy retailer-days for the default chart view
    healthy_idx = pd.MultiIndex.from_tuples(healthy_pairs, names=["Retailer", "Date_YYYYMMDD"])
    df_healthy = df.set_index(["Retailer", "Date_YYYYMMDD"])
    df_healthy = df_healthy[df_healthy.index.isin(healthy_idx)].reset_index()

    agg_df = (
        df_healthy.groupby("Date_YYYYMMDD")[ALL_METRICS]
        .sum(min_count=1)
        .reindex(window_dates)
    )
    chart_series_by_retailer["ALL_HEALTHY"] = {
        m: [None if pd.isna(v) else round(float(v), 2) for v in agg_df[m].tolist()]
        for m in ALL_METRICS
    }

    return {
        "window_dates": window_dates,
        "window_labels": [f"{d} ({date_to_dow_short[d]})" for d in window_dates],
        "banner": {
            "is_critical": len(banner_alerts) > 0,
            "alert_count": len(banner_alerts),
            "alerts": banner_alerts,
            "fallback_notes": fallback_notes
        },
        "heatmap_rows": heatmap_rows,
        "healthy_pos_dates": healthy_pos_dates,
        "chart_series": chart_series_by_retailer
    }
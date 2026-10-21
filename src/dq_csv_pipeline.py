import os
import pandas as pd
import numpy as np
from typing import Dict, List, Any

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


def load_csv_data(
    filepath: str,
    base_start_date: str = "20260723",
    block_size: int = 90
) -> pd.DataFrame:
    """
    Loads the daily retail CSV file, strips header whitespace ('Retailer ' -> 'Retailer'),
    retains all 8 metrics, and normalizes Date into YYYYMMDD format.
    - If Date contains sequential integers (1..900 from the anonymized file), maps each
      90-day retailer block to calendar dates starting at `base_start_date` (20260723).
    - If Date already contains 8-digit YYYYMMDD values (real data), parses them directly.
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
    store_drop_severe: float = 0.50
) -> Dict[str, Any]:
    """
    Evaluates the 14-day rolling window across all retailers in the CSV:
    - Computes rolling 14-day Day-of-Week (DOW) store scanning baselines (with historical DOW fallback).
    - Flags negative values across any of the 8 metrics (`NEGATIVE_ANOMALY`).
    - Identifies recurring Sunday POS closures (`SUNDAY_CLOSED`).
    - Resolves `last_healthy_pos_date` per retailer and generates broken-day fallback notes.
    - Builds time-series payloads for all 8 metrics so the HTML chart can toggle metrics without standardization.
    """
    all_dates = sorted(df["Date_YYYYMMDD"].unique())
    window_dates = all_dates[-window_days:]
    date_to_dow = df.drop_duplicates("Date_YYYYMMDD").set_index("Date_YYYYMMDD")["DOW_Short"].to_dict()

    df["Is_Empty"] = df[ALL_METRICS].isna().all(axis=1)

    # Detect system-wide outage dates (>=80% of retailers empty prior to T-2)
    empty_ratio = df.groupby("Date_YYYYMMDD")["Is_Empty"].mean()
    system_outage_dates = set(
        empty_ratio[(empty_ratio >= 0.80) & (empty_ratio.index < all_dates[-2])].index
    )

    # Calculate positive store baselines by Retailer + Day-of-Week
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

        # Profile which of the 8 metrics this retailer populates (>10% non-null)
        active_metrics = [m for m in ALL_METRICS if sub_all[m].notna().mean() > 0.10]

        # Detect recurring Sunday POS closure (0 Sunday POS sales, but valid Sunday SOH)
        sun_rows = sub_all[sub_all["DOW_Name"] == "Sunday"]
        closes_on_sunday = (
            len(sun_rows) > 0
            and sun_rows["Total Sales Units"].notna().sum() == 0
            and sun_rows["Store On Hand Units"].notna().sum() > 0
        )

        # Resolve Last Raw Date vs. Last Healthy POS Date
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

        note_str = ""
        if last_raw_date and last_raw_date != last_healthy_date:
            raw_row = non_empty.loc[last_raw_date]
            neg_cols = [f"{m}={raw_row[m]:.2f}" for m in ALL_METRICS if pd.notna(raw_row[m]) and raw_row[m] < 0]
            if closes_on_sunday and raw_row["DOW_Name"] == "Sunday":
                note_str = (
                    f"{ret}: Stores closed Sunday {last_raw_date} (SOH={raw_row['Store On Hand Units']:.0f} u valid). "
                    f"POS fallback -> {last_healthy_date}."
                )
            elif neg_cols:
                note_str = (
                    f"{ret}: Broken/Negative load on {last_raw_date} ({', '.join(neg_cols)}). "
                    f"Fallback -> {last_healthy_date}."
                )
                banner_alerts.append(f"NEGATIVE / BROKEN LOAD: {note_str}")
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

            dow_name = row["DOW_Name"] if row is not None else pd.to_datetime(dt_str, format="%Y%m%d").day_name()
            baseline = dow_base_14.get((ret, dow_name), dow_base_hist.get((ret, dow_name), med_st))
            days_from_end = len(all_dates) - 1 - all_dates.index(dt_str)

            for m in ALL_METRICS:
                val = None if (row is None or pd.isna(row[m])) else round(float(row[m]), 2)
                ret_series[m].append(val)

            if row is None or row["Is_Empty"]:
                if dt_str in system_outage_dates:
                    status = "SYSTEM_OUTAGE"
                    display = "SYS OUTAGE"
                elif days_from_end < 2:
                    status = "LAG_EXPECTED"
                    display = f"T-{days_from_end} Lag"
                else:
                    status = "MISSING"
                    display = "MISSING"
                    if dt_str == all_dates[-3]:
                        banner_alerts.append(
                            f"MISSING FEED: {ret} has no data on expected date {dt_str} "
                            f"(Last raw data: {last_raw_date}, Lag: T-{effective_lag})."
                        )
            else:
                neg_metrics = [f"{m}={row[m]:.2f}" for m in ALL_METRICS if pd.notna(row[m]) and row[m] < 0]
                stores = row["Unique Stores Scanning"]
                soh_u = row["Store On Hand Units"]

                if neg_metrics:
                    status = "NEGATIVE_ANOMALY"
                    display = f"NEG ({len(neg_metrics)})"
                elif closes_on_sunday and dow_name == "Sunday" and pd.isna(row["Total Sales Units"]) and pd.notna(soh_u):
                    status = "SUNDAY_CLOSED"
                    display = f"SUN (SOH:{soh_u:.0f})"
                    healthy_pairs.append((ret, dt_str))
                elif pd.isna(row["Total Sales Units"]) or pd.isna(soh_u):
                    status = "PARTIAL_METRIC"
                    display = "PARTIAL COL"
                elif stores < (1.0 - store_drop_warn) * baseline:
                    status = "STORE_DROP"
                    pct = (stores / baseline) * 100.0 if baseline > 0 else 0.0
                    display = f"{stores:.0f} ({pct:.0f}%)"
                    healthy_pairs.append((ret, dt_str))
                    if dt_str == all_dates[-3]:
                        banner_alerts.append(
                            f"STORE DROP (>10%): {ret} reported {stores:.0f} stores on {dt_str} "
                            f"vs {baseline:.0f} {dow_name} baseline ({pct - 100:.1f}%)."
                        )
                else:
                    status = "COMPLETE"
                    display = f"{stores:.0f}"
                    healthy_pairs.append((ret, dt_str))

            cells.append({
                "date": dt_str,
                "dow": dow_name[:3],
                "status": status,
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

    # Aggregate across healthy retailer-days for the default "ALL_HEALTHY" chart view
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
        "window_labels": [f"{d} ({date_to_dow[d]})" for d in window_dates],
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
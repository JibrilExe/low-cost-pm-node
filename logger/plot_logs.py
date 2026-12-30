#!/usr/bin/env python3
"""Plot a matching microphone, PMS, and AHT CSV run with interactive zoom.

Run from this directory:
    python plot_logs.py
    python plot_logs.py --mic data\\mic_run.csv --pms data\\pms_run.csv --aht data\\aht_run.csv

Use the Matplotlib toolbar to zoom/pan, or drag the handles on the time-range
slider below the plots. The toolbar's Home button restores the full time range.
"""
import argparse
from pathlib import Path

import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import pandas as pd
from matplotlib.ticker import FuncFormatter, MaxNLocator
from matplotlib.widgets import RangeSlider


TIME_COLUMNS = {"pc_time", "unix_s", "board_ms"}
MIC_LEVELS = ["rms_dbfs", "low_dbfs", "b63", "b125", "b250", "b500", "b1k", "b2k", "b4k", "b8k"]
PMS_MASS = ["pm1", "pm25", "pm10", "pm1_cf1", "pm25_cf1", "pm10_cf1"]
PMS_COUNTS = ["n03", "n05", "n10", "n25", "n50", "n100"]


def latest_matching_run(data_dir):
    files = {
        kind: {path.stem[len(kind) + 1:]: path for path in data_dir.glob(f"{kind}_*.csv")}
        for kind in ("mic", "pms", "aht")
    }
    runs = set(files["mic"]) & set(files["pms"]) & set(files["aht"])
    if not runs:
        raise FileNotFoundError(f"No matching mic_, pms_, and aht_ CSV run found in {data_dir}")
    run = sorted(runs)[-1]
    return tuple(files[kind][run] for kind in ("mic", "pms", "aht"))


def read_log(path, label):
    frame = pd.read_csv(path)
    if "pc_time" in frame.columns:
        frame["_time"] = pd.to_datetime(frame["pc_time"], errors="coerce")
    elif "unix_s" in frame.columns:
        frame["_time"] = pd.to_datetime(
            pd.to_numeric(frame["unix_s"], errors="coerce"), unit="s", errors="coerce"
        )
    else:
        raise ValueError(f"{path} has neither pc_time nor unix_s timestamps")

    frame = frame.dropna(subset=["_time"]).sort_values("_time")
    for column in frame.columns:
        if column not in TIME_COLUMNS and column != "_time":
            frame[column] = pd.to_numeric(frame[column], errors="coerce")
    if frame.empty:
        raise ValueError(f"{path} contains no rows with valid timestamps")
    print(f"{label}: {len(frame):,} rows from {frame['_time'].iloc[0]} to {frame['_time'].iloc[-1]}")
    return frame


def plot_columns(ax, frame, columns, label_prefix="", **kwargs):
    plotted = False
    for column in columns:
        if column in frame.columns and frame[column].notna().any():
            ax.plot(frame["_time"], frame[column], label=f"{label_prefix}{column}", **kwargs)
            plotted = True
    return plotted


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--mic", type=Path, help="microphone CSV")
    parser.add_argument("--pms", type=Path, help="PMS CSV")
    parser.add_argument("--aht", type=Path, help="AHT temperature/humidity CSV")
    args = parser.parse_args()

    if all(path is None for path in (args.mic, args.pms, args.aht)):
        args.mic, args.pms, args.aht = latest_matching_run(Path(__file__).resolve().parent / "data")
    elif any(path is None for path in (args.mic, args.pms, args.aht)):
        parser.error("provide all of --mic, --pms, and --aht, or provide none")

    mic = read_log(args.mic, "Microphone")
    pms = read_log(args.pms, "PMS")
    aht = read_log(args.aht, "AHT")

    fig, axes = plt.subplots(4, 1, sharex=True, figsize=(15, 11))
    ax_mic, ax_mass, ax_counts, ax_aht = axes

    if plot_columns(ax_mic, mic, MIC_LEVELS, linewidth=0.7):
        ax_mic.set_ylabel("Sound level (dBFS)")
        ax_mic.legend(loc="upper left", ncol=4, fontsize="small")
    else:
        ax_mic.text(0.5, 0.5, "No microphone level columns found", ha="center", va="center",
                    transform=ax_mic.transAxes)
    if "peak" in mic.columns and mic["peak"].notna().any():
        ax_peak = ax_mic.twinx()
        ax_peak.plot(mic["_time"], mic["peak"], color="0.35", alpha=0.45, linewidth=0.6, label="peak")
        ax_peak.set_ylabel("Peak (ADC counts)")
        ax_peak.legend(loc="upper right", fontsize="small")

    if plot_columns(ax_mass, pms, PMS_MASS, linewidth=0.8):
        ax_mass.set_ylabel("PM concentration (ug/m3)")
        ax_mass.legend(loc="upper left", ncol=3, fontsize="small")
    else:
        ax_mass.text(0.5, 0.5, "No PMS mass columns found", ha="center", va="center",
                     transform=ax_mass.transAxes)

    if plot_columns(ax_counts, pms, PMS_COUNTS, linewidth=0.8):
        ax_counts.set_ylabel("Particle count (/0.1 L)")
        ax_counts.legend(loc="upper left", ncol=3, fontsize="small")
    else:
        ax_counts.text(0.5, 0.5, "No PMS count columns found", ha="center", va="center",
                       transform=ax_counts.transAxes)

    if "temp_c" in aht.columns and aht["temp_c"].notna().any():
        ax_aht.plot(aht["_time"], aht["temp_c"], color="tab:red", linewidth=0.9, label="temp_c")
        ax_aht.set_ylabel("Temperature (C)")
    if "rh_pct" in aht.columns and aht["rh_pct"].notna().any():
        ax_rh = ax_aht.twinx()
        ax_rh.plot(aht["_time"], aht["rh_pct"], color="tab:blue", linewidth=0.9, label="rh_pct")
        ax_rh.set_ylabel("Humidity (%RH)")
        ax_rh.legend(loc="upper right", fontsize="small")
    if ax_aht.lines:
        ax_aht.legend(loc="upper left", fontsize="small")
    else:
        ax_aht.text(0.5, 0.5, "No AHT measurement columns found", ha="center", va="center",
                    transform=ax_aht.transAxes)

    for ax in axes:
        ax.grid(True, alpha=0.25)
    ax_aht.set_xlabel("Local time")
    locator = mdates.AutoDateLocator()
    ax_aht.xaxis.set_major_locator(locator)
    ax_aht.xaxis.set_major_formatter(mdates.ConciseDateFormatter(locator))

    start = min(frame["_time"].min() for frame in (mic, pms, aht))
    end = max(frame["_time"].max() for frame in (mic, pms, aht))
    start_num, end_num = mdates.date2num(start), mdates.date2num(end)
    if start_num == end_num:
        end_num = start_num + 1 / 86400

    fig.suptitle("envStation sensor logs")
    fig.subplots_adjust(left=0.09, right=0.91, top=0.94, bottom=0.17, hspace=0.32)
    slider_ax = fig.add_axes([0.13, 0.07, 0.74, 0.035])
    range_slider = RangeSlider(slider_ax, "Time range", start_num, end_num, valinit=(start_num, end_num))
    range_slider.valtext.set_visible(False)
    slider_ax.xaxis.set_major_locator(MaxNLocator(4))
    slider_ax.xaxis.set_major_formatter(
        FuncFormatter(lambda value, _: mdates.num2date(value).strftime("%m-%d %H:%M"))
    )

    def update_range(value):
        for ax in axes:
            ax.set_xlim(value)
        fig.canvas.draw_idle()

    range_slider.on_changed(update_range)
    plt.show()


if __name__ == "__main__":
    main()

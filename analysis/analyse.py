"""Recompute the numbers and figures of the EGU27 abstract.

    python analysis/analyse.py

Writes results.txt and three figures next to this script.
Hours are labelled with their end, in UTC, like the IRCEL data. Local time is UTC + 1.
"""
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
DATA = HERE.parent / "data"
NOV, DEC = DATA / "november", DATA / "december"

FAN_STOPPED = ["2026-12-10_01h17", "2026-12-13_00h57", "2026-12-13_09h32"]   # unit A after the crash
UNIT_B = "2026-12-22_21h52"
MIN_FRAMES = 2700            # keep hours with at least 75 % of the 3600 PMS readings
WEEKDAYS = ["2026-12-14", "2026-12-15", "2026-12-16"]

# Outdoor parts of the short November sessions: file, start and end in seconds of board time.
# "cars" = from the first to the last car mark.
SESSIONS = [
    ("20261125_130048", (260, 570)),
    ("20261125_135546", "cars"),
    ("20261125_171250", "cars"),
    ("20261125_182709", (0, 255)),
    ("20261125_182709", (320, 9999)),
    ("20261125_223942", (0, 735)),
]
OUT = []


def say(text=""):
    print(text)
    OUT.append(text)


def rmse(error):
    return float(np.sqrt((error ** 2).mean()))


def epa(pm25_cf1, rh):
    """US correction for Plantower sensors, Barkjohn et al. (2021), doi:10.5194/amt-14-4617-2021"""
    return 0.524 * pm25_cf1 - 0.0862 * rh + 5.75


def hour_end(unix_s):
    return pd.to_datetime(unix_s, unit="s").dt.ceil("h")


# ---------------- loading ----------------
def session_clock(name, d):
    """Local clock time of each row. The board only logs milliseconds since start."""
    marks = NOV / f"cars_{name}.csv"
    if marks.exists():                       # a car mark holds both clocks
        k = pd.read_csv(marks).dropna(subset=["fc_t_ms"])
        zero = (pd.to_datetime(k.wall_time) - pd.to_timedelta(k.fc_t_ms, unit="ms")).median()
        return zero + pd.to_timedelta(d.t_ms, unit="ms")
    # otherwise: file name = start of the logger, the first reading comes about 45 s later
    first = pd.to_datetime(name, format="%Y%m%d_%H%M%S") + pd.Timedelta("45s")
    return first + pd.to_timedelta(d.t_ms - d.t_ms.iloc[0], unit="ms")


def november(ref):
    """13 points: 6 short sessions (median) and 7 full night hours (mean)."""
    rows = []
    for name, window in SESSIONS:
        d = pd.read_csv(NOV / f"pms_{name}.csv")
        clock, t = session_clock(name, d), d.t_ms / 1000
        if window == "cars":
            k = pd.read_csv(NOV / f"cars_{name}.csv").fc_t_ms.dropna() / 1000
            window = (k.min(), k.max())
        keep = (t >= window[0]) & (t <= window[1])
        c = clock[keep]
        middle = c.iloc[0] + (c.iloc[-1] - c.iloc[0]) / 2
        rows.append(d[keep][["pm25", "pm25_cf1", "n03"]].median().rename((middle - pd.Timedelta("1h")).ceil("h")))
    short = pd.DataFrame(rows)

    d = pd.read_csv(NOV / "pms_20261125_233738.csv")
    clock = pd.Timestamp("2026-11-25 22:37:39") + pd.to_timedelta(d.t_ms - d.t_ms.iloc[0], unit="ms")
    g = d.groupby(clock.dt.ceil("h"))
    night = g[["pm25", "pm25_cf1", "n03"]].mean()[g.size() >= MIN_FRAMES]
    return pd.concat([short.assign(kind="short"), night.assign(kind="night")]).join(ref)


def december(run, ref):
    """Hourly means of the particle and humidity data."""
    p, a = (pd.read_csv(DEC / f"{k}_{run}.csv.gz") for k in ("pms", "aht"))
    g = p.groupby(hour_end(p.unix_s))
    h = g[["pm25", "pm25_cf1", "n03"]].mean()[g.size() >= MIN_FRAMES]
    return h.join(a.groupby(hour_end(a.unix_s))[["temp_c", "rh_pct"]].mean()).join(ref).dropna(subset=["station_pm25"])


def read_mic(path):
    return pd.read_csv(path, usecols=["unix_s", "b1k", "b4k"])


def microphone(runs):
    """{run: 1 kHz and 4 kHz levels}. Long runs are stored as one file per day."""
    files = {r: sorted(DEC.glob(f"mic_{r}*.csv.gz")) for r in runs}
    with ProcessPoolExecutor(max_workers=4) as pool:
        parts = dict(zip(sum(files.values(), []), pool.map(read_mic, sum(files.values(), []))))
    return {r: pd.concat([parts[f] for f in fs], ignore_index=True) for r, fs in files.items()}


# ---------------- analysis ----------------
def daily_curve(m, hours):
    """Hourly median 4 kHz level, one column per local day."""
    h = m.groupby(hour_end(m.unix_s)).b4k.median()
    h = h[h.index.isin(hours)]
    local = h.index + pd.Timedelta("30min")                  # middle of the hour, local time
    return pd.DataFrame({"v": h.values, "hour": local.hour, "day": local.strftime("%Y-%m-%d")}).pivot(
        index="hour", columns="day", values="v")


def rain_windows(m, rain):
    """10-minute medians of 4 kHz minus 1 kHz, marked wet or dry. The gauge is 18 km away,
    so dry means: no rain at the gauge within about half an hour."""
    g = m.groupby(pd.to_datetime(m.unix_s, unit="s").dt.ceil("10min"))
    w = g[["b1k", "b4k"]].median()[g.size() > 0.75 * g.size().median()]
    diff = (w.b4k - w.b1k).rename("diff")
    near = rain.rolling("70min", center=True).sum()
    d = pd.concat([diff, rain.reindex(w.index).rename("mm"), near.reindex(w.index).rename("near")], axis=1).dropna()
    return d["diff"][d.mm >= 0.05], d["diff"][d.near == 0]


def tidy(ax, title, ylabel):
    ax.set_title(title, loc="left", fontsize=10)
    ax.set_ylabel(ylabel)
    ax.grid(alpha=0.25)
    ax.spines[["top", "right"]].set_visible(False)


def main():
    ref = pd.read_csv(DATA / "reference/ircel_hourly.csv", index_col=0, parse_dates=True)
    rain = pd.read_csv(DATA / "reference/rmi_beitem_rain.csv", index_col=0, parse_dates=True).rain_mm

    say("1. Unit A, November, against Zwevegem")
    n = november(ref)
    say(f"   {len(n)} points, station {n.station_pm25.min():.1f} to {n.station_pm25.max():.1f} ug/m3")
    say(f"   raw / station = {n.pm25.sum() / n.station_pm25.sum():.2f}")
    say(f"   RMSE raw {rmse(n.pm25 - n.station_pm25):.1f}, corrected {rmse(epa(n.pm25_cf1, n.station_rh) - n.station_pm25):.1f} ug/m3")

    say("\n2. Unit B, 22 to 25 December, against Zwevegem")
    b = december(UNIT_B, ref)
    say(f"   {len(b)} h, station {b.station_pm25.min():.1f} to {b.station_pm25.max():.1f} ug/m3, r = {b.pm25.corr(b.station_pm25):.2f}")
    say(f"   RMSE raw {rmse(b.pm25 - b.station_pm25):.1f}, corrected {rmse(epa(b.pm25_cf1, b.station_rh) - b.station_pm25):.1f} ug/m3")

    say("\n3. Particle counts of both units at similar station levels (> 0.3 um per 0.1 L)")
    for lo, hi in ((8, 12), (12, 16), (16, 20)):
        x, y = (d[(d.station_pm25 >= lo) & (d.station_pm25 < hi)].n03 for d in (n, b))
        if len(x) and len(y):
            say(f"   station {lo}-{hi} ug/m3: A {x.mean():.0f} ({len(x)} points), B {y.mean():.0f} ({len(y)} h), ratio {x.mean() / y.mean():.1f}")

    say("\n4. Unit A with the stopped fan, 10 to 16 December")
    f = pd.concat([december(r, ref) for r in FAN_STOPPED])
    say(f"   {len(f)} h, sensor mean {f.pm25.mean():.2f}, station mean {f.station_pm25.mean():.1f} ug/m3")
    say(f"   station >= 2 ug/m3: stopped fan max {f[f.station_pm25 >= 2].n03.max():.0f}, unit B min {b[b.station_pm25 >= 2].n03.min():.0f} counts")
    say(f"   station <  2 ug/m3: stopped fan max {f[f.station_pm25 < 2].n03.max():.0f}, unit B min {b[b.station_pm25 < 2].n03.min():.0f} counts")

    say("\n5. Sound, 4 kHz band, hourly medians")
    mic = microphone([FAN_STOPPED[0], FAN_STOPPED[2], UNIT_B])
    curve = daily_curve(mic[FAN_STOPPED[2]], f.index)
    week = curve[WEEKDAYS].dropna()
    say(f"   3 weekdays: mean spread {week.std(axis=1).mean():.1f} dB, night to day swing {np.ptp(week.mean(axis=1)):.0f} dB")
    xmas = daily_curve(mic[UNIT_B], b.index)["2026-12-25"]
    say(f"   Christmas 06-10 h minus those weekdays: {(xmas - curve[WEEKDAYS].mean(axis=1)).loc[6:9].mean():+.1f} dB")

    say("\n6. Rain, 4 kHz minus 1 kHz, 10-minute medians")
    wet_hours, boxes = 0, []
    for run in (FAN_STOPPED[0], UNIT_B):
        wet, dry = rain_windows(mic[run], rain)
        wet_hours += len(wet) / 6
        boxes += [dry, wet]
        say(f"   run {run}: wet {wet.median():+.1f} ({len(wet)} windows), dry {dry.median():+.1f} ({len(dry)}), difference {wet.median() - dry.median():+.1f} dB")
    say(f"   {wet_hours:.1f} h of sound during rain")
    (HERE / "results.txt").write_text("\n".join(OUT) + "\n", encoding="utf-8")

    A, B, S, G = "#d95f02", "#1b6ca8", "#444444", "#999999"
    fig, ax = plt.subplots(1, 2, figsize=(10, 4.6), sharex=True, sharey=True)
    for x, d, title, c in ((ax[0], n, "Unit A, November", A), (ax[1], b, "Unit B, December", B)):
        x.plot([0, 38], [0, 38], color=G, lw=1)
        x.plot(d.station_pm25, d.pm25, "o", color=c, label="raw")
        x.plot(d.station_pm25, epa(d.pm25_cf1, d.station_rh), "o", mfc="none", color=S, label="corrected")
        tidy(x, title, "PMS7003 PM2.5 (µg/m³)")
        x.set_xlabel("Zwevegem PM2.5 (µg/m³)")
        x.legend(frameon=False)
    fig.tight_layout(); fig.savefig(HERE / "fig1_two_units.png", dpi=150)

    fig, ax = plt.subplots(figsize=(7, 4.6))
    ax.plot(f.station_pm25, f.n03, "o", ms=4, color=A, label="unit A, fan stopped")
    ax.plot(b.station_pm25, b.n03, "o", ms=4, color=B, label="unit B, healthy")
    tidy(ax, "Hourly particle counts", "counts > 0.3 µm per 0.1 L")
    ax.set_xlabel("Zwevegem PM2.5 (µg/m³)"); ax.legend(frameon=False)
    fig.tight_layout(); fig.savefig(HERE / "fig2_stopped_fan.png", dpi=150)

    fig, ax = plt.subplots(1, 2, figsize=(11, 4.6), width_ratios=[3, 2])
    for day, c in zip(WEEKDAYS, ("#1b6ca8", "#5fa2d0", "#a9cce3")):
        ax[0].plot(curve.index + 0.5, curve[day], color=c, lw=2, label=pd.Timestamp(day).strftime("%a %d %b"))
    ax[0].plot(xmas.index + 0.5, xmas, color=A, lw=2, label="Christmas Day")
    tidy(ax[0], "4 kHz sound level", "dBFS, not calibrated")
    ax[0].set_xlabel("local hour"); ax[0].set_xticks(range(0, 25, 3)); ax[0].legend(frameon=False)
    ax[1].boxplot(boxes, showfliers=False, medianprops=dict(color=A))
    ax[1].set_xticks(range(1, 5), ["dry\n10 Dec", "rain\n10 Dec", "dry\n22-25 Dec", "rain\n22-25 Dec"])
    tidy(ax[1], "4 kHz minus 1 kHz", "dB")
    fig.tight_layout(); fig.savefig(HERE / "fig3_sound.png", dpi=150)


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""
Long-run CSV logger for the envStation board (PMS7003 + PDM mic + AHT21B).
  python log_env.py --serial COM4
  python log_env.py --serial COM4 --out D:\\runs --flush 300

1. Opens the port, waits 2 s, then checks every sensor for sensible data (OK / FALSE per sensor).
2. Logs everything, one CSV per type per run, named after the run's start time, in data/ next to this script:
     mic_2026-12-10_14h05.csv  pms_2026-12-10_14h05.csv  aht_2026-12-10_14h05.csv  events_2026-12-10_14h05.csv
   A 24 h run stays in one set of files (pc_time in every row has the real date).
3. Rows are kept in memory and written every --flush seconds (default 60 = 1 min), then dropped,
   so memory stays flat over 24 h. Ctrl+C writes what is left before quitting.

Every row has pc_time (laptop clock, ISO), unix_s and board_ms (board millis(), restarts at a reset).
events_*.csv holds the board's own '#' messages, resets, USB drops/reconnects, start/stop.
If the USB cable drops out, the script keeps retrying the port every 5 s.
"""
import argparse
import csv
import sys
import time
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent

BANDS = ["b63", "b125", "b250", "b500", "b1k", "b2k", "b4k", "b8k"]
STAMP = ["pc_time", "unix_s", "board_ms"]
COLUMNS = {   # board line prefix -> CSV columns after the time stamps (same order as the board prints)
    "MIC": ["rms_dbfs", "low_dbfs", "peak"] + BANDS,
    "PMS": ["pm1", "pm25", "pm10", "pm1_cf1", "pm25_cf1", "pm10_cf1", "n03", "n05", "n10", "n25", "n50", "n100"],
    "AHT": ["temp_c", "rh_pct"],
}
TYPES = list(COLUMNS) + ["EVENTS"]
# Fewest values accepted per type. Older envStation firmware sends MIC without the 8 bands
# (MIC,t_ms,rms,low,peak): those rows are kept, with the band columns left empty.
MIN_VALUES = {"MIC": 3}


def header(kind):
    return ["pc_time", "unix_s", "message"] if kind == "EVENTS" else STAMP + COLUMNS[kind]


class Store:
    """Buffers rows per type and appends them to <type>_<run start>.csv on flush()."""

    def __init__(self, out):
        self.out = out
        self.out.mkdir(parents=True, exist_ok=True)
        self.run = datetime.now().strftime("%Y-%m-%d_%Hh%M")
        self.buf = {k: [] for k in TYPES}
        self.written = {k: 0 for k in TYPES}       # rows written since the last status print

    def path(self, kind):
        return self.out / f"{kind.lower()}_{self.run}.csv"

    def add(self, kind, row):
        self.buf[kind].append(row)
        if len(self.buf[kind]) > 50000:             # far more than one flush interval: write early
            self.flush()

    def event(self, msg):
        now = datetime.now()
        self.add("EVENTS", [now.isoformat(timespec="milliseconds"), f"{now.timestamp():.3f}", msg])

    def flush(self):
        for kind, rows in self.buf.items():
            if not rows:
                continue
            path = self.path(kind)
            new = not path.exists() or path.stat().st_size == 0
            with path.open("a", newline="") as f:
                w = csv.writer(f)
                if new:
                    w.writerow(header(kind))
                w.writerows(rows)
            self.written[kind] += len(rows)
            rows.clear()


def parse(line):
    """'MIC,123,...' -> ('MIC', board_ms, [values]) or None."""
    p = line.strip().split(",")
    if p[0] not in COLUMNS:
        return None
    n, need = len(p) - 2, len(COLUMNS[p[0]])
    if not MIN_VALUES.get(p[0], need) <= n <= need:
        return None
    try:
        ms = int(p[1])
        vals = [float(v) for v in p[2:]]
    except ValueError:
        return None
    return p[0], ms, vals


def sane(kind, v):
    """(ok, short text) for one reading."""
    c = dict(zip(COLUMNS[kind], v))
    if kind == "MIC":
        if c["rms_dbfs"] <= -100:
            return False, "flat signal (check DAT wire)"
        txt = f"rms {c['rms_dbfs']:.1f} dBFS, low {c['low_dbfs']:.1f} dBFS, peak {c['peak']:.0f}"
        if c["peak"] >= 32767:
            txt += "  (clipping!)"
        return -100 < c["rms_dbfs"] < 0, txt
    if kind == "PMS":
        ok = 0 <= c["pm1"] <= c["pm25"] <= c["pm10"] <= 1000
        return ok, f"PM1 {c['pm1']:.0f}  PM2.5 {c['pm25']:.0f}  PM10 {c['pm10']:.0f} ug/m3, >0.3um {c['n03']:.0f}/0.1L"
    if kind == "AHT":
        ok = -40 <= c["temp_c"] <= 85 and 0 < c["rh_pct"] <= 100
        return ok, f"{c['temp_c']:.2f} C, {c['rh_pct']:.1f} %RH"
    return False, ""


def keep_awake(on):
    """Windows: stop the laptop from going to sleep while logging (closing the lid can still sleep it)."""
    if sys.platform != "win32":
        return
    import ctypes
    ES_CONTINUOUS, ES_SYSTEM_REQUIRED = 0x80000000, 0x00000001
    ctypes.windll.kernel32.SetThreadExecutionState(ES_CONTINUOUS | (ES_SYSTEM_REQUIRED if on else 0))


def open_port(serial, port, baud):
    ser = serial.Serial(port, baud, timeout=1)
    ser.reset_input_buffer()
    return ser


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--serial", required=True, help="serial port, e.g. COM4")
    ap.add_argument("--baud", type=int, default=115200)
    ap.add_argument("--out", default=str(HERE / "data"), help="folder for the CSVs (default: data/ here)")
    ap.add_argument("--flush", type=float, default=60, help="seconds between writes to disk (default 60)")
    a = ap.parse_args()

    try:
        import serial
    except ImportError:
        sys.exit("pyserial missing: pip install pyserial")
    try:
        ser = open_port(serial, a.serial, a.baud)
    except serial.SerialException as e:
        sys.exit(f"cannot open {a.serial}: {e}  (serial monitor or plot_mic.py still open?)")

    store = Store(Path(a.out))
    store.event(f"logger start, port {a.serial}")
    keep_awake(True)

    last = {k: None for k in COLUMNS}        # latest values per type, for the check and the status line
    seen_since_flush = {k: 0 for k in COLUMNS}
    last_board_ms = None
    warned_short = set()

    def handle(line):
        nonlocal last_board_ms
        if not line:
            return
        if line.startswith("#"):
            store.event("board: " + line.lstrip("# ").strip())
            return
        r = parse(line)
        if r is None:
            return                                   # half line after connect, noise: skip
        kind, ms, vals = r
        if last_board_ms is not None and ms < last_board_ms - 1000:
            store.event(f"board reset (board_ms {last_board_ms} -> {ms})")
        last_board_ms = ms
        missing = len(COLUMNS[kind]) - len(vals)
        if missing and kind not in warned_short:
            warned_short.add(kind)
            msg = (f"{kind} lines have {len(vals)} values, expected {len(COLUMNS[kind])}: old firmware? "
                   f"Missing columns are left empty. Reflash envStation.ino to get them.")
            print("  NOTE:", msg)
            store.event(msg)
        now = datetime.now()
        store.add(kind, [now.isoformat(timespec="milliseconds"), f"{now.timestamp():.3f}", ms]
                  + line.split(",")[2:] + [""] * missing)   # values exactly as the board printed them
        last[kind] = vals
        seen_since_flush[kind] += 1

    def readline():
        return ser.readline().decode(errors="replace").strip()

    # ---- startup check: 2 s settle, then up to 10 s more until every sensor gave a sane reading ----
    print(f"listening on {a.serial} ... (opening the port may reset the board)")
    t0 = time.time()
    ok = {k: False for k in COLUMNS}
    while time.time() - t0 < 12:
        line = readline()
        handle(line)
        if line.startswith("#"):
            print("  board:", line)
        r = parse(line)
        if r and time.time() - t0 >= 2:
            ok[r[0]] = ok[r[0]] or sane(r[0], r[2])[0]
        if time.time() - t0 >= 2 and all(ok.values()):
            break
    print()
    names = {"MIC": "microphone", "PMS": "PMS7003 particles", "AHT": "AHT21B temp/humidity"}
    for k in COLUMNS:
        if last[k] is None:
            res, txt = False, "no data received"
        else:
            res, txt = sane(k, last[k])
        print(f"  {names[k]:22s} {'OK   ' if res else 'FALSE'}  {txt}")
        store.event(f"check {k}: {'OK' if res else 'FALSE'} {txt}")
    if not all(ok.values()):
        print("\n  Not all sensors OK: logging anyway (Ctrl+C to stop and fix the wiring).")
    print(f"\nlogging to {Path(a.out).resolve()}, written every {a.flush:.0f} s. Ctrl+C to stop.\n")

    # ---- main loop ----
    next_flush = time.time() + a.flush
    try:
        while True:
            try:
                handle(readline())
            except serial.SerialException as e:
                store.event(f"USB lost: {e}")
                print(f"{datetime.now():%H:%M:%S}  USB lost, retrying every 5 s ...")
                try:
                    ser.close()
                except Exception:
                    pass
                while True:
                    time.sleep(5)
                    try:
                        ser = open_port(serial, a.serial, a.baud)
                        store.event("USB reconnected")
                        print(f"{datetime.now():%H:%M:%S}  USB reconnected")
                        break
                    except serial.SerialException:
                        pass

            if time.time() >= next_flush:
                next_flush += a.flush
                for k, n in seen_since_flush.items():
                    if n == 0:
                        store.event(f"WARNING no {k} data in the last {a.flush:.0f} s")
                store.flush()
                parts = [f"{k.lower()} +{store.written[k]}" for k in COLUMNS]
                info = []
                if last["AHT"]: info.append(f"{last['AHT'][0]:.1f} C {last['AHT'][1]:.0f} %RH")
                if last["PMS"]: info.append(f"PM2.5 {last['PMS'][1]:.0f}")
                if last["MIC"]: info.append(f"{last['MIC'][0]:.0f} dBFS")
                missing = [k for k, n in seen_since_flush.items() if n == 0]
                print(f"{datetime.now():%Y-%m-%d %H:%M:%S}  saved rows: {', '.join(parts)}   now: {', '.join(info)}"
                      + (f"   NO DATA: {', '.join(missing)}" if missing else ""))
                store.written = {k: 0 for k in TYPES}
                seen_since_flush = {k: 0 for k in COLUMNS}
    except KeyboardInterrupt:
        pass
    finally:
        store.event("logger stop")
        store.flush()
        keep_awake(False)
        try:
            ser.close()
        except Exception:
            pass
        print(f"\nstopped, everything written to {Path(a.out).resolve()}")


if __name__ == "__main__":
    main()

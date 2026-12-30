#!/usr/bin/env python3
"""
Live plot of the envStation microphone, straight from the board's serial port.
  python plot_mic.py --serial COM4
  python plot_mic.py --serial COM4 --window 300     show the last 5 minutes

Top: loudness (rms_dbfs = all, low_dbfs = below ~300 Hz, traffic). Middle: peak (32767 = clipping).
Third: PM2.5 and >0.5 um counts from the PMS lines. Bottom: temperature and humidity (AHT lines).
Close the window or Ctrl+C to stop.
"""
import argparse
import queue
import sys
import threading

import matplotlib.pyplot as plt


class Data:
    def __init__(self):
        self.mic_t, self.rms, self.low, self.peak = [], [], [], []
        self.pms_t, self.pm25, self.n05 = [], [], []
        self.aht_t, self.temp, self.rh = [], [], []

    def add(self, line):
        """Parse one serial line. Returns True if it was data."""
        p = line.strip().split(",")
        try:
            if p[0] == "MIC" and len(p) >= 5:
                self.mic_t.append(int(p[1]) / 1000); self.rms.append(float(p[2]))
                self.low.append(float(p[3])); self.peak.append(int(p[4]))
                return True
            if p[0] == "PMS" and len(p) == 14:
                self.pms_t.append(int(p[1]) / 1000); self.pm25.append(int(p[3])); self.n05.append(int(p[9]))
                return True
            if p[0] == "AHT" and len(p) == 4:
                self.aht_t.append(int(p[1]) / 1000); self.temp.append(float(p[2])); self.rh.append(float(p[3]))
                return True
        except ValueError:
            pass
        return False


def build_figure(title):
    fig, (ax1, ax2, ax3, ax4) = plt.subplots(4, 1, sharex=True, figsize=(12, 10),
                                             gridspec_kw={"height_ratios": [3, 1.2, 2, 2]})
    fig.suptitle(title)
    l_rms, = ax1.plot([], [], lw=0.8, label="rms (all)")
    l_low, = ax1.plot([], [], lw=0.8, label="low < 300 Hz (traffic)")
    ax1.set_ylabel("dBFS"); ax1.legend(loc="upper left"); ax1.grid(alpha=0.3)
    l_peak, = ax2.plot([], [], lw=0.6, color="gray")
    ax2.axhline(32767, color="red", lw=0.8, ls="--")
    ax2.set_ylabel("peak"); ax2.grid(alpha=0.3)
    l_pm, = ax3.plot([], [], color="tab:purple", label="PM2.5 ug/m3")
    ax3.set_ylabel("PM2.5 ug/m3"); ax3.grid(alpha=0.3)
    ax3b = ax3.twinx()
    l_n05, = ax3b.plot([], [], color="tab:green", lw=0.8, label="> 0.5 um / 0.1 L")
    ax3b.set_ylabel("> 0.5 um / 0.1 L")
    ax3.legend(handles=[l_pm, l_n05], loc="upper left")
    l_t, = ax4.plot([], [], color="tab:red", label="temperature C")
    ax4.set_ylabel("temp (C)"); ax4.grid(alpha=0.3)
    ax4b = ax4.twinx()
    l_rh, = ax4b.plot([], [], color="tab:blue", label="humidity %RH")
    ax4b.set_ylabel("RH (%)")
    ax4.legend(handles=[l_t, l_rh], loc="upper left")
    ax4.set_xlabel("time since board start (s)")
    fig.tight_layout()
    return fig, (ax1, ax2, ax3, ax3b, ax4, ax4b), (l_rms, l_low, l_peak, l_pm, l_n05, l_t, l_rh)


def draw(d, axes, lines, window):
    l_rms, l_low, l_peak, l_pm, l_n05, l_t, l_rh = lines
    l_rms.set_data(d.mic_t, d.rms); l_low.set_data(d.mic_t, d.low); l_peak.set_data(d.mic_t, d.peak)
    l_pm.set_data(d.pms_t, d.pm25); l_n05.set_data(d.pms_t, d.n05)
    l_t.set_data(d.aht_t, d.temp); l_rh.set_data(d.aht_t, d.rh)
    for ax in axes:
        ax.relim(); ax.autoscale_view()
    series = [x for x in (d.mic_t, d.pms_t, d.aht_t) if x]
    if series:
        end = max(x[-1] for x in series)
        start = max(0, end - window) if window > 0 else min(x[0] for x in series)
        axes[0].set_xlim(start, end + 0.5)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--serial", required=True, help="serial port, e.g. COM4")
    ap.add_argument("--baud", type=int, default=115200)
    ap.add_argument("--window", type=float, default=120, help="seconds shown (0 = all)")
    a = ap.parse_args()

    try:
        import serial
    except ImportError:
        sys.exit("pyserial missing: pip install pyserial")
    try:
        ser = serial.Serial(a.serial, a.baud, timeout=0.1)
    except serial.SerialException as e:
        sys.exit(f"cannot open {a.serial}: {e}  (Arduino serial monitor still open?)")

    lines_q, stop = queue.Queue(), threading.Event()

    def reader():
        buf = b""
        while not stop.is_set():
            try:
                buf += ser.read(4096)
            except Exception as e:
                lines_q.put(f"# serial error: {e}")
                return
            *done, buf = buf.split(b"\n")
            for raw in done:
                lines_q.put(raw.decode(errors="replace").strip())

    threading.Thread(target=reader, daemon=True).start()

    d = Data()
    fig, axes, lines = build_figure(f"envStation mic live - {a.serial}")
    plt.ion(); plt.show()
    try:
        while plt.fignum_exists(fig.number):
            got = False
            while not lines_q.empty():
                line = lines_q.get()
                if line.startswith("#"):
                    print(line)                  # board status / warnings
                elif line:
                    got |= d.add(line)
            if got:
                draw(d, axes, lines, a.window)
            plt.pause(0.2)
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        ser.close()


if __name__ == "__main__":
    main()

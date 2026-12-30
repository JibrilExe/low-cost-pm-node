# Low-cost PM node

A small air quality node with a PMS7003 particle sensor, a temperature and humidity sensor and a microphone, in a 3D-printed housing. It logs over USB to a PC.

![The node, front view](hardware/photos/node_front.jpg)

This repository holds the design, code and data behind the EGU27 abstract *Same Label, Different Sensor: Lessons Learned from a Low-Cost Particle Sensor Setup*.

## What we found

All comparisons are with the official station in Zwevegem (Belgium), about 4 km away.

| | Unit A, November | Unit B, December |
|---|---|---|
| Data | 13 points | 67 hours |
| RMSE, raw | 12.5 µg/m³ | 2.7 µg/m³ |
| RMSE, corrected | 1.5 µg/m³ | 7.6 µg/m³ |

- Both units were sold as PMS7003. The same published correction ([Barkjohn et al., 2021](https://doi.org/10.5194/amt-14-4617-2021)) fixed unit A and made unit B worse.
- After a rocket crash, the fan of unit A no longer turned. It kept sending normal-looking data for 108 hours, with a mean of 0.1 µg/m³ while the station measured 5.3.
- In clean air (station below 2 µg/m³), the counts of the stopped and the healthy sensor overlap. A reading near zero does not prove that the air is clean.

![Raw and corrected PM2.5 of both units against the station](analysis/fig1_two_units.png)

![Particle counts with a stopped fan and with a healthy sensor](analysis/fig2_stopped_fan.png)

## Build it

| Part | Job |
|---|---|
| ESP32 DevKit | reads the sensors |
| Plantower PMS7003 | particles |
| AHT21B | temperature and humidity |
| M5Stack PDM Unit (SPM1423) | sound level |
| Hub, roof, leg and sensor holder from [hardware/enclosure](hardware/enclosure) | housing, printed in PETG |

![Wiring](hardware/wiring.svg)

![The node without its roof, with the sensors and wiring](hardware/photos/node_open.jpg)

1. Print the STL files. The SolidWorks files are there if you want to change something.
2. Wire the sensors as in the diagram. The AHT21B goes on 3.3 V, not 5 V.
3. Flash [envStation.ino](firmware/envStation/envStation.ino) with the Arduino IDE (ESP32 core 3.x).
4. Log to CSV, with your own serial port:

```
pip install -r requirements.txt
python logger/log_env.py --serial COM4
```

Before you trust the data, check that the fan turns, and check again after every knock or fall. Then compare the node with a reference station for a few days.

`logger/plot_mic.py` shows live data. `logger/plot_logs.py` plots a finished run.

## Repeat the analysis

```
python analysis/analyse.py
```

This takes under a minute and rewrites [results.txt](analysis/results.txt) and the figures. The data files are described in [data/README.md](data/README.md).

## Limits

- The two units never ran side by side. Weather and placement differ between the two periods.
- The correction uses the humidity measured at the station.
- The station is 4 km away, so this is a comparison and not a calibration.
- The station data were not yet validated when downloaded.
- Sound is in dBFS and is not calibrated. The rain gauge is 18 km away.

## Licence

Code: [MIT](LICENSE). Hardware files: [CERN-OHL-P-2.0](https://ohwr.org/cern_ohl_p_v2.txt). Our data, figures and text: [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). The reference data belong to IRCEL-CELINE and RMI, see [data/README.md](data/README.md).

Cedric Mekeirle, 2026

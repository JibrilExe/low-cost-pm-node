# Data

Pandas reads the `.csv.gz` files directly.

## november: unit A, 25 and 26 November 2026

Recorded with the flight computer of the rocket, not with the firmware in this repository. The sensor was bare in the first three sessions and inside the rocket in the others.

- `pms_*.csv`: about one reading per second. `t_ms` is the time since the board started. The file name is the local start time.
- `cars_*.csv`: moments when a car passed, marked by hand. They link the board clock to the PC clock.
- `pms_20261125_233738.csv` is the full night. The others are short sessions.

## december: the node

| Run | Sensor |
|---|---|
| `2026-12-10_01h17`, `2026-12-13_00h57`, `2026-12-13_09h32` | unit A, **fan not turning**: do not use as PM data |
| `2026-12-22_21h52` | unit B, healthy |

- `pms_*`: particles, once per second
- `aht_*`: temperature and humidity, every 2 seconds
- `mic_*`: sound level, ten times per second. No audio was stored. Long runs are split into one file per day.
- `events_*`: messages from the logger

## Columns

| Column | Meaning |
|---|---|
| `pc_time`, `unix_s`, `board_ms` | local time, Unix time, time since the board started |
| `pm1`, `pm25`, `pm10` | µg/m³, "atmospheric" output of the sensor |
| `pm1_cf1`, `pm25_cf1`, `pm10_cf1` | µg/m³, "CF=1" output, used by the correction |
| `n03` to `n100` | particles larger than 0.3, 0.5, 1.0, 2.5, 5.0 and 10 µm, per 0.1 L |
| `temp_c`, `rh_pct` | °C and % |
| `rms_dbfs`, `low_dbfs`, `peak` | full level, level below about 300 Hz, largest sample |
| `b63` to `b8k` | level per octave band, dBFS |

## reference: not our data

- `ircel_hourly.csv`: PM2.5 and humidity in Zwevegem (44N052) and PM2.5 in Menen (40MN01). Source: [IRCEL-CELINE](https://irceline.be/en/documentation/open-data), CC BY 4.0. Real-time values, not yet validated. We selected and renamed columns. Times are the end of the hour, in UTC.
- `rmi_beitem_rain.csv`: rain per 10 minutes in Beitem (6414), in mm. Source: [RMI](https://opendata.meteo.be), CC BY 4.0. We selected and renamed columns. Times are in UTC.

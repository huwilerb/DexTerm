# DexTerm 🩸🖥️

![DexTerm](./doc/imgs/dexterm.jpeg)
DexTerm is a Terminal User Interface (TUI) and a Command Line Interface (CLI)
designed to monitor and visualize glucose levels using the Dexcom API.
It allows users to fetch, display, and plot glucose data directly in the terminal,
providing a seamless experience for managing and tracking blood sugar levels.

> [!warning]
> This library is still a work in progress and not "production ready". Feel free
> to try it, to contribute and report bugs.

## Features

- **Configuration Management**: Easily configure Dexcom API credentials and
  other settings. ✅
- **Fetch last measurement**: Fetch last measurement with one CLI command. ✅
- **Read last measurement**: Read last fetched measurement and use them with other
  terminal tools. ✅
- **Real-time Data Fetching**: Automatically fetch glucose data every 5 minutes.✅
- **Historical Data**: Keep every reading locally, view and summarize it over
  customizable time ranges.✅
- **Terminal Plotting**: Visualize glucose data directly in the terminal using
  `plotext`, plus one-line sparklines.✅
- **Alarms and Notifications**: Alarms for urgent low, low, high, fast changes
  and missing data, as desktop notifications or through your own command.✅

## Installation

### Prerequisites

- Python 3.12 or higher
- `uv` for dependency management

### Steps

1. **Clone the Repository**:

   ```bash
   git clone https://github.com/huwilerb/dexterm.git
   cd dexterm

   ```

2. **Install dependencies**

   ```bash
   uv sync
   ```

   The `dexterm` command is then available with `uv run dexterm`, or directly
   once the virtual environment is activated (`source .venv/bin/activate`).

## Usage

### Configure your Dexcom account

```bash
dexterm settings username <your-dexcom-username>
dexterm settings user-region ous      # us, ous (outside US) or jp
dexterm settings glucose-unit mmol_l  # mg_dl (default) or mmol_l
dexterm settings show                 # check that "Credentials validity" is True
```

Set the target range used by `stats` and the charts, in your unit:
`dexterm settings target-range 3.9 10` (default 70–180 mg/dL).

Every setting command accepts `--reset` to restore its default value, and
`dexterm settings reset` removes the whole settings file.

The password is never stored by DexTerm. Provide it in one of these ways:

- **Env file**: put `DEXTERM_USERNAME=...` and `DEXTERM_PASSWORD=...` in a file
  and point DexTerm to it with `dexterm settings envfile path/to/file.env`.
- **Environment variables**: export `DEXTERM_USERNAME` / `DEXTERM_PASSWORD`
  (they take precedence over the env file).
- **Prompt**: `dexterm glucose update --ask-password` asks for it (hidden input).

### Fetch and read glucose data

```bash
dexterm glucose update          # fetch the last 24 hours (history + latest value)
dexterm glucose current         # e.g. "6.7 mmol/L →"
dexterm glucose current --json  # raw cached data, for scripts
dexterm glucose current --spark # adds a sparkline of the last 2 hours
dexterm glucose status          # age of the cached reading, watcher state
```

`current` and `status` only read the cache, so they are fast and work offline;
they exit with code 1 when no data has been fetched yet.

### History and statistics

Dexcom only serves the last 24 hours, so DexTerm keeps every reading it fetches
in a local SQLite database (`~/.local/share/dexterm/history.db` on Linux,
readable by you only). `glucose update` stores the last 24 hours, and
`glucose watch` (below) recovers what it missed when restarted within 24 hours.

```bash
dexterm glucose history                      # last 24 hours, as a table
dexterm glucose history --since 3h           # also 90m, 7d, 2w...
dexterm glucose history --from 2026-11-01 --to "2026-11-08 12:00"
dexterm glucose history --since 7d --format csv > week.csv   # or --format json
dexterm glucose stats                        # last 14 days
dexterm glucose stats --since 30d --json
```

`stats` shows the number of readings compared to the expected one every
5 minutes, the average, standard deviation and coefficient of variation,
min/max, and the time below, in and above the standard target range
(70–180 mg/dL, i.e. 3.9–10.0 mmol/L). Values are stored in mg/dL and shown in
your configured unit.

### Charts

```bash
dexterm glucose plot                         # last 24 hours
dexterm glucose plot --since 3d              # same period options as history
dexterm glucose plot --width 120 --height 30 # default: terminal size
```

The chart shows the target range (70–180 mg/dL, 3.9–10.0 mmol/L) as two
lines, low values in red and high values in yellow. The curve is broken where
readings are missing for more than 10 minutes, instead of drawing a straight
line over the gap. Colors are disabled when the output is not a terminal or
when `NO_COLOR` is set.

### Daily profile

```bash
dexterm glucose profile                  # last 14 days overlaid on 24 hours
dexterm glucose profile --since 30d
dexterm glucose profile --format table   # one row per hour; also json, csv
```

Like the ambulatory glucose profile (AGP) of CGM reports, readings are grouped
by time of day (15-minute bins for the chart, hourly for the table and the
exports) and each group shows its median, the band holding the middle half of
the values (25–75 %) and the band holding nearly all of them (5–95 %). The
table also gives the time below, in and above the target range for each hour.
Groups with fewer than 5 readings are left empty, and a warning tells when the
period is shorter than 14 days or has less than 70 % of the expected readings.

`dexterm glucose current --spark` prints something like `6.7 mmol/L → ▃▄▅▅▆▅▄▃`:
one block per 5 minutes over the last 2 hours (blank when a reading is
missing), handy in a status bar since it only reads local data.

### Automatic updates

`dexterm glucose watch` keeps the cache and the history up to date until you
stop it (Ctrl+C).
It follows the sensor: it asks for the next reading about 30 seconds after it
is expected (every 5 minutes), keeps the Dexcom session open between requests,
retries with an increasing delay (up to 15 minutes) when the network or
Dexcom fails, and stops right away on wrong credentials so the account doesn't
get locked. `dexterm glucose status` tells whether it is running and shows the
last error.

To run it in the background on Linux, install it as a systemd user service:

```bash
dexterm service install
systemctl --user daemon-reload
systemctl --user enable --now dexterm.service
journalctl --user -u dexterm.service -f   # logs
```

The service can't ask for a password and doesn't see your shell variables:
configure an env file with `dexterm settings envfile`. To remove it, run
`systemctl --user disable --now dexterm.service`, then `dexterm service uninstall`.

### Alarms

> [!warning]
> DexTerm alarms are a convenience on top of the Dexcom app alarms, **never a
> replacement**. They come a few minutes after the sensor (sensor → phone →
> Dexcom servers → DexTerm), and they stay silent when the computer sleeps,
> the network is down or the watcher is not running. Keep the Dexcom app
> alarms on.

Alarms are checked by `dexterm glucose watch` (or the systemd service) after
every poll:

| Alarm | Default | Repeats while it lasts |
|---|---|---|
| Urgent low (always on) | ≤ 55 mg/dL (3.1 mmol/L) | every 5 min |
| Low | ≤ 70 mg/dL (3.9 mmol/L) | every 15 min |
| High | ≥ 250 mg/dL (13.9 mmol/L) | every 2 h |
| Fast change (off by default) | Dexcom ↓↓ or ↑↑ trend | every 30 min |
| No data | no new reading for 20 min, or the watcher stopped on an error | every 30 min |

An alarm ends once the value is 5 mg/dL past its threshold, so a value
hovering around it doesn't trigger a series of alarms. A notification tells
when the value is back in range (`dexterm alarm disable recovery` to turn it
off). The defaults are starting points, not recommendations: set them to
what you and your care team decided.

```bash
dexterm alarm show                 # settings, snoozes, active alarms
dexterm alarm set low 4.2          # in your unit; also urgent-low, high
dexterm alarm set stale 30         # minutes without data
dexterm alarm enable fast          # or disable; also low, high, stale, recovery, desktop
dexterm alarm snooze high 2h       # or `snooze all 1h`; urgent low: 30 min max
dexterm alarm unsnooze
dexterm alarm test                 # sends a test notification through every channel
```

Notifications go to the watcher logs, to the desktop (`notify-send` on Linux,
critical urgency for urgent lows; macOS notifications) and, optionally, to a
command of yours, which gets the details in `DEXTERM_ALARM`, `DEXTERM_EVENT`
(`alarm`, `recovered` or `test`), `DEXTERM_URGENT`, `DEXTERM_TITLE`,
`DEXTERM_MESSAGE`, `DEXTERM_VALUE`, `DEXTERM_VALUE_MG_DL`, `DEXTERM_UNIT`,
`DEXTERM_TREND` and `DEXTERM_TIME`. For example, to get them on your phone
with [ntfy](https://ntfy.sh):

```bash
dexterm alarm command 'curl -s -H "Title: $DEXTERM_TITLE" -d "$DEXTERM_MESSAGE" ntfy.sh/<your-private-topic>'
dexterm alarm test
```

Add `--verbose` (or `-v`) before the sub-command for more output, e.g.
`dexterm -v settings username alice`.

## Development

```bash
uv run pytest
```

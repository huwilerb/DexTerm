<p align="center">
  <img src="doc/imgs/dexterm.jpeg" alt="DexTerm logo" width="160">
</p>

<h1 align="center">DexTerm</h1>

<p align="center">
  <b>Your Dexcom glucose data, right in your terminal.</b><br>
  Live value, history, charts, daily profile, alarms and a full-screen dashboard.
</p>

<p align="center">
  <img alt="Python 3.12+" src="https://img.shields.io/badge/python-3.12%2B-3776AB?logo=python&logoColor=white">
  <img alt="License GPL-3.0" src="https://img.shields.io/badge/license-GPL--3.0-blue">
  <img alt="Built with Textual" src="https://img.shields.io/badge/TUI-Textual-5a4fcf">
  <img alt="Status: work in progress" src="https://img.shields.io/badge/status-work%20in%20progress-orange">
</p>

<p align="center">
  <img src="doc/imgs/tui.svg" alt="The DexTerm dashboard (demo data)" width="900">
  <br><sub>The <code>dexterm tui</code> dashboard, with demo data.</sub>
</p>

> [!important]
> DexTerm is a personal, open source project. It is **not a medical device**
> and is **not affiliated with or endorsed by Dexcom**. Don't make treatment
> decisions from it, and keep the alarms of the official Dexcom app on.

## ✨ Highlights

- 🩸 **Current value at a glance**: `6.7 mmol/L → ▃▄▅▅▆▅▄▃`, ready for your
  status bar.
- 🔄 **Automatic updates** that follow the sensor's 5-minute rhythm, as a
  background service, and recover readings missed while offline.
- 🗃️ **Local history** in SQLite: Dexcom only keeps 24 hours, DexTerm keeps
  everything, readable by you only.
- 📈 **Charts and statistics**: time in range, average, variability, coverage,
  and an AGP-style **daily profile**.
- 🔔 **Alarms** for urgent low, low, high, fast changes and missing data, as
  desktop notifications or pushed to your phone through your own command.
- 🖥️ **A full-screen dashboard** built with [Textual](https://textual.textualize.io/).
- 🧰 **Script-friendly**: JSON and CSV exports, meaningful exit codes, `NO_COLOR`
  support.
- 🔒 **Your password is never stored**: it comes from an env file, environment
  variables or a hidden prompt.

## 🚀 Quick start

**1. Install** ([uv](https://docs.astral.sh/uv/) and Python 3.12+ required):

```bash
uv tool install git+https://github.com/huwilerb/DexTerm
```

**2. Connect your Dexcom Share account** (the one your Dexcom app uses, with
Share enabled):

```bash
mkdir -p ~/.config/dexterm
printf 'DEXTERM_USERNAME=you@example.com\nDEXTERM_PASSWORD=...\n' > ~/.config/dexterm/dexcom.env
chmod 600 ~/.config/dexterm/dexcom.env

dexterm settings envfile ~/.config/dexterm/dexcom.env
dexterm settings user-region ous      # us, ous (outside the US) or jp
dexterm settings glucose-unit mmol_l  # or mg_dl (default)
dexterm settings show                 # "Credentials validity" should be True
```

**3. Fetch your data and look at it:**

```bash
dexterm glucose update     # the last 24 hours
dexterm glucose current    # 6.7 mmol/L →
dexterm tui                # the dashboard
```

**4. Keep it up to date in the background** (Linux, systemd):

```bash
dexterm service install
systemctl --user daemon-reload
systemctl --user enable --now dexterm.service
```

## 📸 A tour

<table>
  <tr>
    <td align="center">
      <img src="doc/imgs/plot.svg" alt="dexterm glucose plot (demo data)"><br>
      <code>dexterm glucose plot</code>: the last 24 hours with your target range.
    </td>
  </tr>
  <tr>
    <td align="center">
      <img src="doc/imgs/profile.svg" alt="dexterm glucose profile (demo data)"><br>
      <code>dexterm glucose profile</code>: 14 days overlaid on one day, median and percentile bands.
    </td>
  </tr>
</table>

<sub>Screenshots use generated demo data.</sub>

## 🧭 Commands

| Command | What it does |
|---|---|
| `dexterm tui` | Full-screen dashboard: value, chart, stats, history, profile, alarms |
| `dexterm glucose current [--spark] [--json]` | Latest value, with an optional 2-hour sparkline |
| `dexterm glucose update` | Fetch the last 24 hours from Dexcom |
| `dexterm glucose watch` | Keep fetching each new reading, check alarms |
| `dexterm glucose status` | Data freshness, watcher state, active alarms |
| `dexterm glucose history [--format table\|json\|csv]` | Stored readings of a period |
| `dexterm glucose stats [--json]` | Time in range, average, SD/CV, coverage |
| `dexterm glucose plot` | Chart of a period |
| `dexterm glucose profile [--format chart\|table\|json\|csv]` | Daily profile (AGP-style) |
| `dexterm alarm show\|set\|enable\|disable\|snooze\|test\|...` | Alarm settings and snoozes |
| `dexterm settings ...` | Account, unit, target range |
| `dexterm service install\|uninstall` | Background service (systemd) |

Periods work the same everywhere: `--since 3h` (also `90m`, `7d`, `2w`) or
`--from 2026-11-01 --to "2026-11-08 12:00"`. Every command has `--help`.

## 📖 Guide

<details>
<summary><b>🔑 Account and settings</b></summary>

```bash
dexterm settings envfile path/to/file.env  # file with DEXTERM_USERNAME / DEXTERM_PASSWORD
dexterm settings username <username>       # or store the username in the settings
dexterm settings user-region ous           # us, ous or jp
dexterm settings glucose-unit mmol_l       # mg_dl or mmol_l
dexterm settings target-range 3.9 10       # in your unit; default 70-180 mg/dL
dexterm settings show
```

The password is never written by DexTerm. Provide it through:

- an **env file** (`dexterm settings envfile`): keep it private with `chmod 600`;
- **environment variables** `DEXTERM_USERNAME` / `DEXTERM_PASSWORD`, which take
  precedence over the env file;
- a **hidden prompt**: `dexterm glucose update --ask-password`.

Every setting command accepts `--reset`, and `dexterm settings reset` removes
the whole settings file. Add `-v` before a command for more output:
`dexterm -v settings username alice`.

</details>

<details>
<summary><b>🩸 Current value and status bars</b></summary>

```bash
dexterm glucose current          # 6.7 mmol/L →
dexterm glucose current --spark  # 6.7 mmol/L → ▃▄▅▅▆▅▄▃
dexterm glucose current --json   # raw data, for scripts
dexterm glucose status           # freshness, watcher, alarms
```

These commands only read local data: they are instant, work offline and exit
with code 1 when nothing was fetched yet. The sparkline has one block per
5 minutes over the last 2 hours, blank where a reading is missing, which makes
stale data visible at a glance.

</details>

<details>
<summary><b>🔄 Automatic updates</b></summary>

`dexterm glucose watch` keeps the cache and the history up to date until you
stop it. It asks for the next reading about 30 seconds after it is expected,
keeps the Dexcom session open, fetches everything missed since the last stored
reading (up to 24 hours, the most Dexcom keeps), backs off when the network or
Dexcom fails, and stops right away on wrong credentials so your account doesn't
get locked.

As a systemd user service (Linux):

```bash
dexterm service install
systemctl --user daemon-reload
systemctl --user enable --now dexterm.service
journalctl --user -u dexterm.service -f      # logs
systemctl --user restart dexterm.service     # after changing settings
```

The service can't prompt for a password and doesn't see your shell variables:
use an env file. To remove it: `systemctl --user disable --now dexterm.service`,
then `dexterm service uninstall`.

</details>

<details>
<summary><b>📊 History, statistics and charts</b></summary>

```bash
dexterm glucose history --since 7d --format csv > week.csv
dexterm glucose stats --since 30d
dexterm glucose plot --since 3d --width 120 --height 30
dexterm glucose profile --format table
```

- **History** lives in `~/.local/share/dexterm/history.db` (Linux), in mg/dL,
  shown in your unit. `glucose update` stores the last 24 hours, `watch` every
  new reading.
- **Stats**: readings compared to the expected one every 5 minutes, average,
  standard deviation and coefficient of variation, min/max, and time below, in
  and above your target range.
- **Charts** show your target range, lows in red and highs in yellow, and break
  the curve over gaps longer than 10 minutes instead of drawing a misleading
  straight line. Colors are off when the output isn't a terminal or `NO_COLOR`
  is set.
- **Daily profile**: readings grouped by time of day, with the median, the
  25–75 % band and the 5–95 % band, like the ambulatory glucose profile (AGP)
  of CGM reports. The table adds the time in range per hour. A warning tells
  when the period is shorter than 14 days or less than 70 % complete.

</details>

<details>
<summary><b>🔔 Alarms</b></summary>

> [!warning]
> DexTerm alarms complement the Dexcom app alarms and **never replace them**.
> They come a few minutes after the sensor (sensor → phone → Dexcom servers →
> DexTerm), and stay silent when the computer sleeps, the network is down or
> the watcher isn't running.

They are checked by `glucose watch` (or the service) after every poll:

| Alarm | Default | Repeats while it lasts |
|---|---|---|
| Urgent low (always on) | ≤ 55 mg/dL (3.1 mmol/L) | every 5 min |
| Low | ≤ 70 mg/dL (3.9 mmol/L) | every 15 min |
| High | ≥ 250 mg/dL (13.9 mmol/L) | every 2 h |
| Fast change (off by default) | Dexcom ↓↓ or ↑↑ trend | every 30 min |
| No data | no reading for 20 min, or the watcher stopped on an error | every 30 min |

An alarm ends 5 mg/dL past its threshold, so a value hovering around it doesn't
trigger a series of alarms, and a notification tells when you're back in range.
The defaults are starting points, not recommendations: use the values you and
your care team decided.

```bash
dexterm alarm show
dexterm alarm set low 4.2          # in your unit; also urgent-low, high, stale (minutes)
dexterm alarm enable fast          # or disable: low, high, fast, stale, recovery, desktop
dexterm alarm snooze high 2h       # or all; urgent low: 30 min at most
dexterm alarm unsnooze
dexterm alarm test                 # check that notifications reach you
```

Notifications go to the logs, to your desktop (`notify-send` on Linux, critical
for urgent lows; macOS notifications) and optionally to a command of yours. It
gets the details in `DEXTERM_ALARM`, `DEXTERM_EVENT` (`alarm`, `recovered`,
`test`), `DEXTERM_URGENT`, `DEXTERM_TITLE`, `DEXTERM_MESSAGE`, `DEXTERM_VALUE`,
`DEXTERM_VALUE_MG_DL`, `DEXTERM_UNIT`, `DEXTERM_TREND` and `DEXTERM_TIME`. For
example, to get alarms on your phone with [ntfy](https://ntfy.sh):

```bash
dexterm alarm command 'curl -s -H "Title: $DEXTERM_TITLE" -d "$DEXTERM_MESSAGE" ntfy.sh/<your-private-topic>'
dexterm alarm test
```

</details>

<details>
<summary><b>🖥️ Dashboard</b></summary>

`dexterm tui` opens a full-screen dashboard with the current value in big
digits, the watcher state, active alarms and four tabs: **Overview** (chart and
time in range for today and 14 days), **History**, **Profile** and **Alarms**.

| Key | Action |
|---|---|
| `1` `2` `3` `4` | Chart over 3, 6, 12 or 24 hours |
| `s` / `u` | Snooze all alarms 30 min / remove snoozes |
| `r` | Refresh now |
| `q` | Quit |

It only reads local data and refreshes every 15 seconds: keep `glucose watch`
or the service running to feed it.

</details>

## 🛠️ Development

```bash
git clone https://github.com/huwilerb/DexTerm.git
cd DexTerm
uv sync
uv run pytest
uv run dexterm --help
```

The test suite never touches your real settings or data, never calls Dexcom
and never pops real notifications.

## 🗺️ Roadmap

- [x] Settings, password kept out of the settings file
- [x] Automatic updates and systemd service
- [x] Local history, statistics, charts, daily profile
- [x] Alarms with desktop and custom notifications
- [x] Full-screen dashboard
- [ ] Import older history from a Dexcom Clarity CSV export
- [ ] Let the dashboard fetch data itself when no watcher runs
- [ ] Warn when the env file is readable by other users

Ideas, bug reports and pull requests are welcome.

## 📄 License

[GPL-3.0](LICENSE). Dexcom is a trademark of Dexcom, Inc.; DexTerm uses the
Dexcom Share service through [pydexcom](https://github.com/gagebenne/pydexcom).

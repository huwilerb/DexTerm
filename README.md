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
- **Real-time Data Fetching**: Automatically fetch glucose data every 5 minutes.❌
- **Historical Data**: View and plot historical glucose data over customizable
  time ranges.❌
- **Terminal Plotting**: Visualize glucose data directly in the terminal using
  `plotille`.❌
- **Alarms and Notifications**: Set alarms for high/low glucose levels
  (feature in development).❌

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
dexterm glucose update          # fetch the latest reading and cache it
dexterm glucose current         # e.g. "6.7 mmol/L →"
dexterm glucose current --json  # raw cached data, for scripts
dexterm glucose status          # age of the cached reading, stale or not
```

`current` and `status` only read the cache, so they are fast and work offline;
they exit with code 1 when no data has been fetched yet.

Add `--verbose` (or `-v`) before the sub-command for more output, e.g.
`dexterm -v settings username alice`.

## Development

```bash
uv run pytest
```

# pymc-observer

Observer for [MeshCore](https://github.com/meshcore-dev/meshcore) LoRa networks using [pyMC_Core](https://github.com/rightup/pyMC_Core) (SX1262 SPI HAT).

## Requirements

- Python 3.11+
- Raspberry Pi with SPI enabled and SX1262 HAT (or supported profile)
- [uv](https://docs.astral.sh/uv/) (recommended) or `pip`

## Setup with uv

```bash
cd pyMC_Observer
uv sync --extra dev
# Optional: MQTT relay module (aiomqtt)
uv sync --extra dev --extra mqtt
# Optional: repeater telemetry MQTT (+ Home Assistant discovery)
uv sync --extra dev --extra repeater_telemetry
```

Run tools inside the project env:

```bash
uv run mc-observer --help
uv run mc-observer-serve --help
```

## Configuration

Copy and edit [`config.example.json`](config.example.json) in the repo root. Point commands at it with `--config` or set `MC_OBSERVER_CONFIG`.

- **`repeaters`**: `enabled`, `alias`, `publicKey`, `path` (empty = direct; non-empty = hop list, e.g. `["01","CF","23"]`), `credentials` for **MeshCore login** (one wire password per attempt; may be empty):
  - **`password`** (recommended): if this key is present, its value is always sent as the login password (including empty string).
  - **Legacy:** if `password` is omitted, the wire password is taken from **`guest`** when that key is present, else **`admin`** when present, else `""`.
- **`radio`**: `driver` (`sx1262`), `profile` (`waveshare`, `uconsole`, `meshadv-mini`), pins/modulation overrides, and LoRa air interface:
  - **`frequency`** (integer Hz) or **`frequency_mhz`** (number, e.g. `869.618`)
  - **`bandwidth`** (integer Hz) or **`bandwidth_khz`** (number, e.g. `62.5`)
  - **`spreading_factor`** (integer, e.g. `8`)
  - **`coding_rate`** (integer **4–8**: LoRa denominator for 4/4 … 4/8; use **`8`** for coding rate 4/8, as expected by pyMC_Core’s SX1262 driver)
  - If both `frequency` and `frequency_mhz` (or `bandwidth` / `bandwidth_khz`) are set, they must agree after conversion.
- **`node`**: `name`, optional **`iata`** — three letters `A–Z` (e.g. airport-style code). Required when the **`letsmesh`** module is enabled (used in MQTT topic paths). **Identity (Ed25519 seed)**: the observer’s `LocalIdentity` is persisted so LetsMesh MQTT topics and JWTs stay stable across restarts. Precedence: environment **`MC_OBSERVER_IDENTITY`** (path to a file), else optional **`identityPath`** / **`identity_path`** on `node` (absolute path, or relative to the process working directory), else a default under **`XDG_STATE_HOME`** (`~/.local/state/pymc-observer/identity` when unset). On Windows the default is **`%LOCALAPPDATA%\pymc-observer\identity`**. The file is raw **32** or **64** bytes (pyMC_Core seed / firmware expanded format); it is created on first run with restrictive permissions where supported (**`0o600`**). Treat it as a **secret**; back it up if you rely on a stable LetsMesh identity.
- **`service`**: `logLevel`, and optional **`modules`** — pluggable handlers for each observed packet (same `MeshNode` / radio session). If `modules` is omitted, a single **`logging`** module is assumed (same `OBS …` lines as before). See [NON_COMPANION_MQTT_RELAY.md](NON_COMPANION_MQTT_RELAY.md) for LetsMesh relay details.

### Observer modules (`service.modules`)

Each entry is a JSON object with **`type`**: `logging`, `letsmesh`, or `repeater_telemetry_mqtt`.

- **`logging`**: `enabled` (default `true`) — writes one `OBS …` log line per packet.
- **`letsmesh`**: publishes over **WSS** MQTT to one or more brokers. MQTT topics remain `meshcore/{IATA}/{PUBLIC_KEY}/…` (public key hex is **uppercase** in topics and in the MQTT username). Set **`node.iata`** when this module is enabled. Optional **`brokers`**: JSON array of `{"host","port"}` objects; optional **`audience`** / **`jwtAudience`** per entry (JWT `aud`, defaults to `host` if omitted). If **`brokers`** is omitted, the default is LetsMesh.net **US + EU** (`mqtt-us-v1` / `mqtt-eu-v1`, port **443**). **Repeater-style telemetry**: **`statusInterval`** / **`status_interval`** (seconds, default `300`; use `0` to disable only the periodic heartbeat — an initial **online** status is still sent on connect, and **offline** on shutdown), **`model`** (string in status JSON, default `pyMC-Observer`), **`firmwareVersion`** / **`firmware_version`** (optional string for MQTT status `firmware_version`; set this to the **MeshCore firmware / companion version** your map expects if the UI shows “unknown”. If omitted, the default is `«pymc-observer version» pymc-core-«installed»`), **`disallowedPacketTypes`** / **`disallowed_packet_types`** (array of payload type **names** such as `REQ` / `ADVERT`; invalid names are ignored). Packet bodies on the `packets` topic match the pyMC_Repeater **PacketRecord** layout plus a top-level envelope (`timestamp`, `origin_id`) as on LetsMesh brokers. **JWT refresh**: before **80%** of **`jwtTtlSec`** elapses, sessions reconnect so the MQTT password token is renewed. **Owner (LetsMesh JWT)**: optional MQTT password JWT claims — **`owner`** / **`ownerPublicKey`** / **`owner_public_key`** (exactly **64** hex chars), and **`email`** / **`ownerEmail`** / **`owner_email`** (must contain `@`). These are embedded only in the signed JWT, not in packet JSON. On each broker connect it also publishes a **signed synthetic ADVERT** (MQTT `packets` topic only) so LetsMesh can classify this pubkey as a **companion**; that message is **not** transmitted on LoRa. Other optional fields: **`qos`**, **`queueMax`**, **`keepalive`** (default `120`), **`reconnectMinSec`** / **`reconnectMaxSec`**, **`clientId`**, **`jwtTtlSec`**. Install the **`mqtt`** extra (`uv sync --extra mqtt`).
- **`repeater_telemetry_mqtt`**: polls each enabled repeater on the configured **`cron`** schedule and publishes one JSON result per repeater to **`meshcore/{OBSERVER_PUBLIC_KEY}/repeater_status`** over plain TCP MQTT. Required fields: **`host`**, **`port`**, **`cron`**. Optional fields: **`username`**, **`password`**, **`useTls`**, **`qos`**, **`keepalive`**, **`clientId`**, **`reconnectMinSec`** / **`reconnectMaxSec`**, **`timezone`** (IANA name, default UTC), **`jitterMaxSec`**, **`runOnStart`**. Optional Home Assistant MQTT discovery: **`homeAssistantDiscovery`** / **`home_assistant_discovery`** (default `false`) and **`homeAssistantDiscoveryPrefix`** / **`home_assistant_discovery_prefix`** (default **`homeassistant`**). When enabled, the module publishes retained discovery configs for each repeater on connect so HA can auto-create entities from the same state topic. Install the **`repeater_telemetry`** extra (`uv sync --extra repeater_telemetry`).

CamelCase keys (`queueMax`, `jwtTtlSec`, …) match the JSON style used elsewhere; snake_case aliases are accepted where implemented in code.

### Waveshare HAT and pyMC_Core

The published `pymc_core` package does not add a second abstraction above the SX1262 driver: you still use `SX1262Radio` / `create_sx1262_radio` from `pymc_core.hardware.sx1262_wrapper`. For the Waveshare board the library expects the documented GPIO/SPI parameters and **`is_waveshare=True`**, which selects a different init path inside the driver. The GitHub repo’s `examples/common.py` is the upstream reference for `create_radio(...)` style helpers; this project’s `profile: waveshare` is the same pinout/frequency defaults in config form.

## Commands

- **`mc-observer repeaters list`** — print all repeaters from config.
- **`mc-observer repeaters show <alias|publicKey>`** — print one repeater.
- **`mc-observer repeaters status <alias|publicKey>`** — login with the configured wire password (`credentials.password` or legacy `guest` / `admin`), then fetch MeshCore `GET_STATUS` (0x01) and print decoded repeater stats (requires SX1262 hardware and a valid 32-byte `publicKey`). Empty password is allowed if your repeater is set up for it.
- **`mc-observer-serve`** — start the mesh node and run **`service.modules`** on each observed packet (default: logging only).

Example:

```bash
export MC_OBSERVER_CONFIG=./config/example.json
uv run mc-observer repeaters list
uv run mc-observer-serve
```

## systemd (Linux): install, boot, enable / disable

Use the unit in [`systemd/pymc-observer.service`](systemd/pymc-observer.service). **`WantedBy=multi-user.target`** means the service is started at boot **after** you run **`systemctl enable`** (it is not enabled until you do).

1. **Prepare install directory and venv** (adjust paths to match your clone):

   ```bash
   sudo install -d -o root -g root -m 0755 /opt/pyMC_Observer
   sudo rsync -a ./ /opt/pyMC_Observer/   # or git clone there
   cd /opt/pyMC_Observer && uv sync --extra dev --extra mqtt
   ```

2. **Config and optional identity** (example):

   ```bash
   sudo install -d -m 0750 -o root -g root /etc/pymc-observer
   sudo install -m 0640 config.json /etc/pymc-observer/config.json
   ```

3. **Dedicated user (recommended)** so the unit does not run as root. Uncomment `User=` / `Group=` in the unit file after creating the user and granting access to the config directory and SPI/radio device (often `dialout`, `spi`, or udev rules for your HAT):

   ```bash
   sudo useradd -r -s /usr/sbin/nologin -d /var/lib/pymc-observer pymc-observer
   sudo chown -R pymc-observer:pymc-observer /etc/pymc-observer /var/lib/pymc-observer
   ```

4. **Install and enable the unit** (edit `WorkingDirectory`, `ExecStart`, and `Environment=MC_OBSERVER_CONFIG=` in the file if your paths differ):

   ```bash
   sudo cp systemd/pymc-observer.service /etc/systemd/system/pymc-observer.service
   sudo nano /etc/systemd/system/pymc-observer.service   # set paths, User=/Group=
   sudo systemctl daemon-reload
   sudo systemctl enable pymc-observer.service
   sudo systemctl start pymc-observer.service
   ```

   **`enable`** registers the unit for **multi-user.target**, so it **starts on every reboot**. **`start`** runs it now.

5. **Common commands**

   | Action | Command |
   |--------|---------|
   | Status | `sudo systemctl status pymc-observer.service` |
   | Stop | `sudo systemctl stop pymc-observer.service` |
   | Start | `sudo systemctl start pymc-observer.service` |
   | Restart | `sudo systemctl restart pymc-observer.service` |
   | Disable boot + stop | `sudo systemctl disable --now pymc-observer.service` |
   | Enable boot only (already running) | `sudo systemctl enable pymc-observer.service` |
   | Re-enable after disable | `sudo systemctl enable --now pymc-observer.service` |
   | Logs (follow) | `sudo journalctl -u pymc-observer.service -f` |

   **`disable`** removes the service from the default boot transaction; use **`disable --now`** to stop it immediately as well.

6. **Overrides without editing the main file** (optional):

   ```bash
   sudo systemctl edit pymc-observer.service
   # Add [Service] Environment=MC_OBSERVER_CONFIG=/other/path.json etc.
   sudo systemctl daemon-reload
   sudo systemctl restart pymc-observer.service
   ```

## Development

```bash
uv sync --extra dev
uv run pytest
```

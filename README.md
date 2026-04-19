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

Each entry is a JSON object with **`type`**: `logging` or `letsmesh`.

- **`logging`**: `enabled` (default `true`) — writes one `OBS …` log line per packet.
- **`letsmesh`**: publishes over **WSS** MQTT to one or more brokers. MQTT topics remain `meshcore/{IATA}/{PUBLIC_KEY}/…` (public key hex is **uppercase** in topics and in the MQTT username). Set **`node.iata`** when this module is enabled. Optional **`brokers`**: JSON array of `{"host","port"}` objects; optional **`audience`** / **`jwtAudience`** per entry (JWT `aud`, defaults to `host` if omitted). If **`brokers`** is omitted, the default is LetsMesh.net **US + EU** (`mqtt-us-v1` / `mqtt-eu-v1`, port **443**). **Repeater-style telemetry**: **`statusInterval`** / **`status_interval`** (seconds, default `300`; use `0` to disable only the periodic heartbeat — an initial **online** status is still sent on connect, and **offline** on shutdown), **`model`** (string in status JSON, default `pyMC-Observer`), **`firmwareVersion`** / **`firmware_version`** (optional string for MQTT status `firmware_version`; set this to the **MeshCore firmware / companion version** your map expects if the UI shows “unknown”. If omitted, the default is `«pymc-observer version» pymc-core-«installed»`), **`disallowedPacketTypes`** / **`disallowed_packet_types`** (array of payload type **names** such as `REQ` / `ADVERT`; invalid names are ignored). Packet bodies on the `packets` topic match the pyMC_Repeater **PacketRecord** layout plus a top-level envelope (`timestamp`, `origin_id`) as on LetsMesh brokers. **JWT refresh**: before **80%** of **`jwtTtlSec`** elapses, sessions reconnect so the MQTT password token is renewed. **Owner (LetsMesh JWT)**: optional MQTT password JWT claims — **`owner`** / **`ownerPublicKey`** / **`owner_public_key`** (exactly **64** hex chars), and **`email`** / **`ownerEmail`** / **`owner_email`** (must contain `@`). These are embedded only in the signed JWT, not in packet JSON. On each broker connect it also publishes a **signed synthetic ADVERT** (MQTT `packets` topic only) so LetsMesh can classify this pubkey as a **companion**; that message is **not** transmitted on LoRa. Other optional fields: **`qos`**, **`queueMax`**, **`keepalive`** (default `120`), **`reconnectMinSec`** / **`reconnectMaxSec`**, **`clientId`**, **`jwtTtlSec`**. Install the **`mqtt`** extra (`uv sync --extra mqtt`).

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

## Development

```bash
uv sync --extra dev
uv run pytest
```

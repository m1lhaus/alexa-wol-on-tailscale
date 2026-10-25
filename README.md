# Alexa Wake-on-LAN via Tailscale Funnel

A self-hosted replacement for the discontinued Amazon Alexa Wake-on-LAN skill. Say *"Alexa, turn on my PC"* and a magic packet wakes your machine — no public IP, no port forwarding, no subscription required. All free.

## How it works

![Architecture diagram](diagram.svg)

1. You issue a voice command to Alexa to trigger a routine.
2. Your own Alexa skill triggers a user-defined HTTP request with a secret token in the JSON body.
3. [Tailscale Funnel](https://tailscale.com/docs/concepts/what-is-tailscale) exposes the server to the internet over HTTPS — no public IP or router configuration needed. See also [this intro video](https://www.youtube.com/watch?v=sPdvyR7bLqI).
4. The WoL server validates the token and sends a UDP magic packet on the LAN.
5. Your PC wakes up.

### Everything is free

- **Your own Custom Alexa Skill** - sufficient for triggering the WoL server
- **Tailscale** — free for personal use; Funnel is included.
- **This server** — runs in Docker on any small always-on box (Raspberry Pi, Orange Pi, NAS, etc.).

## Project structure

```
compose.yaml          # Docker Compose — Tailscale + WoL server
.env_template         # Copy to .env and fill in your values
diagram.drawio        # Architecture diagram (draw.io source)
diagram.svg           # Architecture diagram (rendered SVG)
LICENSE               # GPL-3.0 license
server/
  app.py              # Python HTTP server (stdlib only)
  Dockerfile          # Production image
  test_app.py         # Unit + integration tests
  test_wol.py         # Manual magic-packet smoke test
  test_health.py      # Docker healthcheck script (also runnable standalone)
.devcontainer/        # VS Code dev container for local development
.vscode/launch.json   # Debug / test launch configurations
```

## Security design

The server is intentionally hostile to unauthorized traffic:

- Only `POST` requests are processed; all other methods silently drop the connection (no response).
- Requests with a wrong or missing token, invalid JSON, an unrecognized `action`, or oversized body are silently dropped — no error response is sent to the caller.
- A per-connection inactivity timeout (`WOL_CONN_TIMEOUT`) limits slow-read / Slowloris attacks.
- A wake cooldown throttles repeated valid requests, even if the underlying packet send later fails; this is intentional to avoid abuse when a valid token is known.
- `WOL_TOKEN` must be at least 16 characters; the server refuses to start with a weak secret.
- The container runs as a non-root user.

A user can optionally place the server on an isolated VLAN and relay only WoL broadcasts between VLANs to further isolate the publicly exposed device. This setup is non-trivial and may not work with every router (tested with MikroTik).

## API

The server exposes a single endpoint (`POST /`, any path) that accepts a JSON body:

```json
{"token": "<some_token>", "action": "wol"}
```

| Field | Required | Description |
|---|---|---|
| `token` | yes | Must exactly match `WOL_TOKEN`. |
| `action` | no | Either `"wol"` (send a magic packet) or `"health"` (healthcheck, no packet sent). Defaults to `"wol"` when omitted, so existing integrations keep working unchanged. Matching is case-insensitive and ignores surrounding whitespace. |

Behavior once the token is valid:

- `action` omitted or `"wol"` — sends a WoL magic packet (subject to the wake cooldown described below).
- `action` is `"health"` — returns `200 OK` immediately; does not send a magic packet and is never throttled by the wake cooldown. Useful for external uptime/health monitoring.
- any other `action` value — request is silently dropped, same as an invalid token.

## Setup

### 1. Prerequisites

- [Docker + Docker Compose](https://get.docker.com/) on the host machine (the one that will send magic packets).
- A Tailscale account — sign up free at [tailscale.com](https://tailscale.com).
- A Voice Monkey account — sign up free at [voicemonkey.io](https://voicemonkey.io).

### 2. Configure environment

```bash
cp .env_template .env
```

Edit `.env` and fill in all values. Key settings:

| Variable | Description |
|---|---|
| `TS_AUTHKEY` | Tailscale auth key (`tskey-auth-…`) — generate in the Tailscale admin console |
| `TS_HOSTNAME` | Tailscale node name (e.g. `wol`) — determines your public URL |
| `WOL_TOKEN` | Long random secret shared with Voice Monkey — generate with `openssl rand -hex 32` |
| `WOL_MAC` | MAC address of the machine to wake (colon or dash separated) |
| `WOL_BROADCAST` | LAN broadcast address, e.g. `192.168.1.255` |
| `MACVLAN_PARENT` | Host network interface (`eth0`, `enp3s0`, …) |
| `LAN_SUBNET` | Your LAN in CIDR notation, e.g. `192.168.0.0/24` |
| `LAN_GATEWAY` | Your LAN default gateway, e.g. `192.168.0.1` |
| `CONTAINER_IP` | Static IP for the container — must be unused and outside DHCP range |

Optional settings (defaults are shown in the template):

| Variable | Default | Description |
|---|---|---|
| `WOL_PORT` | `9` | UDP port for outbound magic packets |
| `WOL_CONN_TIMEOUT` | `5` | Per-connection inactivity timeout in seconds |
| `WOL_DEBUG` | `0` | Set to `1` to log every request including dropped ones |

Finding network values:
```bash
ip -br addr show          # interface name and IP/subnet
ip route | grep default   # gateway and interface
```

### 3. Enable WoL on the target machine

Make sure Wake-on-LAN is enabled in the BIOS/UEFI of the machine you want to wake and that the network adapter supports it (most wired adapters do). Either use `test_wol.py` from this repo or some other verified WoL tool to confirm that magic packets can wake your machine before proceeding.

Note that WoL packets must be sent from the same broadcast domain (L2 subnet) as the target machine. If your server is on a different VLAN, you are in WSL, inside Docker (e.g. the dev container), or otherwise behind NAT, magic packets will not reach the target machine. The production container in this repo uses `macvlan` to get its own LAN IP and be on the same L2 subnet, so it can send WoL packets successfully.

### 4. Start the stack

```bash
docker compose up -d --build
```

The Tailscale container will authenticate and bring up Funnel automatically. Your server will be reachable at `https://<TS_HOSTNAME>.<tailnet>.ts.net/`. Check the initial logs with `docker compose logs ts-wol` and `docker compose logs wol`.

#### Networking note: macvlan and promiscuous mode

The stack uses a `macvlan` Docker network so the container gets its own LAN IP, which is required for broadcasting magic packets. On some systems (notably **Orange Pi / DietPi** with the `rk_gmac-dwmac` Ethernet driver) the physical NIC does not automatically accept frames addressed to the container's virtual MAC, causing ARP to fail silently and the container to lose connectivity.

**Quick fix:**
```bash
sudo ip link set eth0 promisc on
```

**Persistent fix** (survives reboots) — create `eth0-promisc.service`:

```bash
sudo tee /etc/systemd/system/eth0-promisc.service <<'EOF'
[Unit]
Description=Enable promiscuous mode on eth0 for macvlan
After=network.target
Before=docker.service

[Service]
Type=oneshot
ExecStart=/sbin/ip link set eth0 promisc on
RemainAfterExit=yes

[Install]
WantedBy=multi-user.target
EOF
```

The service waits for the network to be up but runs before Docker, ensuring promiscuous mode is enabled before the container starts. Enable the service and check:

```bash
sudo systemctl enable eth0-promisc.service && sudo systemctl start eth0-promisc.service && ip link show eth0 | grep -o PROMISC
```

#### Test the server

Before proceeding to Voice Monkey, use a [simple tool that can send a POST request](https://reqbin.com/post-online) to verify that:

- your server DNS got registered by Tailscale (takes some time)
- your Tailscale Funnel is set up correctly (check ACLs)
- the web request from the internet actually reaches the server (consider using `WOL_DEBUG=1`)  

Expected response behavior for a valid authenticated request:

- `200 OK` — the magic packet was sent successfully (`action` omitted or `"wol"`), or the healthcheck succeeded (`action: "health"`).
- `429 Too Many Requests` — a wake request was valid but was rate-limited by the wake cooldown; the response includes `Retry-After`, rounded up to full seconds. Healthchecks are never throttled.
- `503 Service Unavailable` — a wake request was valid but sending the magic packet failed on the server side.

Invalid or unauthorized requests, including an unrecognized `action` value, are still silently dropped with no HTTP response.

### 5. Configure Custom Alexa Skill

#### 1. Create the skill
Open the [Alexa Developer Console](https://developer.amazon.com/alexa/console/ask) and sign in with the same Amazon account used by your Echo.

Create a skill with these settings:

| Setting    | Value |
| -------- | ------- |
| Skill name  | Computer Wake    |
| Language | Match your Echo’s language, such as English (US)     |
| Skill model    | Custom    |
| Hosting | Alexa-hosted (Node.js) |
| Template | Start from Scratch, or the basic Hello World template |


You do not need Smart Home, account linking, API Gateway, or a separately configured Lambda function.

#### 2. Define the voice commands

In Build → Interaction Model → JSON Editor, replace the interaction model with:

```json
{
    "interactionModel": {
        "languageModel": {
            "invocationName": "computer wake",
            "intents": [
                {
                    "name": "AMAZON.CancelIntent",
                    "samples": []
                },
                {
                    "name": "AMAZON.HelpIntent",
                    "samples": []
                },
                {
                    "name": "AMAZON.StopIntent",
                    "samples": []
                },
                {
                    "name": "AMAZON.NavigateHomeIntent",
                    "samples": []
                },
                {
                    "name": "AMAZON.FallbackIntent",
                    "samples": []
                },
                {
                    "name": "WakeComputerIntent",
                    "slots": [],
                    "samples": [
                        "turn on the computer",
                        "turn on my PC",
                        "turn on my computer",
                        "wake the computer",
                        "wake my computer"
                    ]
                }
            ],
            "types": []
        }
    }
}
```
Click Save Model, then Build Model.

Here, computer wake is the invocation name: the phrase Alexa uses to select your skill.

#### 3. Add the webhook code

Open Code → `lambda_function.py` and replace its contents with the code from the repository.

Change the two configuration values at the top to your Funnel `WOL_URL` and existing `WOL_TOKEN`. Hit Save and then the Deploy button.

#### 4. Test it via the Alexa simulator

Open the Test tab and set Skill testing is enabled in → Development.

In the simulator, enter:

ask computer wake to wake my computer

Check that:

- Alexa says “The wake request was sent.”
- Your local server receives the authenticated request.

#### 5. Add the skill to your Echo device

The skill might already be added automatically. To verify:

1. Open the Alexa app on your Android device.
2. Tap the menu icon and select **Explore Alexa+ Services** -> on the bottom **Skills & Games**.
3. Scroll to the bottom and tap **Your Skills**.
4. Find your skill in the list and ensure it is enabled.

#### 6. Test it on your Echo device

Say

```
Alexa, ask computer wake to wake my computer
```

It should respond with “The wake request was sent.” To automate things, you can create routines in the Alexa app that trigger this skill based on specific events or schedules. In my case I am using a phrase "I wanna watch TV" in a routine to wake my computer, turn the TV on and my audio system on.

## Development

### Dev container

Open the project in VS Code and choose **Reopen in Container**. The dev container uses the same `Python 3.12-slim` base as production and includes:

- git
- `debugpy` for the VS Code debugger
- Python, autopep8, and debugpy extensions pre-installed

### Running the server locally

1. Copy and fill in `.env` (as described above).
2. Use the **Run app.py** launch configuration in VS Code, or from the terminal.

> **Note:** When running inside a dev container you are behind NAT, so the server cannot reach the LAN broadcast address. The server will start and accept requests, but magic packets will not reach real machines on your LAN.

### Running the tests

```bash
cd server && python -m unittest test_app -v
```

Note: tests require the `WOL_TOKEN`, `WOL_MAC`, and `WOL_BROADCAST` environment variables to be set (any valid values will do — the test suite overrides them internally). If running from the terminal without the VS Code launch config:

```bash
export WOL_TOKEN=test_token_1234567890 WOL_MAC=AA:BB:CC:DD:EE:FF WOL_BROADCAST=192.168.1.255 && cd server && python -m unittest test_app -v
```

Or use the **Run tests (test_app.py)** launch configuration in VS Code. Tests spin up a real in-process HTTP server and cover valid/invalid tokens, all silent-drop scenarios, magic-packet construction, and timeout handling.

### Smoke-testing magic packet delivery

To verify a real magic packet actually reaches your target machine, run this **from the host** (not from the dev container):

```bash
export $(grep -v '^#' .env | xargs) && python3 server/test_wol.py
```

The script must run on a machine with direct L2 LAN access.

## Logs

```bash
docker compose logs -f wol      # WoL server logs
docker compose logs -f ts-wol   # Tailscale / Funnel logs
```

Set `WOL_DEBUG=1` in `.env` (and restart) to log every incoming request including dropped ones — useful for tracing Voice Monkey webhook delivery.

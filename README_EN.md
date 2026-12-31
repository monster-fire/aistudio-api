# aistudio-api

<p align="center">
  <a href="https://github.com/monster-fire/aistudio-api"><img src="https://img.shields.io/badge/API-Gemini%20v1beta-4285F4?style=flat-square&logo=google" alt="Gemini API"></a>
  <a href="https://github.com/monster-fire/aistudio-api/pkgs/container/aistudio-api"><img src="https://img.shields.io/badge/GHCR-monster--fire%2Faistudio--api-2496ED?style=flat-square&logo=docker" alt="GHCR"></a>
  <a href="https://github.com/monster-fire/aistudio-api/actions/workflows/docker.yml"><img src="https://github.com/monster-fire/aistudio-api/actions/workflows/docker.yml/badge.svg" alt="Docker"></a>
  <a href="https://fastapi.tiangolo.com/"><img src="https://img.shields.io/badge/Framework-FastAPI-009688?style=flat-square&logo=fastapi" alt="FastAPI"></a>
  <a href="https://vuejs.org/"><img src="https://img.shields.io/badge/Frontend-Vue%203%20%2B%20Vite-4FC08D?style=flat-square&logo=vuedotjs" alt="Vue 3"></a>
  <a href="https://docs.astral.sh/uv/"><img src="https://img.shields.io/badge/Python-3.11%2B%20%7C%20uv-261230?style=flat-square&logo=python" alt="Python uv"></a>
  <a href="./LICENSE"><img src="https://img.shields.io/badge/License-MIT-green?style=flat-square" alt="License"></a>
</p>

<p align="center">
  Google AI Studio reverse proxy gateway that exposes native Google Gemini API interfaces.
</p>

<p align="center">
  <a href="./README.md">中文文档</a>
</p>

---

## Table of Contents

- [Features](#features)
- [Architecture & Documentation](#architecture--documentation)
- [Quick Start](#quick-start)
  - [Android (Termux)](#android-termux)
  - [Windows](#windows)
  - [Linux / macOS](#linux--macos)
  - [Docker Deployment](#docker-deployment)
- [Obtaining & Importing Account Credentials (Cookies)](#obtaining--importing-account-credentials-cookies)
- [Third-Party Client Setup Guide (NextChat / Cherry Studio)](#third-party-client-setup-guide-nextchat--cherry-studio--one-api)
- [Configuration & Environment Variables](#configuration--environment-variables)
- [API Usage Examples](#api-usage-examples)
  - [cURL](#curl)
  - [Python SDK (google-genai)](#python-sdk-google-genai)
  - [Function Calling](#function-calling)
- [Web Management Console](#web-management-console)
- [Development & Testing](#development--testing)
- [Credits & Acknowledgments](#credits--acknowledgments)
- [License](#license)

---

## Features

| Feature | Description |
|---|---|
| **Gemini API Compatibility** | Supports both `/v1beta/...` and `/v1/...` endpoints including Thinking, multimodal inputs, function calling, `countTokens`, `decisions`, `interactions`, `cachedContents`, `:predict` / `:predictLongRunning` + `/operations`, Gemini Live WebSocket (`BidiGenerateContent`), image generation, TTS audio synthesis, and video generation |
| **Dynamic Model Discovery** | Automatically synchronizes and discovers available models from upstream Google AI Studio |
| **Multi-Account Rotation** | Manages multiple accounts with automatic failover, per-model 429 cooldown isolation, Pacific midnight reset, paid-tier preemption, and 7-minute periodic Cookie rotation (`RotateCookies`) |
| **Runtime State Persistence** | Model usage statistics (`stats.json`) and account 429 cooldown & quota status (`rotator_state.json`) are automatically persisted to disk across restarts |
| **Downstream Parameter Fault Tolerance** | `drop_unsupported_params` automatically drops unsupported safety categories (e.g. `HARM_CATEGORY_CIVIC_INTEGRITY`) and tools to prevent 400 errors |
| **Multi-Account Probing** | Extracts and verifies sub-accounts (`u/0`, `u/1`...) automatically when importing a multi-session Cookie |
| **Built-in Tools** | Supports official tools such as Google Search, Google Maps, URL Context, and Code Execution sandbox |
| **Local WAA IPC Signing** | Browserless architecture powered by local Go `waa-signer` (SpiderMonkey 159) over multiplexed stdio NDJSON IPC with `rpc.send` protected uTLS forwarding, aligned with Firefox 159 User-Agent/TLS fingerprint and 5-stage 403 recovery |
| **Web Management Console** | Built-in web dashboard for metrics, account management (groups, presets, text/JSON bundle imports), call logs (`/logs`), logging/dump controls, and `config.yaml` hot reloading |
> [!NOTE]
> **Memory Footprint**: Operating completely browserless, resident memory is only ~35 - 50 MB with sub-second cold start, running smoothly even on lightweight mobile Termux environments or entry-level servers.
## Architecture & Documentation

```
┌────────────────────────────────────────────────────────┐
│               Client (cURL / Python SDK)               │
└───────────────────────────┬────────────────────────────┘
                            │ /v1beta/models/...
┌───────────────────────────▼────────────────────────────┐
│              FastAPI HTTP Gateway (Port 8080)          │
├───────────────────────────┬────────────────────────────┤
│    Account Rotator        │    Chat & Wire Codec       │
│  (Sticky & 429 Isolation) │   (Protobuf-JSON / WAA)    │
└───────────────────────────┼────────────────────────────┘
                            │ Proof Mint & HTTP/2 Stream
┌───────────────────────────▼────────────────────────────┐
│       Browserless WAA Engine (waa-signer via stdio IPC)│
└───────────────────────────┬────────────────────────────┘
                            │ HTTPS / RPC
┌───────────────────────────▼────────────────────────────┐
│         Google AI Studio (alkalimakersuite-pa)         │
└────────────────────────────────────────────────────────┘
```

Technical reference documentation:

- [System Architecture Specification (ARCHITECTURE.md)](./docs/ARCHITECTURE.md): Layered architecture, request lifecycle, wire codec, and concurrency model.
- [Wire Protocol Reverse Engineering Specification (WIRE_SPECIFICATION.md)](./docs/WIRE_SPECIFICATION.md): Protobuf-JSON array mappings, field indices, multimodal Part structures, and Schema encoding.
- [BotGuard Verification Chain (BOTGUARD_VERIFICATION_CHAIN.md)](./docs/BOTGUARD_VERIFICATION_CHAIN.md): WAA challenge handshake, content hashing, snapshot signing, and upstream validation.
- [WAA VM Architecture & Signing Specification (WAA_VM_ARCHITECTURE.md)](./docs/WAA_VM_ARCHITECTURE.md): Polymorphic instruction set, 5-stage ARX stream key derivation, DOM probes, and `!proof` TLV schema.
- [Agent & Engineering Conventions (AGENT.md)](./AGENT.md): Strict type specifications, testing standards, and development guidelines.

---

## Quick Start

Except for Docker, all native platforms use a unified one-command installer and launcher that automatically configures Python 3.11+, `uv`, Go, Zig, SpiderMonkey static libraries, and builds `waa-signer`.

### Android (Termux)

> [!TIP]
> **Download Notice**: Always install Termux from [F-Droid](https://f-droid.org/packages/com.termux/) or [GitHub Releases](https://github.com/termux/termux-app/releases). **Do NOT install from the Google Play Store** (the Play Store build is obsolete and will produce repository update errors).

Open Termux and run:

```bash
pkg update -y && pkg install -y git
git clone https://github.com/monster-fire/aistudio-api.git
cd aistudio-api
bash install.sh
bash start.sh
```

Once started:
1. Open your phone's browser and go to **`http://localhost:8080`** to access the Web Console;
2. Follow the [Cookie Import Guide](#obtaining--importing-account-credentials-cookies) below to import your credentials;
3. **Background Persistence Tip**: Pull down Android's notification bar, tap `Acquire Wakelock` on Termux's notification, and disable battery optimization for Termux in phone system settings.

---

### Windows

Recommended: [Git](https://git-scm.com/) installed (or download and extract the repository ZIP).

Double-click **`install.bat`** (or run `.\install.bat`) to set up dependencies and compile `waa-signer.exe` automatically, then double-click **`start.bat`** (or run `.\start.bat`) to launch:

```bat
git clone https://github.com/monster-fire/aistudio-api.git
cd aistudio-api
.\install.bat
.\start.bat
```

Open **`http://localhost:8080`** in your browser to access the Web Console.

---

### Linux / macOS

```bash
git clone https://github.com/monster-fire/aistudio-api.git
cd aistudio-api
bash install.sh
bash start.sh
```

> Useful flags: `bash install.sh --start` (launch right after build), `bash install.sh --proxy http://127.0.0.1:7890`, `bash install.sh --rebuild`.

Open **`http://localhost:8080`** in your browser to access the Web Console.

---

### Docker Deployment

> [!NOTE]
> The project's `Dockerfile` uses a multi-stage build that **automatically downloads dependencies and compiles** `waa-signer` inside the image. The container starts with the native local signing daemon enabled out of the box—no manual build steps required.

```bash
docker run -d \
  --name aistudio-api \
  --restart unless-stopped \
  -p 8080:8080 \
  -v aistudio-api-data:/app/data \
  ghcr.io/monster-fire/aistudio-api:latest
```

From the repository root, you can also pull and start the published image with Docker Compose.

```bash
docker compose -f docker-compose.deploy.yml up -d --pull always
```

Set `AISTUDIO_IMAGE_TAG=v1.2.3` in `.env` to pin a published version. The default is `latest`. To build from local source, use `docker compose up -d --build`.

Open **`http://localhost:8080`** in your browser to access the Web Console.

#### Publishing with GitHub Actions

- Pull requests run checks based on changed paths. Pushes to `master`, `main` and version tags such as `v1.2.3` trigger the [Docker workflow](https://github.com/monster-fire/aistudio-api/actions/workflows/docker.yml). It runs the full CI suite, builds on a native AMD64 runner and checks container health and the admin page with external networking disabled. It publishes only the `linux/amd64` image.
- The workflow publishes to `ghcr.io/<owner>/<repository>` using the built-in `GITHUB_TOKEN`. Each release includes `sha-<short-commit>` and the branch or version tag. Only the default branch updates `latest`. For anonymous pulls, make the package public in GitHub Packages after its first release.
- To publish manually, select Docker under Actions, choose the default branch and click Run workflow. Running CI separately only runs checks.
- To also publish to Docker Hub, set the Actions repository variable `DOCKERHUB_REPO` (e.g. `username/aistudio-api`) and the Actions secrets `DOCKERHUB_USERNAME` and `DOCKERHUB_TOKEN`. Leave the variable unset for GHCR only.

---

## Obtaining & Importing Account Credentials (Cookies)

This service does not store your Google account password. It uses standard web session credentials with automated periodic Cookie rotation. Rotation can extend a live Google session, but it cannot sign in again with an expired Cookie or bypass Google's additional verification.

### Step 1: Obtain Google AI Studio Cookies

1. Visit and log in to [Google AI Studio](https://aistudio.google.com/) in your browser, ensuring you can reach the chat workspace;
2. Install the free **Cookie-Editor** browser extension (available on Chrome Web Store, Edge Add-ons, or Firefox Add-ons);
3. On the `aistudio.google.com` tab, click the Cookie-Editor extension icon;
4. Click **Export** in the bottom-right and select **Export as JSON** (or Export as Header). Confirm the export contains `SID`, `SAPISID`, `__Secure-1PSIDTS`, `SIDCC`, and, when available, rolling renewal cookies such as `LSID` / `__Host-1PLSID`;

### Step 2: Import into Web Console

1. Access the Web Console (default `http://localhost:8080`);
2. Click **Accounts** in the left sidebar;
3. Click **"+ Import Credentials"** in the top right;
4. Paste your clipboard data into the input box and click **Confirm Import**;
5. The service will automatically test connectivity and probe any multi-login sub-accounts (`u/0`, `u/1`...) to register them for load balancing.

If the console reports missing rolling-renewal credentials or an expired Google session, sign in to AI Studio again in the browser and import a fresh Cookie export. The refresh button only calls Google's `RotateCookies` endpoint and cannot restore a session that has already been signed out.

---

## Third-Party Client Setup Guide (NextChat / Cherry Studio / One API)

> [!WARNING]
> **Strictly Gemini Protocol Required**!
> This project is a dedicated reverse proxy strictly adhering to the Google Gemini API specification. It **does NOT provide OpenAI-compatible routes** (such as `/v1/chat/completions`). In all third-party clients, you MUST select **Google Gemini** (or **Gemini**) as the model provider type.

| Setting | Value | Description |
|---|---|---|
| **Provider / Model Type** | **Google Gemini** | Do NOT select OpenAI or custom OpenAI formats |
| **API Base URL** | `http://localhost:8080` | If the client mandates a version prefix, enter `http://localhost:8080/v1beta` |
| **API Key** | Any string (e.g. `aistudio-api`) | If `api_keys` is not set in `config.yaml`, any non-empty string works; otherwise enter your configured key |
| **Supported Models** | `gemini-3.7-flash`<br/>`gemini-3.8-flash`<br/>`gemini-helium`<br/>`gemini-4-hydrogen`<br/>`gemini-4-neon`<br/>`gemini-3.1-flash-image` | Supports all active models discovered dynamically from Google AI Studio |

## Configuration & Environment Variables

Open `http://localhost:8080` in your browser to access the Web Console.

### Environment Variables
| Variable | Type | Default | Description |
|---|---|---|---|
| `AISTUDIO_PORT` | int | `8080` | HTTP service listening port |
| `AISTUDIO_WEB_PASSWORD` | string | `""` | Web Console access password (also checks `AISTUDIO_ADMIN_PASSWORD`) |
| `AISTUDIO_PROXY` | string | `""` | Outbound proxy URL (`http://`, `https://`, or `socks5://`) |
| `AISTUDIO_DATA_DIR` | string | `data/` | Main data directory for persistent files (`/app/data` in Docker) |
| `AISTUDIO_ACCOUNTS_DIR` | string | `data/accounts` | Directory for storing account credentials |
| `AISTUDIO_STATS_FILE` | string | `data/stats.json` | Persistent storage file for model usage metrics |
| `AISTUDIO_ROTATOR_STATE_FILE` | string | `data/rotator_state.json` | Persistent storage file for account 429 cooldowns and dispatch states |
| `AISTUDIO_CALL_HISTORY_FILE` | string | `data/call_history.jsonl` | Persistent storage file for API call records (`/api/call-records`) |
| `AISTUDIO_CONFIG_FILE` | string | `config.yaml` | Path to model rules and default tools configuration YAML |
| `AISTUDIO_PERSIST_STATS` | bool | `true` | Persist request and token usage metrics across service restarts |
| `AISTUDIO_PERSIST_ROTATOR` | bool | `true` | Persist account 429 rate limit dates & cooldowns across restarts |
| `AISTUDIO_DEFAULT_TEXT_MODEL` | string | `gemini-3.7-flash` | Default text model |
| `AISTUDIO_TIMEZONE` | string | Auto | Wire protocol timezone (`America/Los_Angeles` by default) |
| `AISTUDIO_LOCALE` | string | `en-US` | Browser profile locale (also reads `WAA_LOCALE`) |
| `AISTUDIO_DISABLE_IPC_TRANSPORT` | bool | `false` | Disable `waa-signer` `rpc.send` transport and force pooled Python `httpx` HTTP/2 |
| `AISTUDIO_H2_MAX_SILENT_PINGS` | int | `16` | Maximum consecutive PINGs on an idle HTTPX HTTP/2 connection, one every 25 seconds. Zero disables PINGs while keeping the read timeout |
| `AISTUDIO_CACHE_REPLAY` | bool | `false` | Enable replay after a disconnect when API keys are configured. Closing a client can still consume quota |
| `AISTUDIO_DUMP_REQUESTS` | bool | `false` | Dump API request/response exchanges to console logs (also reads `DEBUG=1` / `AISTUDIO_DEBUG=1`) |
| `AISTUDIO_DUMP_FILE` | bool | `false` | Dump request/response exchanges to individual disk files (also reads `AISTUDIO_DUMP_TO_FILE`) |
| `AISTUDIO_DUMP_DIR` | string | `dumps/` | Target directory for dumped exchange files |

### Generation progress and replay

The progress panel on `/logs` shows only active requests. It shows the first request by default and expands when several are running. Look up completed requests in the call history below. With auto-refresh enabled, the visible page updates preparation, waiting, thinking and output timings every two seconds. The progress endpoint keeps active generations and the last 50 completed entries in memory, without prompts or responses. Existing history and dump settings still apply. Set `AISTUDIO_WEB_PASSWORD` to protect the dashboard.

Expand a request to see each attempt's duration and error category, the finish reason, image input, tool calls and source counts. Use the request ID to find related history. Generation and delivery have separate states. A completed send or replay means the server finished sending the response. It cannot confirm that the client read it.

Call history defaults to the last 24 hours. Choose all time, today, yesterday, the last 15 minutes, hour, 24 hours, 7, 14 or 30 days, this month, last month, or a custom date range. Records are retained for up to six calendar months and older entries are removed on startup, query or write. Custom dates use the browser's local timezone and include the full end date. Six status filters cover all calls, successes, HTTP 429 rate limits, errors, timeouts and requests with retries. The summary covers all matching records across pages. With auto-refresh enabled, the visible page updates history every 10 seconds.

First-packet and wait times turn yellow at 30 seconds, orange at 60 seconds and red above 180 seconds. These colors leave request timeouts unchanged. Expand a history row to see recorded stage durations and percentages. Older rows show only the measurements available. You can copy the request ID and stored error message (up to 500 characters). Email masking applies only to displayed and copied call history. The browser remembers your preference. Stored records and other pages remain unchanged.

Output tokens include visible text and reasoning. Cache hits and tool usage appear separately. The average rate includes the upstream wait. The streaming generation rate uses the change in cumulative output tokens and appears only after at least two increasing samples at least 100 ms apart.

With `AISTUDIO_CACHE_REPLAY=1`, retry a disconnected `generateContent` or `streamGenerateContent` request on `v1` or `v1beta` within 120 seconds using the same API key, path and request content. When clients share an API key, assign each generation a unique `Idempotency-Key` and reuse it on retries. Send `X-Aistudio-Replay: off` to opt out for one request.

- A response with `X-Aistudio-Replay: hit` replays from the beginning and continues live. Clear any partial output first. A `miss` starts a generation. Identical connected requests run independently.
- If the upstream request has started, the server can continue receiving output after a disconnect. This may consume quota. Each process allows four such background requests by default. On `/logs`, administrators can stop a single task or set the limit to 1–16. Lowering the limit only affects new background tasks. Disabling background receipt stops those tasks and keeps completed responses available for replay.
- Disabling replay or clearing the cache stops background tasks and drops cached data. Connected clients continue receiving output. A completed send, generation failure or expiry also releases the buffer. Each process holds up to 16 entries, 16 MiB of body data and 8192 frames per entry, 64 MiB of body data in total. Over-limit responses still reach connected clients without replay.
- Dashboard changes and cached responses are local to the current process. Restarting restores startup settings and clears the cache. Route retries to the same process.

Streams request uncompressed upstream data to reduce buffering, which may increase bandwidth. Upstream timeouts return `504 DEADLINE_EXCEEDED`. Once headers are sent, the SSE or JSON error body carries the code. Model lists are cached for ten minutes. After expiry the service serves the previous list while refreshing in the background and waits at least 30 seconds before automatically retrying a failed refresh.

---

## API Usage Examples

Supported authentication methods:
- Query param: `?key=YOUR_API_KEY`
- Header: `x-goog-api-key: YOUR_API_KEY`, `x-api-key: YOUR_API_KEY`, or `Authorization: Bearer YOUR_API_KEY`

### cURL

<details>
<summary><b>1. List Models</b></summary>

```bash
curl http://localhost:8080/v1beta/models \
  -H "x-goog-api-key: your-api-key"
```
</details>

<details>
<summary><b>2. Generate Content (Non-streaming)</b></summary>

```bash
curl http://localhost:8080/v1beta/models/gemini-3.7-flash:generateContent \
  -H "x-goog-api-key: your-api-key" \
  -H "Content-Type: application/json" \
  -d '{
    "contents": [
      {
        "role": "user",
        "parts": [{"text": "Explain quantum computing in one sentence."}]
      }
    ]
  }'
```
</details>

<details>
<summary><b>3. Stream Generate Content (SSE)</b></summary>

```bash
curl http://localhost:8080/v1beta/models/gemini-3.7-flash:streamGenerateContent?alt=sse \
  -H "x-goog-api-key: your-api-key" \
  -H "Content-Type: application/json" \
  -d '{
    "contents": [
      {
        "role": "user",
        "parts": [{"text": "Explain how Python asyncio works."}]
      }
    ]
  }'
```
</details>

---

### Python SDK (google-genai)

Using the official `google-genai` Python SDK:

```python
from google import genai

client = genai.Client(
    api_key="your-api-key",
    http_options={
        "api_version": "v1beta",
        "base_url": "http://localhost:8080",
    },
)

# 1. Streaming response
response = client.models.generate_content_stream(
    model="gemini-3.7-flash",
    contents="What is reactive programming?",
)
for chunk in response:
    print(chunk.text, end="", flush=True)

# 2. Non-streaming response
result = client.models.generate_content(
    model="gemini-3.7-flash",
    contents="Write a quicksort implementation in Python.",
)
print(result.text)
```

---

### Function Calling

```python
from google import genai
from google.genai import types

client = genai.Client(
    api_key="your-api-key",
    http_options={
        "api_version": "v1beta",
        "base_url": "http://localhost:8080",
    },
)

# Tool declaration
weather_tool = types.Tool(
    function_declarations=[
        types.FunctionDeclaration(
            name="get_current_weather",
            description="Get real-time weather conditions for a given location",
            parameters=types.Schema(
                type="OBJECT",
                properties={
                    "location": types.Schema(
                        type="STRING",
                        description="City name, e.g. 'San Francisco' or 'Tokyo'",
                    ),
                    "unit": types.Schema(
                        type="STRING",
                        enum=["celsius", "fahrenheit"],
                        description="Temperature unit",
                    ),
                },
                required=["location"],
            ),
        )
    ]
)

response = client.models.generate_content(
    model="gemini-3.7-flash",
    contents="What is the weather in Tokyo right now?",
    config=types.GenerateContentConfig(tools=[weather_tool]),
)

if response.function_calls:
    for call in response.function_calls:
        print(f"Tool called: {call.name}")
        print(f"Arguments: {call.args}")
```

---

## Web Management Console

The service includes a built-in static Web Console served at `http://localhost:8080`:

- **Dashboard**: Real-time service health plus request, token and per-model call statistics for the same selectable time ranges as call history. Account status and expanded account quota details remain live.
- **Accounts**: Import Cookie credentials (single text or bundle files), auto-probe multiple accounts, organize groups and one-click presets, switch the active account, or reset rate limits.
- **Call Logs (`/logs`)** support combined time, status, model, account and keyword filters. Expand a row for stage timings, token usage, retries and HTTP 429 cooldown details. Clearing history deletes all records across filters.
- **Runtime logs (`/runtime-logs`)** show application and Uvicorn events at the configured log level. The visible page fetches new entries every two seconds. Pause updates, filter by level, search modules or messages, and copy the results. Each process keeps its latest 1,000 entries in memory until restart. Common credentials are masked and raw request dumps are excluded. Use `docker logs` for container history.
- **Settings**: Online editor for `config.yaml` with instant hot-reloading, local WAA IPC signer status, API key management, and dynamic log/dump settings.
- **Access Control**: Set `AISTUDIO_WEB_PASSWORD` before exposing the dashboard. Without it, anyone who can reach the dashboard can read runtime logs.

---

## Development & Testing

Frontend code is located in `web/` (Vue 3 + TypeScript + Vite + Tailwind CSS):

```bash
cd web
bun install
bun run dev          # Start local Vite dev server (localhost:3000 -> 8080)
bun run type-check   # Run TypeScript type check
bun run lint         # Run ESLint check
bun run build        # Build production assets into src/aistudio_api/static
```

Python quality checks and tests:

```bash
# Run code style & lint check
uv run ruff check .
# Run static type checking
uv tool run pyright src tests
# Run Python test suite
uv run pytest
# Run Go WAA signer unit tests
bash waa-signer/build.sh --test
```

---

## Credits & Acknowledgments

This repository builds on [DeconstructedCube/aistudio-api](https://github.com/DeconstructedCube/aistudio-api).

During reverse engineering, attestation protocol analysis, and gateway implementation, this project referenced and built upon the following open-source projects and community works:

- **[Mag1cFall/AIStudio2API](https://github.com/Mag1cFall/AIStudio2API)**: Provided the embedded SpiderMonkey 159 runtime and Firefox 159 DOM / WebIDL host environment implementation, along with the uTLS transport stack design. The standalone `waa-signer` module is extracted and adapted from its core logic.
- **[Lianues/aistudio-pg-bridge](https://github.com/Lianues/aistudio-pg-bridge)**: Pioneered the lightweight browserless WAA proof signing service concept and established the `/v1/proof/mint` API interface specification.
- **[spinsnow](https://waa.spinsnow.fun)**: Provided a public, stable Node.js VM WAA attestation relay service.
- **[Camoufox](https://github.com/daijro/camoufox)** & **[go-browserforge](https://github.com/brainplusplus/go-browserforge)**: Provided real-world browser fingerprint datasets and anti-fingerprinting generation algorithms.

---

## License

This project is licensed under the [MIT License](./LICENSE).

# Chat105

![License](https://img.shields.io/badge/License-PolyForm--Noncommercial--1.0.0-DE2626.svg)
![Python](https://img.shields.io/badge/Python-3.10%2B-000000.svg)
![Format](https://img.shields.io/badge/Data-BEJSON%20104a%20%2F%20105a-000000.svg)

A Flask-based profile chat and tool-dispatch web application built on BEJSON 104a/105a data stores, stateful Gemini Interactions session chaining, and a high-contrast responsive interface.

---

## Table of Contents

- [Prerequisites & Setup](#prerequisites--setup)
- [Installation & Quick Start](#installation--quick-start)
- [Core Features & Usage](#core-features--usage)
- [Visual Interface Tour](#visual-interface-tour)
- [System Architecture](#system-architecture)
- [API Endpoints](#api-endpoints)
- [Configuration & Environment](#configuration--environment)
- [Tool & Profile Schemas](#tool--profile-schemas)
- [Testing & Verification](#testing--verification)
- [License & Attribution](#license--attribution)

---

## Prerequisites & Setup

- **Python**: Version `3.10` or higher.
- **Dependencies**: `flask`, `playwright` (for E2E browser verification), `Pillow` (optional, for image scaling).
- **API Keys**: A valid Gemini API key stored in a `secureenv_file.json` vault or configured via the **Settings > Secure Environment** panel.
- **Port**: Defaults to `5050` (configurable via `config/config.json` or CLI flags).

```bash
pip install flask playwright
```

---

## Installation & Quick Start

Clone the repository and launch the local server:

```bash
git clone https://github.com/boehnenelton/Chat105.git
cd Chat105
PYTHONDONTWRITEBYTECODE=1 python3 run_chat.py
```

Alternatively, manage the background server lifecycle with `server_manager.py`:

```bash
python3 server_manager.py --start
python3 server_manager.py --status
python3 server_manager.py --stop
```

Once running, open `http://127.0.0.1:5050` in your browser.

---

## Core Features & Usage

### 1. Multi-View Workspace

The top navigation bar provides five dedicated views:

- **Chat**: Primary conversation stream with a compact top-floating status banner (`#welcomeHero`) that dismisses immediately when sending a message.
- **Profiles**: Browse, select, create, and edit `105.bejson` character/assistant profiles with temper stability, irritations, pleasures, and system instructions.
- **Tools**: Discovers tools from the `Tools/` directory. Each tool card is collapsed at its header by default, displaying its name, active badge, and dispatch mode (`Direct / Interactions` or `Function`). Click a header to expand its description, toggle **Auto-Call**, or activate **Use Tool**.
- **History**: Reserved view for conversation history management.
- **Settings**: Configure the **Secure Environment** key vault path or upload keys into memory, select the active model, and toggle **Debug Logging**.

### 2. Stateful Gemini Interactions Chaining

- **Turn 1**: Sends the full `system_instruction` (from the active profile and/or direct tool) and receives an `interaction_id`.
- **Turn 2+**: Chains `previous_interaction_id` on the server side and omits redundant static `system_instruction` payloads.
- **Clear Chat**: Clicking the clear button (`🗑️`) resets the frontend history and calls `/api/chat/clear` to start a fresh `session_id`.

### 3. Context Bubble & Attachments

- **Context Files**: Persistent files stored in `data/context_bubble/` that are injected into turns at the configured `context_injection_frequency`.
- **Per-Turn Attachments**: Ephemeral file uploads or inline text snippets attached to the next turn and automatically unchecked after dispatch.
- **URL Context**: Fetch and inject text content from a target URL via the **Attach** drawer.

### 4. Bounded Async Feedback & Gated Debug Logging

- **60-Second Client Timeout**: Every `/api/chat` request uses an `AbortController` with a 60-second ceiling so pending responses never hang indefinitely. On timeout, the UI displays an actionable error card.
- **Gated File Logging**: Disabled by default (`"debug_logging": false` in `config/config.json`). When enabled in **Settings > Debug Logging**, structured JSONL traces (`chat_dispatch_start`, `chat_primary_error`, `chat_dispatch_success`, `chat_dispatch_exception`) are written to `logs/chat_debug.log`.

---

## Visual Interface Tour

![Desktop Chat Interface](images/desktop_chat.png)
*_Figure 1: Desktop Chat Interface (1280x800) showing the high-contrast light surface palette, top navigation tabs, and collapsible sidebar._*

---

![Mobile Chat Interface](images/mobile_chat.png)
*_Figure 2: Mobile Chat Interface (390x844) with single-column responsive layout and zero horizontal overflow._*

---

![Mobile Sidebar Drawer](images/mobile_sidebar_open.png)
*_Figure 3: Mobile Sidebar Drawer (390x844) displaying context bubble turn state, attachments, and persistent context files._*

---

## System Architecture

```
Chat105/
├── app.py                      # Flask application & API routes
├── run_chat.py                 # Foreground launcher
├── server_manager.py           # Background server lifecycle manager
├── config/
│   └── config.json             # Runtime configuration & debug_logging flag
├── data/
│   └── context_bubble/         # BEJSON 104a context bubble state & allotments
├── dev/
│   ├── cli_test_interactions.py # CLI Interactions dispatch verifier (--mock / --live)
│   ├── test_app_endpoints.py   # Flask endpoint & pipeline unit tests
│   ├── test_context_bubble_chat.py # Session chaining & /api/tools tests
│   └── test_playwright_e2e.py  # Full browser E2E suite (desktop + mobile)
├── images/                     # 420p scaled Playwright captures for documentation
├── lib/
│   ├── Core/                   # BEJSON 104/105 core & validation libraries
│   ├── AI_Core/                # Dispatcher, Translator, KeyRotator, InteractionsSessionCoordinator
│   ├── AI_Extensions/          # Context Bubble & allotment managers
│   └── chat_profile_bridge.py  # Profile Pre-Parser (temper) & HTML Renderer
├── profiles/                   # *.105.bejson profile definitions
├── templates/
│   └── index.html              # Single-page responsive frontend
└── Tools/                      # Tool definitions (tool_def.json + system_instruction.md)
```

### Request Dispatch Pipeline

1. **Pre-Parser (`ProfileModularPreParser`)**: Evaluates user prompt against active profile irritations/pleasures, updates temper state, and builds the system instruction.
2. **Session Coordinator (`InteractionsSessionCoordinator`)**: Resolves `previous_interaction_id` for the `session_id`, normalizes attachments (`text`, `image`, `document`), and injects direct tool instructions if selected.
3. **Dispatcher (`AIDispatcher`)**: Routes the payload through `AITranslator` to `GeminiInteractionsClient` (with `JITKeyHandler` key rotation, HTTP 400 tool-strip retry, and HTTP 503 `gemini-3.8-flash` -> `gemini-3.6-flash` failover).
4. **Renderer (`ProfileModularRenderer`)**: Converts model output, `<thought>` blocks, and fenced code blocks into collapsible HTML cards with copy buttons.

---

## API Endpoints

| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `GET` | `/` | Serves the main `index.html` interface. |
| `POST` | `/api/chat` | Dispatches a chat turn through Pre-Parser, InteractionsSessionCoordinator, AIDispatcher, and Renderer. |
| `POST` | `/api/chat/clear` | Clears server-side Interactions session state for a `session_id`. |
| `GET` | `/api/models` | Lists available models and the default model. |
| `GET` | `/api/profiles` | Lists all `.105.bejson` profiles in `profiles/`. |
| `GET` | `/api/profile/<filename>` | Loads a specific profile document. |
| `POST` | `/api/profile/save` | Validates and saves a BEJSON 105 profile. |
| `GET` | `/api/tools` | Lists discovered tools from `Tools/`. |
| `POST` | `/api/tools/toggle` | Enables or disables auto-call for a tool. |
| `GET` | `/api/context_bubble/status` | Returns current Context Bubble turn state and allotments. |
| `POST` | `/api/attachments/import` | Imports ephemeral per-turn attachments. |
| `POST` | `/api/attachments/toggle` | Toggles attachment inclusion for the next turn. |
| `GET/POST` | `/api/secureenv/status` | Inspects or updates the `secureenv_file.json` key vault. |
| `GET/POST` | `/api/debug/config` | Reads or toggles `debug_logging` (`logs/chat_debug.log`). |

---

## Configuration & Environment

`config/config.json` controls runtime defaults:

```json
{
  "default_model": "gemini-3.8-flash",
  "context_injection_frequency": 7,
  "profiles_dir": "profiles",
  "library_path": "lib",
  "secureenv_path": "/path/to/your/secureenv_file.json",
  "debug_logging": false
}
```

- **`default_model`**: Default model identifier selected on startup.
- **`context_injection_frequency`**: Number of turns between full Context Bubble rebuilds.
- **`secureenv_path`**: Path to your local JSON key vault (can also be set or uploaded in memory via **Settings > Secure Environment**).
- **`debug_logging`**: Boolean flag (`false` by default) enabling structured JSONL logging to `logs/chat_debug.log`.

---

## Tool & Profile Schemas

### Adding a Tool (`Tools/<tool_name>/`)

Create a directory under `Tools/` containing `tool_def.json` and an optional `system_instruction.md`:

```json
{
  "name": "web_ui_decomposer",
  "description": "Decomposes a web UI into structured layout and component specifications.",
  "parameters": {
    "type": "object",
    "properties": {
      "target_url": {
        "type": "string",
        "description": "URL or HTML source to analyze"
      }
    },
    "required": ["target_url"]
  }
}
```

### BEJSON 105 Profile Envelope

Profiles in `profiles/*.105.bejson` follow the canonical BEJSON 105 structure:

```json
{
  "Format": "BEJSON",
  "Format_Version": "105",
  "Format_Creator": "Elton Boehnen",
  "Records_Type": ["ChatProfile"],
  "Fields": [
    {"name": "record_uuid", "type": "string"},
    {"name": "Name", "type": "string"},
    {"name": "Archetype", "type": "string"},
    {"name": "Job", "type": "string"},
    {"name": "Stability", "type": "integer"},
    {"name": "Starting_Temper", "type": "integer"}
  ],
  "Values": []
}
```

---

## Testing & Verification

Run the full verification suite with bytecode generation disabled:

```bash
# 1. AI_Core family validator
PYTHONDONTWRITEBYTECODE=1 python3 lib/AI_Core/lib_bejson_AI_Core_validator.py --family-dir lib/AI_Core

# 2. Flask endpoint & pipeline tests
PYTHONDONTWRITEBYTECODE=1 python3 dev/test_app_endpoints.py

# 3. Interactions session chaining & /api/tools unit tests
PYTHONDONTWRITEBYTECODE=1 python3 dev/test_context_bubble_chat.py

# 4. CLI Interactions verifier (offline mock)
PYTHONDONTWRITEBYTECODE=1 python3 dev/cli_test_interactions.py --mock

# 5. Playwright E2E browser suite (desktop 1280x800 + mobile 390x844)
PYTHONDONTWRITEBYTECODE=1 python3 dev/test_playwright_e2e.py
```

---

## CLI Reference

### `run_chat.py`

Starts the Flask server in the foreground:

```bash
PYTHONDONTWRITEBYTECODE=1 python3 run_chat.py [--port 5050] [--host 127.0.0.1]
```

### `server_manager.py`

Manages the background server daemon using `.server.pid`:

| Flag | Description |
| :--- | :--- |
| `--start` | Starts the Chat105 server in the background and records its PID. |
| `--stop` | Terminates the running background server and cleans up `.server.pid`. |
| `--restart` | Stops any running instance and starts a fresh background process. |
| `--status` | Prints whether the server is running, its PID, and listening port. |

### `dev/cli_test_interactions.py`

Verifies the `AI_Core` Interactions dispatch pipeline from the terminal:

| Flag | Description |
| :--- | :--- |
| `--mock` | Runs offline deterministic checks for Turn 1 (`system_instruction`), Turn 2 (`previous_interaction_id`), and direct tool injection. |
| `--live` | Executes a live request against `/v1beta/interactions` using the configured key vault. |
| `--tool <name>` | Specifies a tool from `Tools/` to test direct `system_instruction.md` injection. |

---

## Troubleshooting & Diagnostics

- **60-Second Timeout on Chat Turns**: If a request exceeds 60 seconds, the frontend aborts the `fetch` call and displays an error card. Verify network connectivity or switch models in **Settings**.
- **Missing API Keys**: Open **Settings > Secure Environment** to point to your `secureenv_file.json` or upload a key file into memory.
- **Inspecting Dispatch Payloads**: Enable **Debug Logging** in **Settings** (`"debug_logging": true` in `config/config.json`) and tail `logs/chat_debug.log` for per-turn latency (`elapsed_ms`), `interaction_id`, and error traces.

---

## License & Attribution

- **License**: **PolyForm Noncommercial License 1.0.0** (`PolyForm-Noncommercial-1.0.0`)
- **Author**: Elton Boehnen · boehnenelton2024@gmail.com · boehnenelton2024.pages.dev · github.com/boehnenelton

## Pulsator 105SF Control Plane, Jobs Tab & Profile Ledger (v2.2.2 / PKG 129)

Chat105 includes a pure BEJSON 105 autonomous control plane and multi-step Job Coordinator:
- **Pulse Tab (`/api/pulsator/*`)**: Manages the 6-entity `data/pulsator/pulsator_bus.105sf.bejson` bus, the fail-closed `data/pulsator/pulsator_killswitch.105a.bejson` (`RUN` / `PAUSE` / `HALT`), signal/task dispatch, manual ticks, and paused-task resumption.
- **Jobs Tab (`/api/jobs/*`)**: Backed by `Lib_PY/Job` (`JobRunner` + declarative `GateConfig`) and `lib/pulsator_job_coordinator.py`. Runs multi-step jobs one task per pulse tick on isolated `pulse:job:<slug>:<profile>` sessions until `job_complete=True`, `max_ticks`, gate failure, or killswitch `PAUSE`/`HALT`.
- **Profile Ledger (`data/pulsator/profile_ledger.105a.bejson`)**: Pure BEJSON `105a` registry auto-synced from `profiles/*.105.bejson` that routes tasks to enabled specialist profiles by domain tags, priority, or explicit `profile:<key>` pinning.
- **Background Daemons (`pulsator_daemons/`)**: Run `python3 pulsator_daemons/AI_Core_Pulse.py --interval 15` (supports `job_step` delegation) and `Automation_Pulse.py --interval 15` alongside `app.py`.

### Canvas Live Preview (v2.3.0 / PKG 130)
- **AI_Core Gate**: `canvas_preview_enabled` in `lib/AI_Core/config/ai_global_config.105a.bejson` (toggleable in the **Canvas** or **Tools** tab, or via `/api/canvas/config`).
- **Auto Context Injection**: When enabled, `AIDispatcher.dispatch()` injects `WEB PREVIEW CANVAS (LIVE PREVIEW)` instructions (`:::tool:render_canvas` / `:::tool:clear_canvas`) into the AI system context and returns a parsed `canvas_preview` envelope.
- **Chat105 Canvas Tab**: Sandboxed `iframe` (`sandbox="allow-scripts"`) live preview surface with Reload, Clear, Popout, editable Source drawer, and one-click `Send HTML/SVG to Canvas` buttons.

# AURA

**A local-first personal assistant that can talk, show, and act within the permissions you grant.**

AURA pairs a desktop workspace with a Python Core for conversation, speech, task memory, and permission-checked tools. The goal is to make the assistant available where you’re already working: in a lightweight desktop overlay, through voice, or on another device you’ve paired.

[Overview](#overview) · [Features in development](#features-in-development) · [Architecture](#architecture) · [Repository map](#repository-map) · [Development status](#development-status)

## Overview
What you’ll find here:

- **Desktop and web interface.** A workspace for conversation, voice input, and reviewing task state.
- **Local inference and speech.** The reference stack uses Ollama and Qwen3. Gemma is also being evaluated for Turkish response quality and latency; it is not the default model. Speech recognition is a separate step, handled by faster-whisper with a CPU fallback.
- **Permission-checked tools.** The Core separates proposed actions from execution and routes supported tools through its authorization boundary.
- **Scoped task memory.** The runtime can recall context for a task. Recalled text is treated as data, not permission to act.

## Features in development

> “AURA, show me a Porsche 911 engine in 3D.”

Instead of getting only a text description, you’d see an interactive engine model in a transparent desktop panel. You could ask AURA to turn it around or, with the camera explicitly enabled, rotate it with a hand gesture. This is a target workflow, not a feature available in the current build.

| Area | What we’re building | Status |
| --- | --- | --- |
| **Holographic-style desktop HUD** | A floating, translucent overlay for answers, object details, and visual callouts. Use a keyboard shortcut to summon it even when the main window is closed, with support for multi-monitor setups. | Prototype; the full HUD is in development |
| **Interactive 3D** | Open a suitable 3D asset by voice or text, then inspect, rotate, and zoom it in the overlay. | In development; not yet available |
| **Camera and gesture controls** | With opt-in camera access, use hand tracking to move, rotate, or zoom objects in the viewer. | In development; not yet available |
| **Screen-aware assistance** | Ask about an image, item, or region on a screen you explicitly share. A paired device could request the same assistance from an authorized desktop session. | In development; cross-device capture not yet verified |
| **Hands-free voice** | Address AURA by name, dictate naturally, and review actions that need confirmation. Wake-word and background behavior depend on device and OS support. | Prototype; always-on wake-up is not available across devices |
| **Desktop, iPhone, and iPad** | Use the same Core from approved devices over a private connection. An iPhone and iPad reached the hosted Core in a browser pilot while the Windows PC was off; this does not verify the same flow in the native apps. | Browser pilot passed; native end-to-end testing incomplete |
| **Turkish language quality** | Improve Turkish instruction following and verify calculations when possible. | In active testing |
| **Source-backed research** | Compare information from multiple sources and produce a brief that links conclusions to their supporting evidence and calls out disagreements. | In development |
| **Multi-step task planning** | Work on independent preparation steps while a missing prerequisite is resolved. Ask a focused question or request permission only where needed; restricted actions still wait for approval. | In development |
| **Apple Watch** | Explore a watch companion for short requests and replies. | On hold; not tested |

Camera, microphone, and screen access are separate permissions. Turning one on does not authorize the others, and a voice or gesture input does not bypass permission checks for tool actions.

## Architecture

One interface, two distinct paths: a conversational path for inference and speech, and a permission-checked path for tool actions.

```mermaid
flowchart LR
    UI["AURA desktop and web"] --> API["Core API"]
    API --> K["Kernel"]
    K --> L["Local inference and speech"]
    K --> R["Service and capability registries"]
    K <--> M["Scoped task memory"]
    R --> P{"Permission Engine"}
    P -->|Allowed| G["MCP Gateway"]
    P -->|Denied| D["No provider call"]
    G --> T["Authorized provider"]
```

### What happens when AURA proposes a tool action?

```mermaid
sequenceDiagram
    participant U as User
    participant C as AURA Core
    participant P as Permission Engine
    participant G as MCP Gateway
    participant T as Provider
    U->>C: Submit a request
    C->>P: Check the proposed capability and scope
    alt Authorized
        P-->>C: Allow
        C->>G: Dispatch the permitted action
        G->>T: Invoke the provider
        T-->>G: Return the result
        G-->>C: Return the outcome
        C-->>U: Show the outcome
    else Not authorized
        P-->>C: Deny
        C-->>U: Show that the action was not run
    end
```

An assistant response or a recalled note does not grant authority. The tool path runs only after an authorization decision.

## Repository map

| Path | Purpose |
| --- | --- |
| [`core/`](core/) | Runtime, APIs, permissions, memory, and Python tests |
| [`aura-ui/`](aura-ui/) | React, Vite, and Electron interface |
| [`docs/`](docs/) · [`adr/`](adr/) | Architecture guides and design decisions |
| [`version_lock/`](version_lock/) · [`release-manifest.final.json`](release-manifest.final.json) | Approved versions and release verification |
| [`acquisition/`](acquisition/) | Supporting acquisition and host evidence |
| [`components/aura-decimal/`](components/aura-decimal/) | Standalone MIT-licensed decimal arithmetic module; the license applies only to that component |

## Development status

AURA is under active development. The Core test suite, frontend build, and release lock verify specific aspects of the implementation. Live model, device, and deployment behavior still needs to be verified on the target environment. A passing build is not a production-readiness claim.

<details>
<summary>Technical notes: speech, memory, and experiment controls</summary>

### Local STT acceleration and bounded background reflection

Local speech recognition uses `faster-whisper`. Runtime selection is configurable:

- `AURA_STT_MODEL=medium` selects the default quality model; choose `small` for lower latency or another installed Whisper model when appropriate.
- `AURA_STT_DEVICE=auto` detects a CTranslate2 CUDA device and otherwise uses CPU. Set `cuda` to require CUDA or `cpu` to disable GPU use.
- `AURA_STT_COMPUTE_TYPE=auto` selects `float16` for CUDA and `int8` for CPU. Supported explicit values include `float16`, `int8`, `int8_float16`, `float32`, and `bfloat16` (subject to device support).
- `AURA_STT_BEAM_SIZE=3` controls the bounded beam size (1–10); raise it to trade latency for possible accuracy gains.
- `AURA_STT_CPU_THREADS=8` bounds CPU thread use (1–16) when the CPU path is selected.
- `AURA_STT_INITIAL_PROMPT` overrides the Turkish base prompt.
- `AURA_STT_PRINCIPAL_ID=local_default` selects the isolated episodic-memory scope used for optional context terms; `AURA_STT_CONTEXT_CACHE_SECONDS=60` bounds how often terms are refreshed.

The context-aware adapter extracts a short, sanitized list of domain terms from the selected principal's existing episodic memories. It does not pass recalled memory instructions to the recognizer, invoke another model for each recording, or train/fine-tune Whisper. If memory is unavailable, transcription falls back to the static Turkish prompt. Context can help with names and jargon, but cannot guarantee recognition or eliminate model latency.

Continuous background reflection is opt-in and disabled by default. To enable bounded idle-time suggestions, set:

- `AURA_BACKGROUND_THINKING_ENABLED=1`
- `AURA_BACKGROUND_THINKING_PRINCIPAL_ID=local_owner` (set this to the same principal as `AURA_API_PRINCIPAL_ID` to review the queue)
- `AURA_BACKGROUND_THINKING_IDLE_SECONDS=300`
- `AURA_BACKGROUND_THINKING_INTERVAL_SECONDS=900`
- `AURA_REFLECTION_DB=./data/background-reflection.sqlite3`

The worker examines at most 20 existing records per cycle and stores at most five lexical candidate links and five repeat/contradiction hypotheses. It does not rewrite source memories, call an inference provider, grant permissions, invoke tools, or execute actions. In Evolution, open **Hedefleri ve Hafızayı İncele** to filter the latest suggestions and inspect the associated source record IDs. This panel is read-only. The endpoints `/api/background-thinking/proposals` and `/api/background-thinking/status` are accessible only to a local, authenticated client whose configured principal matches the worker’s principal. This is bounded memory housekeeping, not unconstrained autonomous reasoning or model self-training.

CUDA availability and precision depend on the installed CTranslate2 build, NVIDIA driver, CUDA runtime, and hardware. Automatic mode safely selects CPU INT8 when CUDA is unavailable. Measure end-to-end latency on the target machine before deciding whether GPU acceleration is active.

#### STT runtime fallback

If CUDA model initialization fails (including unsupported `float16` or missing runtime libraries), Core logs a safe diagnostic and retries model loading with CPU `int8`. If CUDA initializes but fails during inference or lazy segment decoding, Core retries that recording once with CPU `int8`. The retry is bounded to one CPU attempt to avoid loops. A context-adapter, episodic-memory, or invalid context-cache setting failure falls back to `AURA_STT_INITIAL_PROMPT` (or the built-in Turkish prompt) and does not prevent transcription. The API continues to hide raw exception strings and local paths from UI responses.

### Bounded autonomy, experiments, and continuous listening

The autonomy work follows the research patterns in [ReAct](https://arxiv.org/abs/2210.03629) (interleaved reasoning and observations), [Generative Agents](https://arxiv.org/abs/2304.03442) (memory/reflection/planning), [Voyager](https://arxiv.org/abs/2305.16291) (reusable skills with feedback and verification), and [SWE-agent](https://arxiv.org/abs/2405.15793) (a purpose-built, constrained agent-computer interface). These papers describe useful design patterns, not a guarantee of general intelligence.

#### Restricted autonomy laboratory

- `POST /api/autonomy/plan/validate` validates a bounded, acyclic task graph. It does not schedule or execute the graph.
- `POST /api/autonomy/experiment` evaluates a small pure-expression language over JSON input. It rejects imports, function calls, attributes/introspection, assignments, comprehensions, and arbitrary Python. Input, syntax-tree, depth, time, exponent, and result sizes are bounded.
- Both endpoints require a local client. This is an experiment harness for deterministic calculations, not an OS-level sandbox for arbitrary generated programs. Do not treat it as a safe general-purpose Python execution environment.
- The response explicitly states that no tool execution or memory mutation took place. Real capabilities must still pass the Permission Engine and MCP Gateway. Proposed plans and experimental outcomes are not automatically promoted into trusted skills or memory.

#### Opt-in continuous listening

The UI now exposes an explicit `SÜREKLİ DİNLE` control. It uses browser microphone permission, local Web Audio RMS voice-activity detection, and a bounded in-memory audio ring buffer to segment speech. Speech segments are sent to the configured local Core transcription endpoint. The user can stop listening at any time; leaving the page also releases the microphone. Captured speech only fills the directive field: it does not submit or execute the directive. ENTER remains a separate explicit execution step.

Microphone access is opt-in and visible, not secretly enabled on startup. Browser/device VAD thresholds vary; this is an initial local prototype, not a guarantee of studio-quality or always-correct detection. A later production hardening step should add browser-level tests for permission denial, device removal, long speech, and repeated segmentation.

#### Hierarchical task memory

The initial task-lifecycle integration is implemented in `core/src/aura_core/application/task_memory.py` and `core/src/aura_core/memory/hierarchical_memory.py`:

- A bounded working context is attached to the task as `Task.memory_context`; every recalled item is marked untrusted.
- SQLite episodic records and checkpoints are scoped by both principal and task. `AURA_HIERARCHICAL_MEMORY_DB` selects the database path (default: `./data/hierarchical-memory.sqlite3`).
- `AgentTaskService` loads scoped context at task start and stores a bounded lifecycle outcome/checkpoint.
- Memory text is data, not authority; it cannot grant capabilities or modify Gateway arguments.
- The current `ReasoningPlanner` remains deterministic and does not change its plan based on recalled memory yet. This integration preserves context for the task runtime; model-level context selection, cross-task retrieval, retention/deletion policy, and adversarial prompt-injection evaluation remain follow-up work.

#### Isolated Python experiment runner

The restricted expression evaluator remains available for deterministic calculations. A separate `POST /api/autonomy/python` endpoint can run an untrusted Python draft only when all of these conditions hold:

- The caller is a local client.
- The Permission Engine has an explicit allow policy for `sandbox.python.execute` at `local-sandbox` for principal `local_owner`. No default allow policy is installed; absence of an explicit allow returns 403.
- `AURA_PYTHON_SANDBOX_IMAGE` names a locally available, digest-pinned image in the form `image@sha256:<64-hex-digest>`. The Docker runner uses `--pull=never`, so it will not download an image at execution time.
- Docker is available. Otherwise the request fails closed without executing the source.

The runner uses no network, no host mounts or Docker socket mount, a read-only root filesystem, a non-root UID, dropped capabilities, no-new-privileges, and CPU/memory/PID/time/output limits. A timeout triggers best-effort container termination. The host does not use an `exec`/`eval` fallback. Container isolation is still a defense-in-depth boundary, not a claim of perfect isolation.

Real MCP tool execution remains behind AgentExecutor → MCPGateway → Permission Engine. Sandbox execution is a separate capability authorized by the Permission Engine; it does not invoke MCP tools.

#### Research links

- ReAct — https://arxiv.org/abs/2210.03629
- Generative Agents — https://arxiv.org/abs/2304.03442
- Voyager — https://arxiv.org/abs/2305.16291
- SWE-agent — https://arxiv.org/abs/2405.15793
- OWASP Excessive Agency — https://genai.owasp.org/llmrisk/llm062025-excessive-agency/

</details>

---
title: AI providers
description: Gemini by default, any OpenAI-compatible endpoint (OpenAI, OpenRouter, Ollama, LM Studio, vLLM), admin settings and custom coaching knowledge.
---

CrossPilot talks to AI through a dual-provider layer (`backend/services/providers/`):

- **`gemini`** (default) — Google's managed API.
- **`openai_compatible`** — any endpoint speaking the OpenAI Chat Completions protocol: OpenAI, OpenRouter, a local Ollama, LM Studio, vLLM, and friends.

Both providers power the same features: workout generation, streaming chat, training plans. The only difference is what you point at.

## Gemini (default)

Set `AI_PROVIDER=gemini` (or leave it unset) and provide a key:

```bash
GEMINI_API_KEY=your-gemini-api-key
# GEMINI_MODEL=gemini-3.5-flash-lite   # override the model id if you like
```

## OpenAI, OpenRouter, Ollama

```bash
AI_PROVIDER=openai_compatible
AI_BASE_URL=<endpoint>
AI_MODEL=<model-id>
AI_API_KEY=<key, optional for local Ollama>
```

| Provider | `AI_BASE_URL` | Example `AI_MODEL` | `AI_API_KEY` |
|---|---|---|---|
| OpenAI | `https://api.openai.com/v1` | `gpt-4o-mini` | required |
| OpenRouter | `https://openrouter.ai/api/v1` | model slug from OpenRouter | required |
| Ollama (local) | `http://host.docker.internal:11434/v1` | `llama3.1`, `qwen2.5`, … | not needed |
| LM Studio (local) | `http://host.docker.internal:1234/v1` | loaded model id | not needed |
| vLLM (local) | `http://host.docker.internal:8001/v1` | served model name | not needed |

Notes:

- `host.docker.internal` resolves from the container to your host machine — use it for anything running on the Docker host (see [Troubleshooting](/reference/troubleshooting/#ollama-connection-refused) if it fails on Linux).
- `AI_TIMEOUT_SECONDS` (default 20) bounds each AI request; raise it for slow local models.
- Generation quality depends heavily on the model. Mid-size instruct models handle structured workout output well; tiny models may not.

## Capability flags

Two variables tell CrossPilot what your endpoint can do:

| Variable | Values | Controls |
|---|---|---|
| `AI_SUPPORTS_JSON_MODE` | `auto` (default), `true`, `false` | Structured/JSON output for workout generation. |
| `AI_SUPPORTS_TOOLS` | `auto` (default), `true`, `false` | Tool calling — Coach H modifying the workout in place mid-chat. |

`auto` sends the capability request and falls back gracefully if the endpoint rejects it: on an HTTP 400/422 response, CrossPilot retries once without JSON mode / without tools (no upfront probe). Force `false` for endpoints that do not support these features; Coach H then advises in chat without editing the workout card.

## Admin AI UI

When `ALLOW_UI_AI_CONFIG=true` (the default), admins can manage provider settings from the **Admin Dashboard** instead of env vars: the settings are stored in the database (encrypted at rest) and apply to every field the environment does not set explicitly. Test any configuration from the dashboard with the **Test Connection** button.

### Precedence: `.env` vs admin settings

Per field, the effective configuration is resolved as:

1. **Explicitly set AI env vars** (`GEMINI_API_KEY`, `GEMINI_MODEL`, `AI_PROVIDER`, `AI_API_KEY`, `AI_BASE_URL`, `AI_TIMEOUT_SECONDS`, `AI_SUPPORTS_JSON_MODE`/`AI_SUPPORTS_TOOLS` set to `true`/`false`) — they win, even over settings saved earlier in the admin dashboard. Changing `.env` and restarting the container therefore always takes effect.
2. **Admin-dashboard / setup-wizard settings** (the `app_settings` `ai_config` row) — for fields the env does not set explicitly.
3. **Env defaults** (e.g. the default Gemini model id).

Consequences to remember:

- Put `GEMINI_API_KEY` (and optionally `GEMINI_MODEL`) in `.env` before the first start and the provider is preconfigured — no admin-dashboard step needed.
- An env-provided key also wins over an admin "clear key" action; to run keyless, unset the variable in `.env`.
- Generic `AI_API_KEY`/`AI_MODEL` never leak across providers: if a stored admin row switches the provider while `AI_PROVIDER` is unset, only the selected provider's own env vars (`GEMINI_API_KEY`/`GEMINI_MODEL` for Gemini, `OPENAI_API_KEY` for OpenAI-compatible) apply.
- The admin dashboard shows the effective source (`Environment` vs `Database`).

Set `ALLOW_UI_AI_CONFIG=false` to lock AI settings to environment variables — useful when the database must not hold provider credentials.

## Custom coaching knowledge

Drop a markdown file at `CUSTOM_KNOWLEDGE_PATH` (default `/data/custom_knowledge.md`, i.e. `./data/custom_knowledge.md` on the host):

```bash
cat > ./data/custom_knowledge.md <<'EOF'
# My coaching rules

- Never program more than 2 hard sessions back to back.
- Athlete is training for Hyrox Manchester; favor sled work.
- No box jumps — knee history.
EOF
```

The file is injected into the AI system context for **workout generation**, **training-plan session generation** (which reuses the workout generator) and **Coach H chat** — all through `_load_knowledge_base()` in `gemini_service.py`. It is **not** injected into the training-plan skeleton prompt, which uses its own static system instruction. Restart the container after changing the file (the content is cached and reloaded when the file's mtime/size changes).

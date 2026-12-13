# DeepSeek Wrapper

---

[![CI](https://github.com/TMHSDigital/DeepSeek-Wrapper/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/TMHSDigital/DeepSeek-Wrapper/actions/workflows/ci.yml)
[![codecov](https://codecov.io/gh/TMHSDigital/DeepSeek-Wrapper/branch/main/graph/badge.svg)](https://codecov.io/gh/TMHSDigital/DeepSeek-Wrapper)
[![License](https://img.shields.io/github/license/TMHSDigital/DeepSeek-Wrapper)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/downloads/)
[![pre-commit](https://github.com/TMHSDigital/DeepSeek-Wrapper/actions/workflows/pre-commit.yml/badge.svg?branch=main)](https://github.com/TMHSDigital/DeepSeek-Wrapper/actions/workflows/pre-commit.yml)
[![Latest Release](https://img.shields.io/github/v/release/TMHSDigital/DeepSeek-Wrapper?logo=github)](https://github.com/TMHSDigital/DeepSeek-Wrapper/releases)
![Tests](https://img.shields.io/github/actions/workflow/status/TMHSDigital/DeepSeek-Wrapper/ci.yml?branch=main&label=tests)
![Coverage](https://img.shields.io/codecov/c/gh/TMHSDigital/DeepSeek-Wrapper?label=coverage)

[![Issues](https://img.shields.io/github/issues/TMHSDigital/DeepSeek-Wrapper)](https://github.com/TMHSDigital/DeepSeek-Wrapper/issues)
[![Pull Requests](https://img.shields.io/github/issues-pr/TMHSDigital/DeepSeek-Wrapper)](https://github.com/TMHSDigital/DeepSeek-Wrapper/pulls)
[![GitHub stars](https://img.shields.io/github/stars/TMHSDigital/DeepSeek-Wrapper)](https://github.com/TMHSDigital/DeepSeek-Wrapper/stargazers)
[![GitHub forks](https://img.shields.io/github/forks/TMHSDigital/DeepSeek-Wrapper)](https://github.com/TMHSDigital/DeepSeek-Wrapper/network)
[![Last Commit](https://img.shields.io/github/last-commit/TMHSDigital/DeepSeek-Wrapper)](https://github.com/TMHSDigital/DeepSeek-Wrapper/commits/main)
[![pre-commit](https://img.shields.io/badge/pre--commit-enabled-brightgreen?logo=pre-commit)](https://pre-commit.com/)

---

> A modern, async/sync Python client for the DeepSeek LLM API. Supports completions, chat, retries, and robust error handling. Built for local dev, CI, and production.

![DeepSeek Wrapper UI](docs/images/ui-overview.png)

## Documentation

| Doc | Description |
| --- | --- |
| [Getting Started](docs/getting-started.md) | Quick setup guide |
| [Web UI Guide](docs/web-ui-guide.md) | Guide to using the web interface |
| [Features](docs/features.md) | Detailed feature list |
| [API Reference](docs/api-reference.md) | API documentation for developers |
| [Deployment Guide](docs/deployment.md) | Deployment options and configurations |
| [FAQ](docs/faq.md) | Frequently asked questions, including [what data goes where](docs/faq.md#what-data-goes-where) |

For the parts of the DeepSeek API this wrapper uses, see [DeepSeek API notes](docs/deepseek-docs.md); the full reference is at https://api-docs.deepseek.com/.

## Version Progress

Below are screenshots showing the evolution of the DeepSeek Wrapper web UI and features over time:

**Pre-release**

![Pre-release UI](versions/pre-release.png)

_Initial UI and feature set before public release._

<!-- Add more screenshots here as you add new versions, e.g.:
<p align="center">
  <strong style="font-size:1.2em;">v0.2.0</strong>
</p>
<p align="center">
  <img src="versions/v0.2.0.png" alt="v0.2.0 UI" style="max-width: 600px; border-radius: 8px; box-shadow: 0 2px 8px #0002;">
</p>
<p align="center" style="font-size: 0.95em; color: #666;">
  <em>Added async endpoints and improved chat history.</em>
</p>
-->

**Tool Status & Caching Panel**

![Tool status and caching panel](docs/images/tool-status-panel.png)

_See per-tool status, cache stats, and manage tool caches directly from the UI._

## Features

### Features

#### Modern API
- Sync & async support
- Type hints throughout
- Clean error handling

#### Advanced Web UI
- Session-based chat history
- Markdown rendering
- File uploads & processing

#### Real-Time Awareness
- Current date & time info
- Multiple formats (ISO, US, EU)
- No external API required

#### Production Ready
- Automatic retries with backoff
- 94%+ test coverage
- Environment variable config

#### Function Calling
- Tool integration framework
- Built-in tools (Weather, Calculator)
- Custom tool creation system
- Tool status dashboard: visualize tool health, API key status, and cache performance in real time

#### API Key Management
- Integrated settings panel
- Secure API key storage in .env
- Tool configuration UI

## Web UI (FastAPI)

A modern, session-based chat interface for DeepSeek, built with FastAPI and Jinja2.

**To run locally:**
```bash
deepseek-wrapper web --open
```
(or `python -m deepseek_wrapper web`; during development, `uvicorn deepseek_wrapper.web:app --reload`, which
drops in-memory chats whenever code changes)
Then open [http://localhost:8000](http://localhost:8000) in your browser.

**Web UI Features:**
- Chat with DeepSeek LLM (session-based history)
- Async backend for fast, non-blocking responses
- Reset conversation button
- Timestamps, avatars, and chat bubbles
- **Markdown rendering with syntax highlighting (lazy-loaded)**
- Loading indicator while waiting for LLM
- **Non-flashing "Thinking…" indicator with progress bar and optional expandable live details**
- Error banner for API issues
- **Command palette (Ctrl+K) for quick actions**
- **Appearance settings**: compact density, show timestamps, reduced motion
- **Behavior settings**: auto-scroll during streaming, expand details by default
- **File uploads with chips, image preview, and progress** (text is read from .txt, and from PDF and .docx with the `files` extra, which `requirements.txt` includes; .doc files are not read)
- **Date separators for long conversations**
- **Virtualized chat history with configurable window size**
- **Accessible toasts for feedback (copy, errors, cache clears)**
- **Tool configuration in settings panel with API key management**

Note on models:
- Default model: `deepseek-flash`; the list of models comes from the DeepSeek API (see [Models](#models))
- Change the runtime model with `POST /api/set-model` or the Model tab in Settings

For a comprehensive guide to using the web interface, see the [Web UI Guide](docs/web-ui-guide.md).

## Installation

```bash
# From a clone of this repository: installs the package in editable mode
# with the web UI, PDF/Word extraction and development extras
pip install -r requirements.txt

# Or pick extras yourself: core library only, or with the web UI
pip install -e .
pip install -e ".[web]"
```

### Quickstart (Web UI)

PowerShell:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
"DEEPSEEK_API_KEY=sk-your-key" | Out-File -FilePath .env -Encoding ascii
deepseek-wrapper web --open
```

bash:

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
echo "DEEPSEEK_API_KEY=sk-your-key" > .env
deepseek-wrapper web --open
```

For detailed installation instructions, see the [Getting Started Guide](docs/getting-started.md).

## Terminal

Ask one question, or chat, without starting the web UI (the core package is enough):

```bash
deepseek-wrapper ask "Explain Python's GIL in two sentences"
git diff | deepseek-wrapper ask "Review this change"     # piped text is sent before the prompt
deepseek-wrapper ask "Summarise" --json < notes.txt      # {"content", "reasoning", "usage", "finish_reason"}
deepseek-wrapper chat --system "You are a patient tutor."
```

The reply goes to stdout and the model's reasoning to stderr (hide it with `--no-reasoning`), so output can be piped
or redirected. Both commands take `--model`, `--system`, `--max-tokens` and `--temperature`; `ask` also has
`--no-stream` and `--json`. In `chat`, `/reset` starts over, `/exit` or Ctrl+D quits, and Ctrl+C stops the current
reply but keeps the session. Errors print one line and exit with 1 (API or network), 2 (usage) or 3 (missing or
refused API key).

## Usage (Python)

```python
from deepseek_wrapper import DeepSeekClient
client = DeepSeekClient()
reply = client.chat_completion([{"role": "user", "content": "Hello world!"}])
print(reply)

# Async usage
import asyncio
async def main():
    reply = await client.async_chat_completion([{"role": "user", "content": "Hello async world!"}])
    print(reply)
# asyncio.run(main())
```

`generate_text` calls DeepSeek's FIM (fill-in-the-middle) completion endpoint, which is in beta and only
served on the beta base URL: `DeepSeekClient(DeepSeekConfig(base_url="https://api.deepseek.com/beta"))`.

### Real-Time Date Awareness

```python
from deepseek_wrapper import DeepSeekClient
from deepseek_wrapper.utils import get_realtime_info

# Get real-time date information as JSON
realtime_data = get_realtime_info()
print(realtime_data)  # Prints current date in multiple formats

# Create a client with real-time awareness
client = DeepSeekClient()

# Use in a system prompt
system_prompt = f"""You are a helpful assistant with real-time awareness.
Current date and time information:
{realtime_data}
"""

# Send a message with the real-time-aware system prompt
messages = [
    {"role": "system", "content": system_prompt},
    {"role": "user", "content": "What's today's date?"}
]

response = client.chat_completion(messages)
print(response)  # Will include the current date
```

### Function Calling with Tools

```python
from deepseek_wrapper import DeepSeekClient, DateTimeTool, WeatherTool, CalculatorTool

# Create a client and register tools
client = DeepSeekClient()
client.register_tool(DateTimeTool())
client.register_tool(WeatherTool())
client.register_tool(CalculatorTool())

# Create a conversation
messages = [
    {"role": "user", "content": "What's the weather in London today? Also, what's the square root of 144?"}
]

# Get a response with tool usage
response, tool_usage = client.chat_completion_with_tools(messages)

# Print the final response
print(response)

# See which tools were used
for tool in tool_usage:
    print(f"Used {tool['name']} with args: {tool['arguments']}")
```

For a complete API reference and advanced usage, see the [API Reference](docs/api-reference.md).

## Configuration
- Set `DEEPSEEK_API_KEY` in your `.env` or environment
- Optionally set `DEEPSEEK_BASE_URL` and `DEEPSEEK_DEFAULT_MODEL` in `.env` or the environment
- `timeout` and `max_retries` are not read from the environment: set them in `config.json` (see
  `config.example.json`) or pass them to `DeepSeekConfig(...)`. `max_retries` is the total number of attempts.
- See `.env.example`

**Default model:** `deepseek-flash` (see [Models](#models))

For deployment options and environment configurations, see the [Deployment Guide](docs/deployment.md).

## API Reference
All methods accept extra keyword args for model parameters (e.g., `temperature`, `top_p`, etc).

## Testing

```bash
pytest --cov=src/deepseek_wrapper
```

## Contributing

- Run `pre-commit install` to enable hooks

## Links
- [DeepSeek API Docs](https://platform.deepseek.com/docs)
- [OpenAI API Reference](https://platform.openai.com/docs/api-reference)
- [GitHub Repo](https://github.com/TMHSDigital/DeepSeek-Wrapper)

## License

Licensed under the Apache-2.0 license. See [LICENSE](LICENSE).

## Models

The model list comes from the DeepSeek API (`GET /models`), so new models show up without a code change. If that request fails, the app offers its built-in list: `deepseek-flash` (the default) and `deepseek-v4-pro`. Both show their reasoning in the Thinking panel.

Choose the model with `DEEPSEEK_DEFAULT_MODEL`, at runtime with `POST /api/set-model`, or in the Model tab of Settings. Any model ID the API offers can be used.

DeepSeek retired `deepseek-chat` and `deepseek-reasoner` on 2026-07-24. If one of these, or an older name such as `deepseek-coder`, is set in the environment or the config file, the app logs a warning and uses `deepseek-flash` instead.

# DeepSeek Wrapper

[![CI](https://github.com/TMHSDigital/DeepSeek-Wrapper/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/TMHSDigital/DeepSeek-Wrapper/actions/workflows/ci.yml)
[![Coverage](https://codecov.io/gh/TMHSDigital/DeepSeek-Wrapper/branch/main/graph/badge.svg)](https://codecov.io/gh/TMHSDigital/DeepSeek-Wrapper)
[![Latest release](https://img.shields.io/github/v/release/TMHSDigital/DeepSeek-Wrapper)](https://github.com/TMHSDigital/DeepSeek-Wrapper/releases)

A Python client for the DeepSeek API, with a chat page you run on your own machine and a command for the terminal.

![The chat page](docs/images/ui-overview.png)

- **Python client**: sync and async calls, streaming, retries with backoff, and tool calling.
- **Chat page**: streamed replies with the model's reasoning, file uploads, saved system prompts, and Markdown or
  JSON export. Chats are saved on your computer and listed in the sidebar; Settings can switch that off.
- **Terminal**: `deepseek-wrapper ask` for one question (it reads piped text), `deepseek-wrapper chat` for a session.
- **Tools the model can call**: date and time, calculator, weather, web search, Wolfram Alpha and email. The last four
  need their own keys or account settings.

You need Python 3.10 or newer and a [DeepSeek API key](https://platform.deepseek.com).

## Installation

```bash
git clone https://github.com/TMHSDigital/DeepSeek-Wrapper.git
cd DeepSeek-Wrapper

# Everything: the web UI, PDF/Word extraction and development extras
pip install -r requirements.txt

# Or pick extras yourself: core library only, or with the web UI
pip install -e .
pip install -e ".[web]"
```

### Quickstart (Web UI)

**Windows, with a double-click:** open the folder and double-click `DeepSeek Chat.cmd`. It finds a Python that can run the
chat (or asks before downloading what is missing), and opens the page in your browser. Keep its window open while you
chat; closing it stops the chat. For a desktop icon, right-click the file and choose *Show more options*, *Send to*,
*Desktop (create shortcut)*.

Or in PowerShell:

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

Then open [http://localhost:8000](http://localhost:8000). Without a key the page still opens and asks for one.
Opened without `--open`, the page first asks for [the access code](docs/web-ui-guide.md#the-access-code).

Step by step: [Getting Started](docs/getting-started.md). What everything on the page does: [Web UI Guide](docs/web-ui-guide.md).

## Terminal

Ask one question, or chat, without starting the web UI (the core package is enough):

```bash
deepseek-wrapper ask "Explain Python's GIL in two sentences"
git diff | deepseek-wrapper ask "Review this change"     # piped text is sent before the prompt
deepseek-wrapper ask "Summarize" --json < notes.txt      # {"content", "reasoning", "usage", "finish_reason"}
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

### Telling the model the date

The chat page does this for you. From Python, add it to the system prompt:

```python
from deepseek_wrapper import DeepSeekClient
from deepseek_wrapper.utils import get_realtime_info

# Get real-time date information as JSON
realtime_data = get_realtime_info()
print(realtime_data)  # Prints current date in multiple formats

client = DeepSeekClient()
system_prompt = f"""You are a helpful assistant.
Current date and time information:
{realtime_data}
"""

messages = [
    {"role": "system", "content": system_prompt},
    {"role": "user", "content": "What's today's date?"}
]

response = client.chat_completion(messages)
print(response)  # Will include the current date
```

### Letting the model call tools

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

Every method accepts extra keyword arguments for model parameters (`temperature`, `top_p` and so on). See the
[API Reference](docs/api-reference.md).

## Configuration
- Set `DEEPSEEK_API_KEY` in your `.env` or environment
- Optionally set `DEEPSEEK_BASE_URL` and `DEEPSEEK_DEFAULT_MODEL` in `.env` or the environment
- `timeout` and `max_retries` are not read from the environment: set them in `config.json` (see
  `config.example.json`) or pass them to `DeepSeekConfig(...)`. `max_retries` is the total number of attempts.
- `.env.example` lists every setting

**Default model:** `deepseek-flash` (see [Models](#models))

For deployment options and environment configurations, see the [Deployment Guide](docs/deployment.md).

## Models

The model list comes from the DeepSeek API (`GET /models`), so new models show up without a code change. If that request fails, the app offers its built-in list: `deepseek-flash` (the default) and `deepseek-v4-pro`. Both show their reasoning in the Thinking panel.

Choose the model with `DEEPSEEK_DEFAULT_MODEL`, at runtime with `POST /api/set-model`, or in the list in the message box. Any model ID the API offers can be used.

DeepSeek retired `deepseek-chat` and `deepseek-reasoner` on 2026-07-24. If one of these, or an older name such as `deepseek-coder`, is set in the environment or the config file, the app logs a warning and uses `deepseek-flash` instead.

## Documentation

- [Getting Started](docs/getting-started.md)
- [Web UI Guide](docs/web-ui-guide.md)
- [Features](docs/features.md)
- [API Reference](docs/api-reference.md): the Python client and the HTTP endpoints
- [Deployment](docs/deployment.md): Docker, Heroku and other hosts, and every environment variable
- [FAQ](docs/faq.md), including [what data goes where](docs/faq.md#what-data-goes-where)
- [DeepSeek API notes](docs/deepseek-docs.md): the parts of DeepSeek's API this project uses

## Development

```bash
pytest --cov=src/deepseek_wrapper
pre-commit install
```

See [CONTRIBUTING.md](docs/CONTRIBUTING.md).

## License

Apache-2.0. See [LICENSE](LICENSE).

# API Reference

The Python client first, then the HTTP endpoints of the web UI.

- [Client](#client)
  - [DeepSeek Client](#deepseek-client)
  - [DeepSeek Config](#deepseek-config)
- [Realtime Information](#realtime-information)
  - [get_realtime_info()](#get_realtime_info)
- [Tools](#tools)
  - [Tool Registry](#tool-registry)
  - [Built-in Tools](#built-in-tools)
  - [Using Tools](#using-tools)
  - [Creating Custom Tools](#creating-custom-tools)
- [Error Handling](#error-handling)
  - [DeepSeekAPIError](#deepseekapierror)
  - [DeepSeekAuthError](#deepseekautherror)
- [REST API Endpoints](#rest-api-endpoints)

## Client

### DeepSeek Client

The main client for interacting with the DeepSeek API.

```python
from deepseek_wrapper import DeepSeekClient

# Create a client with default config (from environment variables)
client = DeepSeekClient()

# Or with custom configuration
from deepseek_wrapper import DeepSeekConfig
config = DeepSeekConfig(
    api_key="your-api-key",
    base_url="https://api.deepseek.com/v1",
    timeout=30
)
client = DeepSeekClient(config)
```

#### Methods

- **generate_text**(prompt: str, **kwargs) -> str
  
  Text completion (DeepSeek's FIM completion, in beta). It posts to `{base_url}/completions`,
  which DeepSeek serves only on the beta base URL, so create the client with
  `DeepSeekConfig(base_url="https://api.deepseek.com/beta")`. For ordinary chat, use
  `chat_completion`.
  
  ```python
  beta = DeepSeekClient(DeepSeekConfig(base_url="https://api.deepseek.com/beta"))
  result = beta.generate_text("def fib(n):", max_tokens=100)
  ```

- **async_generate_text**(prompt: str, **kwargs) -> str
  
  Asynchronous `generate_text`; needs the same beta base URL.
  
  ```python
  result = await client.async_generate_text("Hello, world!", max_tokens=100)
  ```

- **chat_completion**(messages: List[Dict[str, str]], **kwargs) -> str
  
  Get a response for a chat conversation.
  
  ```python
  messages = [
      {"role": "system", "content": "You are a helpful assistant."},
      {"role": "user", "content": "Hello, who are you?"}
  ]
  response = client.chat_completion(messages)
  ```

- **async_chat_completion**(messages: List[Dict[str, str]], **kwargs) -> str
  
  Asynchronously get a response for a chat conversation.
  
  ```python
  response = await client.async_chat_completion(messages)
  ```

- **async_chat_completion_stream**(messages: List[Dict[str, str]], **kwargs) -> AsyncGenerator[str, None]
  
  Stream a chat response.
  
  ```python
  async for chunk in client.async_chat_completion_stream(messages):
      print(chunk, end="", flush=True)
  ```

- **chat_completion_full**(messages, **kwargs) -> ChatResult / **async_chat_completion_full**(...)

  Like `chat_completion`, but returns a `ChatResult` with `content`, `reasoning` (the model's
  `reasoning_content`, for thinking models), `usage` (token counts), `finish_reason` (`"length"`
  means the reply was cut off) and `raw` (the whole API response).

  ```python
  from deepseek_wrapper import ChatResult
  result = client.chat_completion_full(messages)
  print(result.content, result.usage, result.finish_reason)
  ```

- **chat_completion_stream**(messages, **kwargs) -> Iterator[dict]

  Synchronous streaming. Yields the same events as `async_chat_completion_stream_events`:
  `{"type": "content", "text": ...}` and `{"type": "reasoning", "text": ...}` while the reply
  arrives, then `{"type": "usage", "prompt_tokens": ..., "completion_tokens": ...}` (with
  `prompt_cache_hit_tokens` / `prompt_cache_miss_tokens` when the API reports them) and
  `{"type": "finish", "reason": ...}`.

  ```python
  for event in client.chat_completion_stream(messages):
      if event["type"] == "content":
          print(event["text"], end="", flush=True)
  ```

- **chat_completion_with_tools**(messages, tools=None, tool_choice="auto", max_tools_to_use=3, **kwargs)
  
  Get a chat completion with tool use capability. Returns `(response, tool_usage)`:
  the final reply text, and a list of the tool calls the model made, each
  `{"name": str, "arguments": dict}` (empty when no tool was used).
  
  ```python
  # Register tools with the client
  client.register_tool(DateTimeTool())
  client.register_tool(WeatherTool())
  
  # Or pass them directly to the function
  from deepseek_wrapper import DateTimeTool, CalculatorTool
  response, tool_usage = client.chat_completion_with_tools(
      messages,
      tools=[DateTimeTool(), CalculatorTool()],
      tool_choice="auto"
  )
  ```

- **async_chat_completion_with_tools**(messages, tools=None, tool_choice="auto", max_tools_to_use=3, **kwargs)
  
  Asynchronously get a chat completion with tool use capability.
  
  ```python
  response, tool_usage = await client.async_chat_completion_with_tools(messages, tools=[WeatherTool()])
  ```

- **register_tool**(tool)
  
  Register a tool with the client.
  
  ```python
  from deepseek_wrapper import DateTimeTool
  client.register_tool(DateTimeTool())
  ```

- **unregister_tool**(tool_name)
  
  Unregister a tool by name.
  
  ```python
  client.unregister_tool("date_time")
  ```

- **list_tools**()
  
  List all registered tool names.
  
  ```python
  tool_names = client.list_tools()
  ```

### DeepSeek Config

Configuration for the DeepSeek client.

```python
from deepseek_wrapper import DeepSeekConfig

config = DeepSeekConfig(
    api_key="your-api-key",  # Defaults to os.environ.get("DEEPSEEK_API_KEY")
    base_url="https://api.deepseek.com/v1",  # API base URL (a trailing slash is removed)
    timeout=30.0,  # Request timeout in seconds
    max_retries=3,  # Total attempts for a request that fails with a retryable error
    default_model="deepseek-flash",  # Model used when a call does not pass model=
)
```

A missing API key raises `ValueError` here, before any request is sent.

### Client lifecycle and other methods

The client holds two HTTP connection pools. Close them when you are done, or use it as a context manager:

```python
with DeepSeekClient() as client:            # or: client.close()
    ...
async with DeepSeekClient() as client:      # or: await client.aclose()
    ...
```

- **get_available_models**() -> List[str]: models the API serves (`GET /models`, cached for 10 minutes), or the built-in list when the API cannot be reached.
- **get_default_model**() / **set_default_model**(model): the model used when a call does not pass `model=`; `set_default_model` also saves it to the config file.
- **clear_tool_caches**() / **clear_tool_cache**(tool_name): drop cached tool results.
- **async_chat_completion_stream_events**(messages, **kwargs): async version of `chat_completion_stream`, yielding the same event dicts.
- **async_chat_completion_stream_with_tools**(messages, max_tool_rounds=3, **kwargs): streams like the above, using DeepSeek's native tool calling with the registered tools; also yields `{"type": "tool_call", "name": ..., "arguments": {...}}` before a tool runs and `{"type": "tool_result", "name": ..., "success": bool}` after.

## Realtime Information

### get_realtime_info()

Get real-time date and time information in various formats.

```python
from deepseek_wrapper.utils import get_realtime_info

# Get real-time information as JSON string
realtime_info = get_realtime_info()
print(realtime_info)
```

Output example:

```json
{
  "current_datetime": {
    "iso": "2025-05-17T14:30:45.123456",
    "date": "2025-05-17",
    "time": "14:30:45",
    "day_of_week": "Saturday",
    "month": "May",
    "year": "2025",
    "unix_timestamp": 1747752245,
    "utc": "2025-05-17 18:30:45 UTC"
  },
  "formatted": {
    "us_date": "05/17/2025",
    "eu_date": "17/05/2025",
    "short_date": "May 17, 2025",
    "long_date": "May 17, 2025",
    "time_12h": "2:30 PM",
    "time_24h": "14:30",
    "day_and_date": "Saturday, May 17, 2025"
  }
}
```

## Tools

A tool is something the model can ask to run, such as a weather lookup. You register tools with the client.

### Tool Registry

The `ToolRegistry` class manages a collection of tools that can be used by the AI.

```python
from deepseek_wrapper import ToolRegistry

# Create a registry
registry = ToolRegistry()

# Register tools
from deepseek_wrapper import DateTimeTool, WeatherTool
registry.register(DateTimeTool())
registry.register(WeatherTool())

# Run a tool
result = registry.run_tool("date_time")
print(result.content)  # Tool output
```

### Built-in Tools

The DeepSeek Wrapper comes with several built-in tools:

- **DateTimeTool** - Get current date and time information in various formats
  ```python
  from deepseek_wrapper import DateTimeTool
  tool = DateTimeTool()
  result = tool.run(timezone="America/New_York", format="full")
  ```

- **CalculatorTool** - Perform mathematical calculations
  ```python
  from deepseek_wrapper import CalculatorTool
  tool = CalculatorTool()
  result = tool.run(expression="25 * 4 + sin(0.5)")
  ```

- **WeatherTool** - Get current weather conditions or forecasts
  ```python
  from deepseek_wrapper import WeatherTool
  tool = WeatherTool()
  result = tool.run(location="New York", forecast_days=3, units="metric")
  ```

- **WebSearchTool** - Search the web for information
  ```python
  from deepseek_wrapper import WebSearchTool
  tool = WebSearchTool()
  result = tool.run(query="latest news about AI", num_results=5)
  ```

- **EmailTool** (`from deepseek_wrapper.tools import EmailTool`) - Send email over SMTP (`EMAIL_SMTP_SERVER`,
  `EMAIL_SMTP_PORT`, `EMAIL_USERNAME`, `EMAIL_PASSWORD`). It only sends to your own address and
  to `EMAIL_ALLOWED_RECIPIENTS`, and it does not send at all unless `EMAIL_DRY_RUN` is `false`, `0`, `no` or `off`; in a dry run
  it reports what it would have sent.

- **WolframAlphaTool** - Query Wolfram Alpha for computational knowledge
  ```python
  from deepseek_wrapper import WolframAlphaTool
  tool = WolframAlphaTool()
  result = tool.run(query="population of Germany")
  ```

### Using Tools

Tools can be used in two ways:

1. **Directly** - You call the tool methods yourself
   ```python
   from deepseek_wrapper import DateTimeTool
   tool = DateTimeTool()
   result = tool.run(timezone="Europe/London")
   print(result.content)
   ```

2. **Through the DeepSeek client** - Let the AI decide when to use tools
   ```python
   from deepseek_wrapper import DeepSeekClient, DateTimeTool, WeatherTool
   
   client = DeepSeekClient()
   client.register_tool(DateTimeTool())
   client.register_tool(WeatherTool())
   
   messages = [
       {"role": "user", "content": "What's the weather like in London today and what date is it?"}
   ]
   
   response, tool_usage = client.chat_completion_with_tools(messages)
   print(response)
   for call in tool_usage:  # each call is {"name": ..., "arguments": {...}}
       print(call["name"], call["arguments"])
   ```

### Creating Custom Tools

You can create custom tools by subclassing the `Tool` class:

```python
from deepseek_wrapper.tools import Tool, ToolResult
from typing import Dict

class MyCustomTool(Tool[Dict[str, str]]):
    """Example custom tool."""
    
    name = "my_custom_tool"
    description = "A custom tool that does something useful"
    parameters = {
        "param1": {
            "type": "string",
            "description": "First parameter description"
        },
        "param2": {
            "type": "integer",
            "description": "Second parameter description",
            "default": 42
        }
    }
    required_params = ["param1"]
    
    def _run(self, param1: str, param2: int = 42) -> Dict[str, str]:
        """Implement the tool's functionality."""
        # Your custom logic here
        return {
            "result": f"Processed {param1} with value {param2}",
            "status": "success"
        }

# Use your custom tool
tool = MyCustomTool()
result = tool.run(param1="test", param2=100)
print(result.content)  # Access the returned data

# Or register it with a client
client = DeepSeekClient()
client.register_tool(MyCustomTool())
```

## Error Handling

### DeepSeekAPIError

Base exception for API-related errors.

```python
from deepseek_wrapper import DeepSeekAPIError

try:
    response = client.generate_text("Hello", max_tokens=1000000)  # Too many tokens
except DeepSeekAPIError as e:
    print(f"API error: {e}")
```

### DeepSeekAuthError

The API rejected the key (HTTP 401). A key that is not set at all raises `ValueError` when the
`DeepSeekConfig` (or `DeepSeekClient()`) is created.

```python
from deepseek_wrapper import DeepSeekAuthError

try:
    client = DeepSeekClient(DeepSeekConfig(api_key="invalid-key"))
    response = client.generate_text("Hello")
except DeepSeekAuthError as e:
    print(f"Authentication error: {e}")
```

## REST API Endpoints

### Endpoint summary

| Method | Path |
|--------|------|
| GET | `/` |
| GET | `/c/{chat_id}` (open a chat) |
| GET | `/api/conversations` |
| DELETE | `/api/conversations` |
| DELETE | `/api/conversations/{chat_id}` |
| POST | `/chat` |
| POST | `/reset` |
| POST | `/upload` |
| POST | `/chat/stream` |
| POST | `/save_api_keys` |
| POST | `/api/save-api-keys` |
| GET | `/api/key-status` |
| GET | `/api/settings` |
| POST | `/api/deepseek-key` |
| POST | `/api/deepseek-key/check` |
| POST | `/api/tools/{kind}` |
| DELETE | `/api/tools/{kind}` |
| POST | `/api/tools/{kind}/test` |
| POST | `/api/email-sending` |
| GET | `/api/chat-retention` |
| POST | `/api/chat-retention` |
| POST | `/api/local-access` |
| GET | `/api/tool-status` |
| POST | `/api/clear-caches` |
| GET | `/api/models` |
| POST | `/api/set-model` |
| GET | `/api/config` |
| POST | `/api/set-config` |
| GET | `/api/export` (`?format=md` or `json`) |
| GET | `/healthz` (`?deep=1` also checks the DeepSeek API) |
| POST | `/api/import` |

### Streaming chat (POST `/chat/stream`)

Server-Sent Events stream of assistant output. The request is a JSON body (`Content-Type: application/json`,
415 otherwise), so the message and system prompt never appear in the URL, access logs or browser history:

```json
{ "user_message": "hello", "system_prompt": "Answer like a pirate.", "tz": "Europe/Berlin" }
{ "regenerate": true }
{ "user_message": "fixed version", "edit": true }
```

The chat page reads the stream with `fetch()` (`EventSource` can only send GET) and stops it by aborting the
request. `GET /chat/stream` is not accepted (405). Requests from other sites are refused (403).

Message types:

```json
{ "type": "user_msg_received", "message": {"role":"user","content":"...","id":"...","timestamp":"2026-12-12T10:00:00Z"}, "saved": true }
{ "type": "assistant_msg_start", "message": {"role":"assistant","content":"","timestamp":"..."} }
{ "type": "context_trimmed", "left_out": 12, "note": "The 12 oldest messages in this chat were not sent ..." }
{ "type": "reasoning_chunk", "chunk": "thinking text (reasoning models)" }
{ "type": "tool_call", "name": "weather" }
{ "type": "content_chunk", "chunk": "partial text" }
{ "type": "replace_content", "content": "final processed text" }
{ "type": "complete", "message": {"role":"assistant","content":"...","timestamp":"..."}, "content_html": "<p>...</p>", "notes_html": "", "usage_html": "" }
{ "type": "error", "error": "Your DeepSeek account is out of credit.", "hint": "Add credit at platform.deepseek.com, then try again." }
```

`saved` is only there while chats are being saved; `false` means the file could not be written. `notes_html` and
`usage_html` are what the page shows under the reply.

The `complete` message can also carry `reasoning`, `tools` (`[{name, arguments, success}]`), `usage`
(`{prompt_tokens, completion_tokens}`, plus `prompt_cache_hit_tokens` and `prompt_cache_miss_tokens` when
DeepSeek reports how much of the prompt came from its context cache, which is billed lower), `truncated` (`"length"` or `"content_filter"`) and `left_out` (how many
of the oldest messages were not sent to the model because of `MAX_CONTEXT_TOKENS`; `context_trimmed` announces the
same before the reply). Timestamps are ISO 8601 in
UTC. When the client closes the stream (Stop), no `complete` is sent and the partial reply is saved with
`stopped: true`; after an `error` event the partial reply is saved with `stopped: true`, `error` and
`error_hint`.

Query parameters: `chat` names the chat (32 hex digits, from the page's `data-chat-id`); add `new=1` while it has no
messages. Without `chat`, the browser's current chat is used. A chat that was deleted answers 404. `/upload`,
`/api/export`, `/api/import` and `/reset` take the same parameters.

Body fields:
- `user_message`: the message to answer, at most 200,000 characters. Optional when the last stored message is an
  unanswered user message (it is answered), or with `regenerate: true`.
- `system_prompt`: optional, at most 200,000 characters
- `regenerate: true`: drop the last exchange and answer its user message again
- `edit: true`: replace the last user message with `user_message` and answer it
- `tz`: optional IANA time zone of the reader, so the model's "today" is the reader's date

Errors before the stream starts (malformed body, message too long, nothing to regenerate, no message) are JSON
responses `{"error": "..."}` with status 400, 413, 415 or 500.

### The access code

While `ALLOWED_HOSTS` holds only local names (the default) and the app is reached from inside its own computer, every route
except `/static/...`, `GET /healthz` and `POST /api/local-access` answers 403 until the caller has shown the access code:
`{"success": false, "error": "...", "needs": "code" or "elsewhere", "access_locked": true}`, or for a page the form that asks for it.

A browser gets a cookie from `POST /api/local-access`. A script sends the pass from there in the header `X-Local-Access`, and
with anything but GET also `Origin` with the app's own address:

```bash
APP=http://localhost:8000
CODE=$(cat local-access-code.txt)
PASS=$(curl -s $APP/api/local-access -H "Origin: $APP" -H "Content-Type: application/json" -d "{\"code\": \"$CODE\"}" \
  | python -c "import json, sys; print(json.load(sys.stdin)['pass'])")
curl -s $APP/api/conversations -H "X-Local-Access: $PASS"
```

With other names in `ALLOWED_HOSTS`, or in a container, there is no such lock; see [Deployment](deployment.md#who-can-open-the-app).

### Saved chats

- `GET /api/conversations`: `{"available", "saving", "locked", "folder", "retention_days", "retention_locked",
  "conversations"}`, where each conversation is `{"id", "title", "updated", "messages"}`, newest first. `available` is false for a visitor who may not
  use saved chats (then the list is empty), `locked` is true when `SAVE_CHATS` decides, and
  `retention_locked` when `CHAT_RETENTION_DAYS` does.
- `DELETE /api/conversations/{chat_id}` and `DELETE /api/conversations`: delete one saved chat, or all, with their uploads.

### Settings and status routes

State-changing routes accept only `Content-Type: application/json` (415 otherwise) and refuse requests sent from
other sites (403). Errors are `{"success": false, "error": "..."}`.

**Local only** routes answer 403 with `"needs"` unless the request comes from a page of this app in a browser on the computer
that runs it. `"elsewhere"`: a remote address, a proxy, a host name that is not local, an `Origin` that is not the page's own,
or `ALLOWED_HOSTS` with other names. `"code"`: the header `X-Local-Access` does not hold a pass
from `POST /api/local-access`. No route returns a saved key or password.

- `GET /api/settings`: version, reply settings and their defaults, and the state of the key and of each tool. Names of
  servers, addresses and IDs are only included for a local visitor.
- `POST /api/deepseek-key` (local only): `{"api_key": "..."}`. Asks DeepSeek about the key, then saves it as
  `DEEPSEEK_API_KEY` in `.env` and uses it. 400 when DeepSeek refuses it and 502 when it cannot be asked: the key in use
  stays. 409 when the variable is set where the app is started.
- `POST /api/deepseek-key/check` (local only): tests the key in use and reads the balance (`GET /models` and
  `GET /user/balance`).
- `POST /api/tools/{kind}` (local only), for `web_search`, `weather`, `wolfram_alpha` or `email`: saves the settings given, then
  tests them. An empty key or password stays as it is; any other empty value is removed. `POST /api/tools/{kind}/test` only
  tests, and `DELETE /api/tools/{kind}` removes them. The answer holds the tool's `state`: `off`, `untested`, `works`, `refused` or
  `unchecked` (the service could not be asked).
- `POST /api/email-sending` (local only): `{"on": true}` sends emails for real.
- `GET /api/chat-retention?days=30` (local only): how many saved chats that would delete now (`would_delete`).
  `POST /api/chat-retention` with `{"days": 30, "would_delete": 4}` switches it on, or answers 409 with the new number when it
  has changed. `days` is 0 (never), 30, 90 or 365.
- `POST /api/local-access`: `{"code": "..."}` with the code from `local-access-code.txt`, or `{"ticket": "..."}` from the address
  the launcher opens, or `{"pass": "..."}` with an earlier pass. Answers `{"success": true, "pass": "..."}` and sets a cookie
  that opens the pages and chats but changes no key. Both work until the app stops.
- `POST /save_api_keys` (alias `/api/save-api-keys`, local only): `{"SEARCH_API_KEY": "...", ...}`. Saves tool settings without a
  test; values must be text, and empty ones are ignored.
- `POST /api/set-model`: `{"model": "deepseek-v4-pro"}`; the model must be in `GET /api/models`.
- `POST /api/set-config`: `{"key": ..., "value": ...}` for `temperature` (0 to 2), `reasoning` (`off`, `low`, `high` or
  `max`), `max_tokens` (1 to 393216, or null for no limit) or `save_chats` (bool; 403 for a visitor who may not use saved chats, 409 when `SAVE_CHATS`
  decides).
- `POST /api/clear-caches` (optionally `?tool_name=weather`): clear tool result caches.
- `GET /api/tool-status`, `GET /api/key-status`, `GET /api/models`, `GET /api/config`: read-only status.
  `GET /api/key-status` gives a visitor who is not local only true or false.
- `POST /api/import`: the list `GET /api/export?format=json` returns; replaces the open chat, or starts a new one if that is
  saved. Only known
  fields are kept (role, content, timestamp, reasoning, usage, tools, truncated, stopped, error, left_out, uploads);
  user messages get new ids; uploads whose stored file is gone are dropped. Answers
  `{"success": true, "messages": N, "missing_files": M}`, or 400 (with the first problem found and nothing changed),
  413 (over 5 MB) or 415 (not JSON).
- `GET /healthz`: `{"status": "ok", "version": "...", "api_key_set": true}` with 200, without a session or an API
  call. `?deep=1` also asks the DeepSeek API for its model list and adds `"api"`: `"ok"`, `"rejected"` (the key was
  refused), `"unreachable"` or `"no_api_key"`; anything but `"ok"` answers 503 with `"status": "degraded"`. The deep
  result is reused for 30 seconds.

### Chat (POST `/chat`)
Form field `user_message` with current session history; returns the rendered HTML page.

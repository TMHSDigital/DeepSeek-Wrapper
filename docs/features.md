# Features

## Python client

- Sync and async chat completions, with streaming in both
- `chat_completion_full` returns the reasoning, token usage and finish reason along with the text
- Failed requests are retried with a growing delay (429, 5xx and network errors). A stream is retried only until its
  first text arrives, so text is never repeated.
- Tool calling with the built-in tools or your own `Tool` subclasses
- Type hints on the public API

See the [API Reference](api-reference.md).

## Chat page

- Replies stream in, with the model's reasoning in a panel you can open
- Chats are saved on your computer, listed in a sidebar, and open again after a restart; saving can be switched off
- The sidebar also lists the questions in the open chat, to jump back to one
- Stop, regenerate, and edit your last message; try again when a reply fails
- Markdown with highlighted code and a copy button on each code block
- File uploads: the text of PDF, DOCX and plain-text files is given to the model
  ([supported types](web-ui-guide.md#supported-file-types))
- One Settings page with search and Undo: model, reasoning, prompts, keys, tools and saved chats
- Saved system prompts, light and dark themes, a command palette (Ctrl+K) and keyboard shortcuts
- Export as Markdown or JSON, and import from JSON
- Token counts under each reply, including tokens DeepSeek served from its context cache

See the [Web UI Guide](web-ui-guide.md).

## Tools

| Tool | Class | Needs |
|---|---|---|
| Date and time | `DateTimeTool` | nothing |
| Calculator | `CalculatorTool` | nothing |
| Weather | `WeatherTool` | an OpenWeatherMap key |
| Web search | `WebSearchTool` | a Google Programmable Search key and engine ID |
| Wolfram Alpha | `WolframAlphaTool` | an App ID |
| Email | `EmailTool` | an SMTP account. It only logs messages until `EMAIL_DRY_RUN=false`. |

Results are cached in memory for 5 minutes by default, keyed by the tool's arguments. Settings, Tools tests
each tool and shows whether its key works.

## The date in every chat

The chat page adds one line to the system prompt with today's date in your time zone. It changes once a day, so
DeepSeek's context cache still applies. The exact time comes from the date and time tool. In your own code, use
[`get_realtime_info()`](api-reference.md#get_realtime_info).

## Terminal

`deepseek-wrapper ask` answers one prompt and reads piped text; `deepseek-wrapper chat` keeps a session. See
[Terminal](../README.md#terminal).

## What it does not do

- There is no login for an app served to others. Do not expose the page to the internet without putting authentication in
  front of it. On your own computer, the page opens only after [the access code](web-ui-guide.md#the-access-code).
- There are no user accounts, so the saved chats are one list. By default only a browser on the same computer gets it.
- There is no rate limiting on the chat page, and no filtering of what the model says.
- The model cannot see images; only the file name is shared with it.

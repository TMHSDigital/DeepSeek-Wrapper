# DeepSeek API

DeepSeek's own documentation is the reference for the API: https://api-docs.deepseek.com/

What this wrapper relies on:

- **Base URLs**: `https://api.deepseek.com/v1` for chat completions (the default `DEEPSEEK_BASE_URL`), and
  `https://api.deepseek.com/beta` for FIM completion, which `generate_text` uses.
- **Models**: the client asks the API for its list (`GET /models`). The built-in fallback is `deepseek-flash`
  (default) and `deepseek-v4-pro`. `deepseek-chat` and `deepseek-reasoner` were retired on 2026-07-24 and are
  replaced by `deepseek-flash` when found in saved settings.
- **Chat completions** (`POST /chat/completions`): OpenAI-compatible messages, streaming over Server-Sent Events,
  `stream_options.include_usage` for token counts, and `reasoning_content` from thinking models.
- **Tool calls**: the web UI and `async_chat_completion_stream_with_tools` use DeepSeek's native `tools`
  parameter; `chat_completion_with_tools` uses a text-based protocol described in the API reference.
- **Errors**: 401 means the key was rejected (`DeepSeekAuthError`); 429 and 5xx are retried.

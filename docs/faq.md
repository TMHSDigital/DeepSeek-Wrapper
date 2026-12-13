# Frequently Asked Questions

## General Questions

### What is DeepSeek Wrapper?
DeepSeek Wrapper is a modern web interface and client library for interacting with DeepSeek's AI models. It provides a user-friendly chat interface, document processing capabilities, and a clean API for developers.

### Which DeepSeek models are supported?
The wrapper supports the current DeepSeek chat models (and FIM completion on the beta base URL); there is no embeddings support. You can configure which model you want to use through environment variables or the API.

### Do I need a DeepSeek API key?
Yes, you need an API key from DeepSeek to use this wrapper. You can obtain one by signing up at [https://platform.deepseek.com](https://platform.deepseek.com).

## Installation & Setup

### How do I install DeepSeek Wrapper?
You can install it by cloning the repository and installing the dependencies with pip. See the [Getting Started](getting-started.md) guide for detailed instructions.

### What are the system requirements?
- Python 3.10 or higher
- Modern web browser (for UI)
- Internet connection
- DeepSeek API key

### How do I set my API key?
Add your API key to the `.env` file in the root directory:
```
DEEPSEEK_API_KEY=your_api_key_here
```

### Can I use this wrapper offline?
No, the wrapper needs to connect to the DeepSeek API servers, which requires an internet connection.

## Usage

### How do I start a new conversation?
In the web UI, click the reset icon next to Send (or choose "Reset Conversation" in the Ctrl+K command palette). Programmatically, post to `/chat` with a `user_message` form field to begin a session-backed exchange.

### Can I upload files to provide context?
Yes, you can upload PDF, DOCX, and TXT files using the file upload button next to the input field. The content will be processed and included in the context for your next message.

### How do I set a custom system prompt?
In the web UI, click the settings icon and enter your system prompt in the appropriate field. In the API, include the `system_prompt` parameter in your request.

### Can I export my conversations?
Yes: the Export button in the header (or Alt+E) downloads the conversation as a Markdown file.

## Troubleshooting

### The application won't start
- Ensure you have Python 3.10+ installed
- Verify that all dependencies are installed
- Check that your `.env` file exists and contains your API key
- Look at the console output for specific error messages

### I'm getting API key errors
- Ensure your API key is correctly set in the `.env` file
- Check that the API key is valid and active
- Make sure there are no extra spaces or quotes around the key

### The AI responses are cut off
- This may be due to token limits. Try shortening your messages or context
- Check your internet connection, as streaming might be interrupted

### File uploads aren't working
- Ensure the file is in a supported format (PDF, DOCX, TXT)
- Check that the file size is within the limit (20 MB)
- Verify that the uploads directory exists and is writable

## Development

### How can I contribute to the project?
See the [CONTRIBUTING.md](CONTRIBUTING.md) file for guidelines on how to contribute to the project.

### Can I extend the UI with custom components?
Yes, the frontend is built with HTML, CSS, and JavaScript. You can modify or extend it by editing the templates and static files.

### How do I add support for a new file format?
Add the extension to `ALLOWED_UPLOAD_EXTENSIONS` in `src/deepseek_wrapper/web.py` and to the file input's `accept` list in `templates/chat.html`, then read its text in `extract_upload`.

### Is there an API for programmatic access?
Yes. Use the Python client API, or the implemented FastAPI endpoints documented in the [API Reference](api-reference.md). Some broader REST endpoints are X planned.

## Pricing & Limits

### Is DeepSeek Wrapper free to use?
The wrapper itself is open-source and free to use. However, you'll need a DeepSeek API key, which may have associated costs depending on your usage.

### Are there rate limits?
Rate limits are determined by DeepSeek's API policies. The wrapper itself doesn't impose additional limits.

### How can I monitor my API usage and costs?
The web UI shows the tokens each reply used under the reply (input and output, summed over tool calls). For totals and costs, use the DeepSeek platform dashboard.

## Security

### Is my data secure?
The wrapper doesn't store your conversations on external servers, and its API calls use HTTPS. Your messages, and the text of files you upload, are sent to DeepSeek for processing, subject to their privacy policy. See [What data goes where](#what-data-goes-where) for everything else the app contacts or keeps.

### What data goes where?

Outside services the app contacts:

| Service | When | What is sent |
|---|---|---|
| DeepSeek API | Every reply | The chat history, the system prompt, text extracted from uploads, and tool results |
| Google Fonts and jsDelivr | Every page load of the web UI | Your browser's IP address and usual request headers (fonts and the Markdown, sanitizer and code-highlighting scripts) |
| Google Custom Search | When the web search tool runs (`SEARCH_API_KEY` set) | The search query |
| OpenWeatherMap | When the weather tool runs (`OPENWEATHERMAP_API_KEY` set) | The location asked about |
| Wolfram Alpha | When the Wolfram Alpha tool runs (`WOLFRAM_ALPHA_APP_ID` set) | The query |
| Your SMTP server | When the email tool sends (`EMAIL_DRY_RUN=false`) | The message and its recipients |

What the app keeps:

- **Chat history**: in the server's memory only, until New Chat or a restart.
- **Uploaded files**: on disk in `UPLOAD_DIR` (default `./uploads`), deleted by New Chat or after `UPLOAD_RETENTION_DAYS` (default 30; `0` keeps them).
- **Settings**: keys saved from the Settings panel go to `.env`; other settings to `config.json`.
- **Browser storage**: your avatar, system prompt and display preferences stay in the browser's local storage until you clear it; New Chat does not remove them.
- **Tool results**: cached in the server's memory for 5 minutes (until a restart); Settings → Tools can clear them.
- **Logs**: the app does not log message text. The web server's access log does record the address of each
  streamed reply, which currently includes the message (see issue #29).

### Are my API keys protected?
API keys are stored in the `.env` file, which should not be committed to version control. In production, use secure environment variable handling appropriate for your deployment platform. 
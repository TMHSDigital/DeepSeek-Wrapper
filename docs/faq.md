# Frequently Asked Questions

## General Questions

### What is DeepSeek Wrapper?
A Python client for the DeepSeek API, with a chat page you run yourself and a command for the terminal.

### Which DeepSeek models are supported?
The wrapper supports the current DeepSeek chat models (and FIM completion on the beta base URL); there is no embeddings support. You can configure which model you want to use through environment variables or the API.

### Do I need a DeepSeek API key?
Yes, you need an API key from DeepSeek to use this wrapper. You can obtain one by signing up at [https://platform.deepseek.com](https://platform.deepseek.com).

## Installation & Setup

### How do I install DeepSeek Wrapper?
You can install it by cloning the repository and installing the dependencies with pip. See the [Getting Started](getting-started.md) guide for detailed instructions.

### What are the system requirements?
- Python 3.10 or higher
- A current web browser, for the chat page
- Internet connection
- DeepSeek API key

### How do I set my API key?
On the computer that runs the app, enter it in Settings, **DeepSeek key**. Or add it to the `.env` file in the root directory:
```
DEEPSEEK_API_KEY=your_api_key_here
```

### Can I use this wrapper offline?
No, the wrapper needs to connect to the DeepSeek API servers, which requires an internet connection.

## Usage

### How do I start a new conversation?
In the web UI, click **New chat** in the sidebar. The chat you leave stays in the list of saved chats, unless saving is off. Programmatically, post to `/chat` with a `user_message` form field to begin a session-backed exchange.

### Can I upload files to provide context?
Yes, with the paperclip in the message box. The text of PDF, DOCX and plain-text files (such as .txt, .md, .csv, .json and .py) is sent with your next message. See [the full list](web-ui-guide.md#supported-file-types).

### How do I set a custom system prompt?
In the web UI, open Settings, **Prompts** and choose **New prompt**. In the API, include the `system_prompt` parameter in your request.

### Can I export my conversations?
Yes: the **...** menu at the bottom of the sidebar, then **Export as Markdown** (or Alt+E). **Export as JSON** makes a file that **Import a JSON export** can bring back, also on another computer.

## Troubleshooting

### The application won't start
- Ensure you have Python 3.10+ installed
- Verify that all dependencies are installed
- Check that your `.env` file exists and contains your API key
- Look at the console output for specific error messages

### I'm getting API key errors
- In the web UI, open Settings, **DeepSeek key** and choose **Check key and balance**
- Ensure your API key is correctly set in the `.env` file
- Check that the API key is valid and active
- Make sure there are no extra spaces or quotes around the key

### The AI responses are cut off
- The reply says so when it hit the length limit. Raise **Longest reply** in Settings, Replies, or empty it so that DeepSeek decides

### File uploads aren't working
- Ensure the file is a [supported type](web-ui-guide.md#supported-file-types)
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
Yes. Use the Python client API, or the implemented FastAPI endpoints documented in the [API Reference](api-reference.md).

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
| jsDelivr | Every page load of the web UI | Your browser's IP address and usual request headers (the Markdown, sanitizer and code-highlighting scripts) |
| Google Custom Search | When the web search tool runs (`SEARCH_API_KEY` set) | The search query |
| OpenWeatherMap | When the weather tool runs (`OPENWEATHERMAP_API_KEY` set) | The location asked about |
| Wolfram Alpha | When the Wolfram Alpha tool runs (`WOLFRAM_ALPHA_APP_ID` set) | The query |
| Your SMTP server | When the email tool sends (`EMAIL_DRY_RUN=false`) | The message and its recipients |

What the app keeps:

- **Chats**: as plain, unencrypted files in `SAVED_CHATS_DIR` (default `./saved_chats`, which git ignores), one per chat
  with its last 500 messages, until you delete them. Settings, Saved chats shows the folder, switches saving off, deletes them all, or deletes old
  ones by itself if you ask for that.
  Only a browser on the computer that runs the app that has shown [the access code](web-ui-guide.md#the-access-code) sees
  them. In an app served to others, `SAVE_CHATS=true` shows them to every visitor. With saving off, a chat is only in the server's memory, until New chat or a restart.
- **Uploaded files**: on disk in `UPLOAD_DIR` (default `./uploads`), deleted with their chat, or after `UPLOAD_RETENTION_DAYS` (default 30; `0` keeps them).
- **Settings**: keys saved in Settings go to `.env`; other settings to `config.json`. `local-access-code.txt` holds the code that
  shows a browser is on this computer.
- **Browser storage**: your prompts and display preferences stay in the browser's local storage until you clear it.
- **Tool results**: cached in the server's memory for 5 minutes (until a restart).
- **Logs**: the app does not log message text, and messages are sent in the request body, so they do not appear in
  the web server's access log either.

### Are my API keys protected?
Settings never shows a saved key and changes keys only [on the computer that runs the app](web-ui-guide.md#only-on-the-computer-that-runs-the-app). API keys are stored as plain text in the `.env` file, which should not be committed to version control. In production, use secure environment variable handling appropriate for your deployment platform.

# Web UI Guide

The DeepSeek Wrapper provides a modern, feature-rich chat interface for interacting with DeepSeek AI models.

## Interface Overview

<div align="center">
  <img src="images/ui-overview.png" alt="DeepSeek Chat main UI overview" width="600"/>
  <div style="font-size: 0.95em; color: #666; margin-top: 0.5em;"><i>Main chat interface layout, showing chat area, input, settings, file upload, and conversation history.</i></div>
</div>

The interface consists of several key components:
- **Chat Area**: The main area where conversations are displayed
- **Input Box**: Where you type your messages
- **Settings Button**: Access to customize your experience
- **File Upload**: Button to upload documents for context
- **Reset**: The icon next to Send starts a new conversation (the current one is discarded)
- **Export**: Downloads the conversation as Markdown (Alt+E)
- **Command Palette**: Press Ctrl+K to access quick actions

## Starting a New Chat

1. When you first open the application, you'll see an empty chat
2. Type your message in the input box at the bottom of the screen
3. Press Enter or click the send button to submit your message
4. The AI will respond in the chat area
5. While it answers, the Send button becomes **Stop** (or press Esc); the partial reply is kept
6. Hover the last reply for **Regenerate**, or your last message for **Edit & resend**

## Chat Features

### Markdown Support

The chat interface supports full Markdown formatting, including:
- **Bold**, *italic*, and ~~strikethrough~~ text
- Code blocks with syntax highlighting
- Lists and tables
- Links and images

### Code Handling

Code snippets use lazy-loaded syntax highlighting for faster initial loads. You can:
- Copy code blocks with a single click on the copy button
- See the language identified in the top-right of each code block
### Date Separators and Virtualized History

Long conversations are easier to scan with automatic date separators. For performance, the UI shows only the most recent portion of the conversation by default. Use the “Load older messages” button to reveal earlier messages. You can configure how many messages remain visible (30/50/100) in Settings → Appearance.

The model only receives as much of a long conversation as fits in `MAX_CONTEXT_TOKENS` (64,000 by default). When older messages had to be left out, the reply says so underneath, for example "The 12 oldest messages in this chat were not sent to the model". Start a new chat, or raise `MAX_CONTEXT_TOKENS`, to change that.

### Command Palette

Press Ctrl+K to open the command palette for quick actions such as toggling theme, opening Settings, exporting, or focusing the input.

### Accessibility and Motion Preferences

Under Settings → Appearance you can enable Reduced Motion to disable animations, and toggle timestamps or compact density. The “Thinking…” details panel disables animations when expanded.

### Streaming UX: Safe Thinking Indicator

To reduce flashing and improve readability while the model is generating a response, the UI now uses a non-flashing "Thinking…" indicator:

- A subtle progress bar communicates activity without strobing effects
- A "Show details" toggle lets you expand a collapsible panel to view the live, streaming content
- When expanded, all animations inside the details area are disabled to avoid visual flicker
- On completion, the details panel auto-expands once, the bar fills, and animations remain off

How to use:
1. Send a message as usual
2. While the model is thinking, click "Show details" to watch the response stream in real-time
3. Click "Hide details" to collapse the panel and keep the conversation compact

Accessibility notes:
- The previous blinking cursor and animated dots have been removed to minimize potential seizure risks
- The progress bar uses a gentle slide animation that is disabled when the details area is expanded
- The indicator and controls are keyboard- and screen-reader-friendly (progressbar, aria-expanded)

### Uploading Files

To provide context from a document:

1. Click the upload button next to the input field
2. Select a supported file (PDF, DOCX, or TXT)
3. Once uploaded, the content will be processed and included in your next message
4. You can reference the document in your query

<div align="center">
  <img src="images/file-upload.png" alt="File upload UI in DeepSeek Chat" width="600"/>
  <div style="font-size: 0.95em; color: #666; margin-top: 0.5em;"><i>File upload process and UI for providing document context.</i></div>
</div>

#### Supported File Types

Every upload can be up to 20 MB.

| File Type | Extensions | What the model receives |
|-----------|------------|-------------------------|
| PDF Documents | .pdf | The text of the pages (scanned PDFs without a text layer give no text, and you are told so) |
| Microsoft Word | .docx | The text of the paragraphs |
| Text and data | .txt, .md, .csv, .tsv, .json, .yaml, .yml, .log, .py, .ini, .toml, .sql | The text (UTF-8, UTF-16 or Windows-1252) |
| Older Word files | .doc | Stored, but no text is read; save as .docx or PDF |
| Images | .png, .jpg, .jpeg, .gif, .bmp, .webp | Shown in the chat; the model cannot read images, and the upload says so |

Only the first `UPLOAD_MAX_CHARS` characters of a file's text (20,000 by default) are sent to the model, with a note
when the file was longer.

#### Using Document Context

After uploading a document, you can reference it in your messages in various ways:

```
# Examples of document references
"Summarize the uploaded document."
"Extract the key points from the PDF I just shared."
"Answer questions based on the content in the document I uploaded."
"Using the uploaded resume, write a cover letter for a software engineer position."
```

The document content is automatically analyzed and included in the context for the AI model, making it accessible for the conversation without needing to copy and paste the text manually.

#### Where uploads are kept

- Files are stored on the server in `UPLOAD_DIR` and served back to the page
- They are deleted when you start a new conversation, or after `UPLOAD_RETENTION_DAYS` (30 by default)
- The extracted text is part of the conversation and is sent to DeepSeek with your messages

## Customizing Your Experience

### Profile Settings

1. Click the settings icon in the top right corner
2. In the modal, you can:
   - Choose an avatar (a letter or emoji)
   - Configure system prompts
   - Adjust UI preferences

<div align="center">
  <img src="images/settings-modal.png" alt="Settings modal in DeepSeek Chat" width="600"/>
  <div style="font-size: 0.95em; color: #666; margin-top: 0.5em;"><i>General settings modal for profile, avatar, and system prompt configuration.</i></div>
</div>

#### Settings → General and Appearance

| Setting | Description | Default |
|---------|-------------|---------|
| Avatar | A letter or emoji shown with your messages | first letter |
| System Prompt | Instructions sent with every message | empty (built-in assistant prompt) |
| Compact density | Smaller spacing | off |
| Show timestamps | Always show message times | off |
| Prefer reduced motion | Minimal animations | off |
| Visible messages in history | 30, 50 or 100 before "Load older messages" | 50 |
| Auto-scroll during streaming | Keep the newest text in view | on |

The theme (light or dark) is switched with the button in the header or Alt+T.

### System Prompts

1. Open Settings and enter your prompt in **System Prompt**
2. Save; the next message uses it

#### Saved prompts

Keep several prompts and switch between them from the **Prompt** menu in the top bar. **Default** uses the built-in assistant prompt; **Custom** appears when the current prompt is not one of the saved ones. Three examples (Code reviewer, Translator, Concise answers) are included and can be deleted.

To manage them, open Settings → General:

- **Save**: stores the text in System Prompt under the name you enter (an existing name is updated)
- **Load**: copies a saved prompt into System Prompt, to edit or to use after Save
- **Rename** and **Delete**: act on the prompt chosen in the list

Saved prompts are kept in this browser only.

#### Custom System Prompt Tips

For best results with custom system prompts:

- Be specific about the AI's role and expertise
- Describe the tone and style you prefer
- Specify any limitations or focus areas
- Keep prompts concise but descriptive
- Include examples of desired behavior when possible

Example custom system prompt:
```
You are a professional software developer with expertise in Python and JavaScript. 
Provide detailed, well-structured code examples with clear explanations. 
Focus on writing efficient, readable code following best practices. 
Include error handling in your examples when appropriate.
```

### Tool Configuration and API Keys

The DeepSeek Wrapper includes several AI tools that can be configured through the settings panel:

1. Click the settings icon in the top right corner
2. Switch to the "Tools" tab
3. Enter the settings for the tools you want; a tool is available to the model once its settings are filled in:
   - Web Search: API key and Search Engine ID
   - Weather: OpenWeatherMap API key
   - Wolfram Alpha: App ID
   - Email: SMTP server, port, username and password

<div align="center">
  <img src="images/tools-config.png" alt="Tools configuration tab in settings modal" width="600"/>
  <div style="font-size: 0.95em; color: #666; margin-top: 0.5em;"><i>Tools tab in the settings modal, with the settings fields for each tool.</i></div>
</div>

#### Available Tools

| Tool | Description | API Key Required |
|------|-------------|------------------|
| Web Search | Search the web for real-time information | Yes (SEARCH_API_KEY and SEARCH_ENGINE_ID) |
| Weather | Get current weather and forecasts | Yes (OPENWEATHERMAP_API_KEY) |
| Wolfram Alpha | Computations, math and factual data | Yes (WOLFRAM_ALPHA_APP_ID) |
| Email | Compose and send emails | Yes (SMTP credentials) |
| Calculator | Perform calculations | No |
| Date & Time | Get current date and time information | No |

#### API Key Management

When you enter API keys in the tools configuration panel:

1. The keys are saved securely in your local `.env` file
2. Tools are automatically registered with the appropriate API keys
3. The AI can immediately use the configured tools in your conversations

This approach provides several benefits:
- API keys are stored securely on your server, not in the browser
- Configuration is persistent across server restarts
- No need to manually edit configuration files

> **Note**: The API keys are stored in plaintext in your `.env` file. On Linux and macOS a `.env` created by Settings is readable by its owner only; on Windows that permission is not applied, so restrict access to the folder yourself. Keep the file out of version control (it is in `.gitignore`).

#### Using Tools in Conversations

Once tools are configured, you can use them in your conversations by asking questions that require their functionality:

- "What's the weather in Tokyo today?" (Weather tool)
- "Search the web for the latest AI research papers" (Web Search tool)
- "Help me draft an email to schedule a meeting" (Email tool)
- "What is the square root of 144?" (Calculator tool)
- "What's today's date?" (Date & Time tool)

The AI will automatically use the appropriate tool when needed to answer your questions.

#### Tool Status and Caching

<div align="center">
  <img src="images/tool-status-panel.png" alt="Tool status and caching panel in DeepSeek Wrapper UI" width="600"/>
  <div style="font-size: 0.95em; color: #666; margin-top: 0.5em;"><i>Enhanced tool status and caching panel, showing per-tool status, cache stats, and management controls.</i></div>
</div>

The DeepSeek Wrapper includes a comprehensive tool status monitoring system and caching mechanism. These features enhance performance and provide better visibility into the tool system:

1. **Tool Status Panel**: The Tools tab includes a status panel showing:
   - Ready, error, and unconfigured tool counts
   - Detailed status for each registered tool
   - API key validation status
   - Last usage information

2. **Caching System**: Tools use an intelligent caching system to improve performance:
   - Reduces redundant API calls for identical requests
   - Configurable cache time-to-live (TTL) settings
   - Cache hit/miss statistics for performance monitoring
   - Automatic cleanup of expired cache entries

The caching system provides several benefits:
- Faster response times for repeated queries
- Reduced API usage and associated costs
- Less network traffic and lower latency
- Protection against rate limiting on external APIs

##### Managing Tool Caches

You can manage the tool caching system directly from the UI:

1. **View Cache Statistics**: See cache size, hit ratios, and history for each tool
2. **Clear Individual Caches**: Each tool has a dedicated cache clear button
3. **Clear All Caches**: Use the "Clear Tool Caches" button to reset all caches at once
4. **Refresh Tool Status**: Update the status display to see the latest information

> **Note**: Clearing the cache doesn't impact tool functionality but may result in slightly slower responses until the cache is rebuilt with new requests.

##### Cache Settings

The caching system uses these default settings:

| Setting | Default Value | Description |
|---------|---------------|-------------|
| Cache Enabled | Yes | Whether caching is active for each tool |
| Time-to-Live (TTL) | 300 seconds | How long cached results remain valid |
| Cache Key | Request parameters | What determines a cache hit/miss |

These settings provide an optimal balance between performance and freshness of information for most use cases.

#### Model Selection

The Model tab in Settings lists the models the DeepSeek API offers (`GET /models`). Pick one and save; the header shows the active model, and the next reply uses it. If the API's list cannot be fetched, the tab shows the built-in list: `deepseek-flash` (default) and `deepseek-v4-pro`.

DeepSeek retired `deepseek-chat` and `deepseek-reasoner` on 2026-07-24. A saved choice of a retired model is replaced by `deepseek-flash`.

### Conversation Management

- **Starting a new conversation**: Click the reset icon next to Send, or choose "Reset Conversation" in the command palette
- **Saving a conversation**: Export it as Markdown (Alt+E); conversations are kept in the server's memory only, until you reset or the server restarts
- **Keeping a conversation to continue later**: choose "Export Conversation (JSON)" in the command palette (Ctrl+K). Later, click **Import** in the top bar and pick that file: it replaces the current conversation, which you can then continue. Uploaded files come back only if they are still on the server.

## Keyboard Shortcuts

| Shortcut | Action |
|----------|--------|
| `Enter` | Send your message |
| `Shift+Enter` | New line in the input |
| `Esc` | Stop the reply being generated, or close the upload area or command palette |
| `Ctrl+K` | Open the command palette |
| `Alt+T` | Switch between light and dark theme |
| `Alt+E` | Export the conversation as Markdown |
| `Alt+U` | Upload a file |
| `Alt+S` | Focus the message input |

## Mobile Usage

The interface is fully responsive and works on mobile devices:
- All features are accessible through touch-friendly controls 
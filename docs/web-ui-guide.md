# Web UI Guide

## What is on the page

![The chat page](images/ui-overview.png)

- **Header**: the current model (click it to change), the Prompt menu, Export, Import, Settings and the theme button
- **Attach File**: uploads a document for the model to read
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

Replies are rendered as Markdown:
- **Bold**, *italic*, and ~~strikethrough~~ text
- Code blocks with syntax highlighting
- Lists and tables
- Links (images on other sites are shown as links, so your browser never contacts them on its own)

### Code Handling

Each code block has a copy button and shows its language.

### Long conversations

Messages are grouped by day, and only the most recent ones are shown at first. Use the “Load older messages” button to reveal earlier messages. You can configure how many messages remain visible (30/50/100) in Settings → Appearance.

The model only receives as much of a long conversation as fits in `MAX_CONTEXT_TOKENS` (64,000 by default). When older messages had to be left out, the reply says so underneath, for example "The 12 oldest messages in this chat were not sent to the model". Start a new chat, or raise `MAX_CONTEXT_TOKENS`, to change that.

### Command Palette

Press Ctrl+K to open the command palette for quick actions such as toggling theme, opening Settings, exporting, or focusing the input.

### Accessibility and Motion Preferences

Under Settings → Appearance you can enable Reduced Motion to disable animations, and toggle timestamps or compact density.

### Watching the model think

While the model works, the reply shows "Thinking…", or the tool it is using. **Show details** opens its reasoning as it
arrives. When the reply is done the reasoning stays available under the same button. To have it open every time, turn
on "Expand thinking details by default" in Settings → Behavior.

### Uploading Files

To provide context from a document:

1. Click **Attach File** under the message box, or drop a file on the page
2. Pick a [supported file](#supported-file-types)
3. Ask about it: its text is sent with your next message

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

#### Where uploads are kept

- Files are stored on the server in `UPLOAD_DIR` and served back to the page
- They are deleted when you start a new conversation, or after `UPLOAD_RETENTION_DAYS` (30 by default)
- The extracted text is part of the conversation and is sent to DeepSeek with your messages

## Customizing Your Experience

### Profile Settings

1. Click the settings icon in the top right corner
2. In the modal, you can:
   - Configure system prompts
   - Adjust UI preferences

![Settings modal in DeepSeek Chat](images/settings-modal.png)

#### Settings and their defaults

| Setting | Description | Default |
|---------|-------------|---------|
| System Prompt | Instructions sent with every message | empty (built-in assistant prompt) |
| Compact density | Smaller spacing | off |
| Show timestamps | Always show message times | off |
| Prefer reduced motion | Minimal animations | off |
| Visible messages in history | 30, 50 or 100 before "Load older messages" | 50 |
| Auto-scroll during streaming (Behavior tab) | Keep the newest text in view | off |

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

Add the settings of the tools you want to `.env` and restart the app; `.env.example` lists them all. A tool is available
to the model once its settings are filled in. Settings → Tools shows which tools are ready. (Its fields for entering
keys are hidden by a known problem, so use `.env` for now.)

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

Keys live in the `.env` file on the machine running the app, never in the browser.

> **Note**: The API keys are stored in plaintext in your `.env` file. On Linux and macOS a `.env` created by Settings is readable by its owner only; on Windows that permission is not applied, so restrict access to the folder yourself. Keep the file out of version control (it is in `.gitignore`).

#### Using Tools in Conversations

Once tools are configured, you can use them in your conversations by asking questions that require their functionality:

- "What's the weather in Tokyo today?" (Weather tool)
- "Search the web for the latest AI research papers" (Web Search tool)
- "Help me draft an email to schedule a meeting" (Email tool)
- "What is the square root of 144?" (Calculator tool)
- "What's today's date?" (Date & Time tool)

The model decides when a tool is needed. The tools it used are listed under the reply.

#### Tool Status and Caching

The Tools tab shows which tools are ready, whether their keys were accepted, and when each was last used.

Results are cached in memory so that a repeated question does not call the service again. You can clear one tool's
cache or all of them; the next call then fetches a fresh result.

| Setting | Default Value | Description |
|---------|---------------|-------------|
| Cache Enabled | Yes | Whether caching is active for each tool |
| Time-to-Live (TTL) | 300 seconds | How long cached results remain valid |
| Cache Key | Request parameters | What determines a cache hit/miss |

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

Chatting works on a phone, but the Settings and theme buttons are off the edge of a narrow screen. Use a wider window to change settings.

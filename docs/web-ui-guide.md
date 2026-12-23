# Web UI Guide

## What is on the page

![The chat page](images/ui-overview.png)

- **Sidebar**: New chat, the questions in the open chat (click one to go to it), your saved chats, and Settings, the
  light and dark switch and More (export, import, all commands)
- **Message box**: Attach, the model, the system prompt for the next message, and Send

On a phone the sidebar is behind the button at the top left.

## Sending a message

1. Type in the message box and press Enter (Shift+Enter starts a new line)
2. While the reply arrives, Send becomes **Stop** (or press Esc); what was written so far is kept
3. Under the last reply is **Regenerate**; the pencil on your last message edits it

The page moves along with the reply until you scroll up. The round arrow button takes you back to the end.

If a reply fails, a red box says what happened and what to do, with a **Try again** button. If your message never reached
the app, it is put back in the message box.

## Saved chats

Your chats are saved on the computer that runs the app and listed in the sidebar, newest first. Click one to go on with it,
also after a restart. Each keeps its last 500 messages. To delete one, point at it and choose **Delete** (always visible on
a touch screen); files you attached to it are deleted too.

Settings, **Saved chats** shows the folder, deletes all chats at once, and switches saving off. While it is off, a new chat
is only kept in the server's memory, until you start another one or the app stops. Chats saved earlier stay until you
delete them.

**Delete old chats** there removes chats by themselves, 30 days, 90 days or a year after their last message. It is off
until you choose a time, and it first says how many chats that deletes right away.

The chat page opens only after the browser has shown [the access code](#the-access-code). The files themselves are not
encrypted: anyone who can read your files on this computer can read them. An app you serve to others, or run in a container,
has no saved chats unless `SAVE_CHATS=true` is set; see [Deployment](deployment.md#environment-variables).

## Chat features

### Markdown Support

Replies are rendered as Markdown:
- **Bold**, *italic*, and ~~strikethrough~~ text
- Code blocks with syntax highlighting
- Lists and tables
- Links (images on other sites are shown as links, so your browser never contacts them on its own)

### Code Handling

Each code block has a copy button and shows its language. Point at a message to copy it, or to see its time. Older replies show
their token count then, too. A long question, such as pasted code, is folded: **Show all** opens it.

### Long conversations

Messages are grouped by day, and only the most recent ones are shown at first. **Show older messages** at the top brings back the rest.

The model only receives as much of a long conversation as fits in `MAX_CONTEXT_TOKENS` (64,000 by default). When older messages had to be left out, the reply says so underneath, for example "The 12 oldest messages in this chat were not sent to the model". Start a new chat, or raise `MAX_CONTEXT_TOKENS`, to change that.

### Command Palette

Ctrl+K opens a searchable list of everything the page can do.

### Accessibility and Motion Preferences

The page follows your system's "reduce motion" setting. Settings, **Chat page** has compact spacing and times that are
always visible.

### Watching the model think

While the model works, the reply shows "Thinking", or the tool it is using. **Reasoning** opens what the model writes to
itself, as it arrives and afterwards. To have it open every time, turn on "Show reasoning opened" in Settings, Chat page.
How much the model thinks is set under Settings, Replies.

### Uploading Files

To provide context from a document:

1. Click the paperclip in the message box, drop a file on the page, or paste an image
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
- They are deleted with their chat, or after `UPLOAD_RETENTION_DAYS` (30 by default)
- The extracted text is part of the conversation and is sent to DeepSeek with your messages

## Customizing Your Experience

### Settings

Open Settings at the bottom of the sidebar. It takes the place of the chat; **Back to the chat**, Esc or the browser's Back
button returns to it. A reply that is being written goes on meanwhile.

![The Settings page](images/settings-page.png)

Changes are kept at once. The line at the bottom says what was saved and has **Undo** for the last change. The list on the
left shows what each part is set to, and **Find a setting** searches all of them.

| Setting | What it does | Default |
|---------|--------------|---------|
| Model | Used for every reply; shared by everyone who uses this app, like the next three | `deepseek-flash` |
| Reasoning | How long the model thinks before it answers: Off, Low, High or Max. More takes longer and costs more | High, as DeepSeek does by itself |
| Variety | DeepSeek's `temperature`: low for code and facts, high for ideas. It only counts while Reasoning is Off | 1.0 |
| Longest reply | Cuts longer replies off, in tokens (1 to 393,216). Empty: DeepSeek decides | empty |
| Prompts | See [Prompts](#prompts) | None |
| Colors | Automatic follows the light or dark setting of your computer. Alt+T switches too | Automatic |
| Compact spacing | Smaller gaps | off |
| Always show message times | Otherwise they appear when you point at a message | off |
| Show reasoning opened | Otherwise it is one click away | off |
| Follow new replies | The page scrolls along until you scroll up | on |
| DeepSeek key | See [The DeepSeek key](#the-deepseek-key) | |
| Tools | See [Tools and their keys](#tools-and-their-keys) | |
| Save chats, delete old chats | See [Saved chats](#saved-chats) | on, never |

**Reset settings**, under About, sets everything back. Your keys, prompts and chats stay.

Settings saved by an earlier version stay as they are, a reply limit included. Some choices are gone from the page: less
motion and the number of messages shown still count if you had changed them, until you reset. The letter beside your
messages and "Show only the final answer" no longer do anything.

### Prompts

A prompt gives the model a role, a tone or facts it should always know. Settings, **Prompts** lists yours. The marked one is
sent with every new message, and the list next to the message box offers the same ones. With **None**, the app only sends
its own short instruction.

**New prompt** adds one and uses it at once. **Edit** changes, renames or deletes one without using it. Three examples (Code
reviewer, Translator, Concise answers) are included. Prompts are kept in this browser only.

#### Tips

For best results:

- Be specific about the AI's role and expertise
- Describe the tone and style you prefer
- Specify any limitations or focus areas
- Keep prompts concise but descriptive
- Include examples of desired behavior when possible

Example:
```
You are a professional software developer with expertise in Python and JavaScript. 
Provide detailed, well-structured code examples with clear explanations. 
Focus on writing efficient, readable code following best practices. 
Include error handling in your examples when appropriate.
```

### The DeepSeek key

Settings, **DeepSeek key** says whether the key works. **Check key and balance** asks DeepSeek for your balance; this is not a
model call. **Replace the key** tests the new key first. If DeepSeek refuses it or cannot be reached, the old key stays.

The key is written to the file `.env` as plain text and is never shown on the page. If `DEEPSEEK_API_KEY` is set in the
environment of the app instead, that one is used, and it can only be changed there.

### The access code

The whole page, with your chats, their files and Settings, opens only for a browser that has shown the access code.
`DeepSeek Chat.cmd` and `deepseek-wrapper web --open` take care of that by themselves, so there is nothing to type. If you
open the page another way, it asks for the code, once in each browser until the app is restarted. The code is in the file
`local-access-code.txt`, in the folder the app was started in; `deepseek-wrapper web` prints where that is. Keep the file to
yourself. If you delete it, a new code is made and every browser is asked again.

After the code, the browser keeps a cookie that opens the chats until the app stops. Browsers send the cookies of this
computer to every program that serves pages on it, so open only local pages of programs you trust. The cookie cannot
change keys or passwords.

The code is needed because a request cannot prove where it comes from: a tunnel or proxy on this computer can look like a
local browser. One that says it is a proxy is refused, with or without the code.

An app that you serve to others through `ALLOWED_HOSTS`, or that runs in a container, does not ask for the code. See
[Deployment](deployment.md#who-can-open-the-app).

### Only on the computer that runs the app

Keys, passwords, real email and automatic deletion can only be changed in a browser on the computer that runs the app. From
another computer or phone, through a proxy, or when the app runs in a container, Settings shows only whether each tool is
set up. Set the values in `.env` or the environment there.

### Tools and their keys

In Settings, **Tools**, open a tool, enter its keys and choose **Save and test**. The keys are written to `.env`, and the tool
works from the next message. A test is one small request to the service: a search for Google, which counts toward the free
100 a day, or a sign-in to your mail server, which sends no mail. **Remove** takes the tool's keys out of `.env` again.

You can also write the keys into `.env` yourself and restart the app; `.env.example` lists them all.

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

Settings, **Tools** shows the state of each tool:

- **Not set up**: a key is missing
- **Not tested**: a key is saved, and nobody has tested it since the app started
- **Works** or **Refused**: what the service said when you last tested it
- **Not sending** (email): the model can write emails, and none leave your computer. Switch on **Send for real** to change
  that. Mail then goes to your own address, and to the addresses under **May also write to**; `@example.com` there allows
  everybody at that address.

Changing the mail server, port or user name needs the password again.

Results are kept in memory for a while, so that a repeated question does not call the service again.

| Setting | Default Value | Description |
|---------|---------------|-------------|
| Cache Enabled | Yes | Whether caching is active for each tool |
| Time-to-Live (TTL) | 300 seconds | How long cached results remain valid |
| Cache Key | Request parameters | What determines a cache hit/miss |

#### Model Selection

The list in the message box, and Settings, Replies, show the models the DeepSeek API offers (`GET /models`). The next reply uses the one you pick. If the API's list cannot be fetched, the built-in list is shown: `deepseek-flash` (default) and `deepseek-v4-pro`. If `DEEPSEEK_DEFAULT_MODEL` is set where the app is
started, it applies again after a restart, and Settings says so.

DeepSeek retired `deepseek-chat` and `deepseek-reasoner` on 2026-07-24. A saved choice of a retired model is replaced by `deepseek-flash`.

### Export and import

- The **...** menu at the bottom of the sidebar, **Export as Markdown** (Alt+E) saves the open chat to read or share
- The same menu, **Export as JSON** saves it so that **Import a JSON export** can bring it back, here or on another computer.
  Uploaded files come back only if they are still on the server.

## Keyboard Shortcuts

| Shortcut | Action |
|----------|--------|
| `Enter` | Send your message |
| `Shift+Enter` | New line in the input |
| `Esc` | Stop the reply being generated, or go back from Settings, or close the sidebar on a phone or the list of commands |
| `Ctrl+K` | All commands |
| `Alt+T` | Switch between light and dark theme |
| `Alt+E` | Export the chat as Markdown |
| `Alt+U` | Attach a file |
| `Alt+S` | Go to the message box |

# Changelog

All notable changes to this project are documented in this file.
The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project follows [Semantic Versioning](https://semver.org/).

## [Unreleased]

## [0.5.0] - 2026-12-22

### Changed

- The page, your chats and their files open only after the browser has shown the access code, which is in `local-access-code.txt` in the folder the app was started in. `DeepSeek Chat.cmd` and `deepseek-wrapper web --open` do that for you; opened another way, the page asks once in each browser until the app restarts. This covers sending messages and every API route except `GET /healthz`. Scripts that call the API of an app on their own computer need the code too; see the [API reference](docs/api-reference.md#the-access-code). An app served to others through `ALLOWED_HOSTS`, or in a container, does not ask.
- A proxy on the same computer needs its public name in `ALLOWED_HOSTS`.
- Docker: `docker-compose.yml` and the `docker run` command in the guide publish the port on this computer only. If other computers, or a proxy on another one, use yours, set `PUBLISH_ADDRESS=0.0.0.0` for Compose, and read [the warning](docs/deployment.md#sharing-it-on-your-network) first. A container you started with `docker run -p 8000:8000` stays open until you start it again with `-p 127.0.0.1:8000:8000`.
- `deepseek-wrapper web --open` opens `127.0.0.1`, not `localhost`. A browser keeps the look of the page, such as colors and text size, for each address, so set it once more if you had changed it there.
- Settings that change keys, passwords or email now only work in a browser on the computer that runs the app. In a container or behind a proxy, set them where the app is started. This includes `POST /save_api_keys` and `POST /api/deepseek-key`.
- Replies have no length limit of ours by default: DeepSeek decides. A limit you saved stays. The default of Variety (`temperature`) is 1.0, as at DeepSeek, not 0.7; it only counts while reasoning is off.
- Gone from Settings: Show only the final answer, the letter beside messages, how many messages are shown, less motion, refreshing the model list, and clearing tool results. Less motion and the number of messages still count if you had changed them.
- The email tool may always write to your own address, also when `EMAIL_ALLOWED_RECIPIENTS` names others.

### Features

- New Settings page in place of the dialog. Changes are kept at once and can be undone, the sidebar shows what each part is set to, and a search finds any setting. **Reset settings** puts everything back except keys, prompts and chats.
- Reasoning can be set to Off, Low, High or Max.
- Settings checks the DeepSeek key, shows the balance, and replaces the key. A new key is tested first, and the old one stays if it fails.
- Tools have **Save and test** and **Remove**, and say whether the service accepted the key.
- Real email can be switched on in Settings, along with who else the model may write to.
- Old chats can be deleted by themselves after 30 days, 90 days or a year. This is off, and says how many chats it deletes before you switch it on.
- All prompts are in one list, the same one as next to the message box.
- Colors can follow the light or dark setting of your computer.
- Saved chats: the chat page keeps your chats on this computer, lists them in the sidebar, and can reopen them after a restart. Delete one from the list, or all of them in Settings, where saving can also be switched off. Saving is on, but only for a browser that has shown the access code; `SAVE_CHATS`, `SAVED_CHATS_DIR` and `CHAT_RETENTION_DAYS` change that. (#75)
- New chat page: a sidebar lists the questions in the open chat and the saved chats, and the model and prompt are chosen next to the message box. On a phone the sidebar opens from a button.
- A failed reply says what happened and what to do, and has a Try again button. A message that never reached the app goes back into the message box.
- The page follows a new reply until you scroll up. This is now on by default.
- Two tabs can hold two different chats.
- A long question, such as pasted code, is folded to its first lines. **Show all** opens it.
- On a phone, the top bar shows which chat is open.
- New look for the chat page and Settings, in light and dark: questions head their answers, saved chats are grouped by day, a line in the sidebar shows which question you are reading, and an empty chat starts at the message box. The fonts are part of the app and load nothing from other sites.
- `DeepSeek Chat.cmd` starts the chat on Windows with a double-click and opens it in the browser.

### Security

- A code block in a reply or an imported chat could run a script in the page. Now it cannot, and the page refuses scripts that are not its own.
- No key is written to the log or shown in an error. Before, the last four characters of the DeepSeek key were logged, and a key with a space at its end appeared whole in the error.
- `GET /api/config` no longer shows a user name or password that is part of `DEEPSEEK_BASE_URL`.
- Other sites cannot show the chat page in a frame.
- Visitors who are not on the computer that runs the app no longer see the mail server, user name or search engine ID.
- Changing the mail server, port or user name in Settings needs the email password again. The saved password is only used for the account it was entered for.
- The email tool checks the mail server's certificate and name before it signs in, and never sends the password without encryption. If your server uses a certificate from a private authority, name its file in `SSL_CERT_FILE`.
- A tool setting that is set where the app is started, not in `.env`, can no longer be changed in Settings, because the old value would come back at the next start.
- The app's own page files are found by plain names only, and an imported chat shows a file only if you could open it before.

### Fixes

- Deleting a chat keeps files that another chat shows too.
- A password that ends in a backslash no longer damages the settings after it in `.env`.
- Compact spacing and always-visible times take effect, also after a reload.
- "Show older messages" no longer hides them again when a new message arrives.
- The page fits a phone: Settings, the theme button and long messages are no longer cut off.
- Esc closes Settings.
- The text no longer jumps when a reply finishes or while a chat loads.
- A question picked in the sidebar is the one marked there, also when several fit on the screen.
- The buttons on a question no longer cover its last words in a narrow window.
- The maximum reply length can be up to 393,216 tokens, which is DeepSeek's limit, not 32,768.
- Settings says so when `DEEPSEEK_DEFAULT_MODEL` will replace the chosen model after a restart.
- A tool is only said to work after its key has worked. Email says when it does not send.
- New chat always opens an empty chat. When clicked right after a reply, it could go on with the old one.

### Documentation

- README and docs rewritten in plain words and checked against the code.

### Internal

- `conversations/`, other `.env` variants, logs, coverage output and local tool folders are ignored by git and Docker.
- Faster start: PDF and Word support load with the first upload that needs them.

## [0.4.0] - 2026-12-13

### Breaking changes

- Tools with a per-minute rate limit (weather, web search, Wolfram Alpha) now return a failed result straight away when the limit is reached, saying how long to wait, instead of pausing the call for up to a minute. Callers that relied on the wait should retry after the time given. (4312a42)
- The weather tool returns a failed result when no OpenWeatherMap key is set or the key is rejected, instead of a successful result holding an error and "N/A" values. (#35)

### Features

- Terminal commands: `deepseek-wrapper ask` answers one prompt (piped text is included; `--json` and `--no-stream` available) and `deepseek-wrapper chat` is an interactive chat with `/reset` and `/exit`. (#149)
- Saved system prompts: a Prompt menu in the top bar switches between the default prompt and named prompts, managed in Settings. (#150)
- Import a conversation from a JSON export to continue it later; "Export Conversation (JSON)" is in the command palette. (#152)
- The web UI starts without `DEEPSEEK_API_KEY` and asks for the key on the page. (#134)
- `GET /healthz` (and `?deep=1` to check the DeepSeek API) for containers and load balancers; the Docker image has a `HEALTHCHECK`. (#151)
- A reply says when the oldest messages of a long chat were not sent to the model because of `MAX_CONTEXT_TOKENS`. (#148)
- Token usage shows prompt tokens served from DeepSeek's context cache. (#153)
- The Wolfram Alpha tool retries once after a timeout, a dropped connection or a server error. (4312a42)

### Fixes

- Settings opens again, including in browsers that kept an older copy of the page scripts: static files now load from versioned URLs. (#31)
- Saving Settings with an empty system prompt no longer stores a generic prompt in place of the server's default. (#107)
- The Model tab no longer says model selection is not functional. (8529a01)

### Documentation

- `LICENSE` now holds the complete Apache-2.0 text. (#20, #25)

### Internal

- The page scripts live in static files instead of the template, and page preferences are read through one table. (#107)
- The weather, web search and Wolfram Alpha tools share one retry loop. (#105)
- More tests for sync streaming errors, the tool cache, config files, exports, request and upload checks, and the calculator. (#143, #144, #145, #146)

## [0.3.0] - 2026-12-13

### Breaking changes

- The email tool sends real email only when `EMAIL_DRY_RUN` is `false`, `0`, `no` or `off`; unset, empty or unknown values are a dry run, also when the tool is used as a library. To send from library code, set `EMAIL_DRY_RUN=false`. (#88)
- Every client method defaults to `max_tokens=1024` (streaming and `generate_text` used 256). Pass `max_tokens=` to keep the old limit. (#120)
- `chat_completion` and `generate_text` raise `DeepSeekAPIError` for a response without choices instead of returning it. (#117)
- The email tool's `save_draft` action and the unused `user_name`/`user_avatar` parameters of `/chat/stream` are removed. (#120)
- Web search is registered only when both `SEARCH_API_KEY` and `SEARCH_ENGINE_ID` are set. (#85)
- Settings refuses values that contain `${`, and `.env` values are read literally (no `${VAR}` expansion). (51b6723)
- Minimum versions: `python-multipart` 0.0.31, `starlette` 1.3.1 (now listed in the `web` extra), `markdown` 3.8.1, `requests` 2.33.0. (9c36490)

### Features

- `deepseek-wrapper web [--host] [--port] [--open]` starts the web UI (also `python -m deepseek_wrapper web`). (#135)
- `chat_completion_full` / `async_chat_completion_full` return the reasoning, token usage and finish reason; `chat_completion_stream` streams synchronously. (#112)
- Replies show the tools they used and their token usage, and are marked when cut off by the length limit. (#109, #111, #92)
- Settings: temperature and maximum reply length; fields for the search engine ID, Wolfram Alpha App ID and SMTP port. (#110, #85)
- Uploads accept Markdown, CSV, JSON, YAML, logs and code files; image uploads say the model cannot read them. (#113)
- Export downloads the conversation from the server as Markdown or JSON, with reasoning, file names and dates. (#136)
- The model is told the reader's date and time zone. (#137)
- `MAX_CONTEXT_TOKENS` limits how much history is sent with each message. (#96)
- `SESSION_COOKIE_SECURE` and `SESSION_MAX_AGE` for HTTPS deployments. (#133)
- `Dockerfile`, `docker-compose.yml` and `Procfile`. (#99)
- `DeepSeekAPIError` and `DeepSeekAuthError` are exported from the package. (#68)

### Fixes

- The weather tool calls the API when a key is set, reports API errors as failures, uses the location's time zone and accepts postcodes with a country code. (#74, #76, #77, #78)
- Email to BCC recipients is delivered; port 465 uses implicit TLS. (#79, #120)
- A `config.json` that cannot be parsed is no longer overwritten, and writes are atomic. (#80)
- "Extract answer only" no longer cuts replies to fragments. (#81)
- Regenerate and Edit after an upload act on the typed message. (#82)
- Code-block Copy buttons work, and replies look the same before and after a reload. (#83, #106)
- A failed reply keeps its partial text and is not sent back to the model as an answer. (#87)
- Clear messages for timeouts, failed uploads, quota errors and failed Settings saves. (#91, #93, #118, #114)
- Tools passed as `tools=[...]` are run. (#86)
- Text uploads in UTF-16 or Windows-1252 are read correctly. (#90)
- Only files the app stored in `UPLOAD_DIR` are served or cleaned up. (#89)
- Message timestamps are ISO 8601 in UTC and shown in the reader's time zone. (#69)
- Other fixes: #66, #67, #70, #71, #73, #84, #100, #103, #115, #116, #119, #121, #122.

### Performance

- Chat history is rendered once per reply and off the event loop; uploads are parsed off the event loop, and long PDFs are read only as far as needed. (#94, #95)
- No fixed delay before a reply starts streaming. (#122)

### Security

- Security hardening: replies show images only when they were uploaded to the app, and other image addresses appear as links; rendered replies no longer carry element ids; the chat stream answers only the page's own stream requests; tool errors no longer include request details. (7a8ea59, 5140c0e, b48a3f5)

### Documentation

- README, API reference, web UI guide, deployment guide and FAQ corrected against the code. (#97, #98, #101, #123, #124, #125)

### Internal

- flake8 matches black and CI fails on unused imports; CI keeps every result on main; the browser job fails when the browser is missing; marked 18.4.1 and highlight.js 11.12.0. (#127, #128, #130)
- New tests for tool errors and key checks, stream cancellation and other gaps. (#102, #103, #126)

## [0.2.1] - 2026-12-11

### Fixes

- Chat replies show images only from the app itself; images from other sites appear as links. (5ae80c0)
- Long tool-call arguments and long replies are parsed in linear time. (cd823c9)
- Sending the same email twice sends it twice instead of returning a cached result. (#55, c9eb6f9)
- Starting a new chat or uploading a file while a reply streams is no longer undone when the reply finishes. (#54, a917413)
- The email limit resets each day, and `EMAIL_DRY_RUN` accepts `1`, `true`, `yes` and `on` in any case. (#59, f55bc79)
- Function-style tool calls pass numbers and true/false as values, not strings. (#56, bf443b4)
- Changing any email or search setting in Settings updates the running tool. (#57, a7c1f96)
- Saving keys in Settings keeps the comments and layout of `.env`. (#58, 7bc5d76)
- Settings shows the calculator and date/time tools as ready. (#64, a666021)

### Performance

- All HTTP clients share one TLS context, so the certificate bundle is loaded once. (#65, 9a9b575)

### Internal

- Browser smoke test in CI, and new tests for the tool cache, chat edge paths, web search and weather. (#45, #60, #61, #62, e95c964, e38da3d, cf3cbbe, 0a3d0a3)
- Client retry tests skip real backoff delays. (#63, 12dd31e)

## [0.2.0] - 2026-12-11

### Breaking changes

- Python 3.10 or newer is required. (18065e0)
- The default model is now `deepseek-flash`; `deepseek-v4-pro` is the other built-in choice. `deepseek-chat` and `deepseek-reasoner` are retired by DeepSeek and are replaced with the default, with a warning. The model list comes from the API when it is reachable. (5739482)
- The web UI's dependencies moved to an extra: from a clone, install with `pip install -e ".[web]"` (and `[files]` for PDF and Word uploads). The package is not published on PyPI. (06d734d)
- `config.json` is read from the working directory, or from `DEEPSEEK_CONFIG_FILE`, and is no longer created or rewritten on load. Settings follow one order: argument, environment variable, `config.json`, default. (10f64be)
- `.env` and uploads now live in the working directory instead of the installed package. Uploads can be moved with `UPLOAD_DIR`. (efcdbc9)
- The email tool sends only to addresses in `EMAIL_ALLOWED_RECIPIENTS`, which defaults to the account's own address. (de53166)
- Web search, Wolfram Alpha, email and date/time tools report failures as errors instead of returning simulated or empty results. (748dd7a, 0d5ae95)
- The `/completions` route has been removed. (9f067e5)

### Features

- Stop button to cancel a reply, and Regenerate and Edit & resend for the last message. (d237996, 8c52adb)
- Registered tools run from the streaming chat, and the Wolfram Alpha tool is turned on when configured. (37382d0, 236d40c)
- Reasoning models' thinking appears in the Thinking panel and is sent back with tool-calling turns. (e1027fa, eca2ca7)
- Truncated uploads are labeled, and the limit is set with `UPLOAD_MAX_CHARS`. (73e9762)
- New Chat deletes that conversation's uploads, and uploads older than `UPLOAD_RETENTION_DAYS` (default 30) are removed. (f124ab7)

### Fixes

- Chat history is kept on the server, so long conversations and streamed replies are no longer lost. (4fc1f47)
- The system prompt from Settings is sent with each message, and the header shows the model chosen there. (e02215b, d16fcc9)
- Prose such as "Python (a language)" is no longer mistaken for a tool call. (92a4240)
- Authentication errors are reported instead of retried; streams are retried only before any text is sent, including during tool calls. (dcd5557, 1c935b7, 97826ce)
- The date/time tool no longer returns cached times, and the system prompt names the time zone. (314c0e7, 074968b)
- Code highlighting loads again, and files from the CDN are pinned with integrity hashes. (cb68142)
- `.env` and email templates are read and written as UTF-8. (18065e0)
- Malformed JSON sent to the settings routes returns 400 instead of 500. (a31e1c3)
- `POST /chat` uses the same path as streaming, and "extract answer only" works with current models. (77246f7)
- The calculator works on Python 3.14; the chat page renders on current Starlette. (77071b6, 66ab66e)
- A plain install now includes all runtime dependencies, and templates and static files ship with the package. (06d734d, 25db6e4)

### Performance

- Blocking work runs off the event loop, and streamed replies render with less work per chunk. (dcd8412)

### Documentation

- The quickstart and settings docs match the code; the deployment guide lists the new upload and email settings. (a8d28d0)

### Internal

- PyPDF2 replaced with pypdf. (f7b6b2e)
- CI runs tests on Python 3.10 to 3.14 on Linux and Windows, and the actions are on current versions. (3901b13, 3cae7cb)
- Many new tests; conversation content is no longer printed or logged. (ad2ab84, 4f57dde, 86e9ce5)

## [0.1.1] - 2026-12-10

### Breaking changes

- The web UI now answers only to host names listed in the new `ALLOWED_HOSTS` setting (default `localhost,127.0.0.1`). If you serve it under another name, set `ALLOWED_HOSTS` to it. (8720c63)
- If `SESSION_SECRET_KEY` is not set, a random secret is generated each time the server starts, so chat sessions reset on restart. Set `SESSION_SECRET_KEY` to keep them. (8720c63)
- The `/test-weather` and `/api/test-weather` diagnostic routes have been removed. (8720c63)

### Security

- Uploads are stored under server-generated names inside the upload folder, and only text, PDF, Word and common image files up to 20 MB are accepted. Files that are not images are served as downloads. (2f3ac20, 1591952)
- The settings routes accept only JSON requests from the app's own pages, and only the settings the UI manages. (8720c63)
- Chat messages, file names and model output are rendered as inert HTML on the server and in the browser. The browser side uses DOMPurify. (1591952)
- Parsing of text tool calls now runs in linear time on long or malformed model output. (14b70ac)

### Documentation

- `docs/deployment.md` describes `ALLOWED_HOSTS`, the `SESSION_SECRET_KEY` default, and what to set before binding to `0.0.0.0`. (8720c63)

[0.5.0]: https://github.com/TMHSDigital/DeepSeek-Wrapper/releases/tag/v0.5.0
[0.4.0]: https://github.com/TMHSDigital/DeepSeek-Wrapper/releases/tag/v0.4.0
[0.3.0]: https://github.com/TMHSDigital/DeepSeek-Wrapper/releases/tag/v0.3.0
[0.2.1]: https://github.com/TMHSDigital/DeepSeek-Wrapper/releases/tag/v0.2.1
[0.2.0]: https://github.com/TMHSDigital/DeepSeek-Wrapper/releases/tag/v0.2.0
[0.1.1]: https://github.com/TMHSDigital/DeepSeek-Wrapper/releases/tag/v0.1.1

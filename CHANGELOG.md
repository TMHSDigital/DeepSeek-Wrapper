# Changelog

All notable changes to this project are documented in this file.
The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project follows [Semantic Versioning](https://semver.org/).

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

[0.1.1]: https://github.com/TMHSDigital/DeepSeek-Wrapper/releases/tag/v0.1.1

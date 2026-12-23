# Deployment Guide

This guide covers different options for deploying the DeepSeek Wrapper application in various environments.

## Local Deployment

### Running for Development

For local development, you can run the application with:

```bash
uvicorn deepseek_wrapper.web:app --reload
```

This will start the application with auto-reload enabled for development purposes.

### Running for Production

For a more production-ready local deployment:

```bash
uvicorn deepseek_wrapper.web:app --port 8000 --workers 1
```

This way only the same computer can reach it. Read the next part before you add `--host 0.0.0.0`, which opens it to your network.

Keep a single worker: chat histories, the selected model, tools set up in Settings and tool caches live in the server process, so with several workers each request could land on a process with different state.

### Who can open the app

The web UI has no login. It only answers requests whose `Host` header is listed in `ALLOWED_HOSTS` (default `localhost,127.0.0.1`), and it refuses state-changing requests sent from other sites. Before binding to `0.0.0.0`, set `ALLOWED_HOSTS` to the host names you serve it under, set a fixed `SESSION_SECRET_KEY`, and put it behind a reverse proxy that requires authentication.

| How the app is reached | What it asks for |
|------------------------|------------------|
| On its own computer, with only local names in `ALLOWED_HOSTS` (the default) | [The access code](web-ui-guide.md#the-access-code), for everything. A proxy that names itself is refused |
| Under another name in `ALLOWED_HOSTS` | Nothing: anyone who gets through can chat with your key |
| In a container, or from another computer when it listens on `0.0.0.0` | Nothing: anyone who gets through can chat with your key |

So behind a proxy on the same computer, set `ALLOWED_HOSTS` to the public name and let the proxy pass `Host` on (in nginx,
`proxy_set_header Host $host;`). In the last two cases there are no saved chats, unless `SAVE_CHATS=true` gives all of them to
every visitor, and keys cannot be changed in Settings.

## Docker Deployment

The repository includes a `Dockerfile` and a `docker-compose.yml`. The image runs one uvicorn worker as a
non-root user, with its working directory, `.env`, `config.json` and uploads in `/data`.

### Docker

```bash
docker build -t deepseek-wrapper .
docker run -d -p 127.0.0.1:8000:8000 -e DEEPSEEK_API_KEY=your_api_key_here \
  -v deepseek-data:/data --name deepseek-wrapper deepseek-wrapper
```

Then open http://localhost:8000. Keep the `127.0.0.1:` in front of the port: with `-p 8000:8000` the app is open to your
whole network (see [Sharing it on your network](#sharing-it-on-your-network)). `--env-file .env` also works for passing settings; keep comments in that file on
their own lines, because Docker does not strip inline comments.

### Docker Compose

```bash
DEEPSEEK_API_KEY=your_api_key_here docker compose up -d
```

Then open http://localhost:8000. Only this computer can reach it.

### Sharing it on your network

> **Warning:** In a container the app has no login and does not ask for the access code. Everybody who can reach the port can
> chat with your DeepSeek key, at your cost, and use the tools you set up. Only do this in a network where you trust
> everybody, or put a proxy with a login in front. Never forward the port to the internet.

With Compose, set `PUBLISH_ADDRESS`. It is the address of this computer the port is published on: `127.0.0.1` (this computer
only) unless you change it, `0.0.0.0` for the whole network. With `docker run`, write that address in front of the port
instead. Either way, the others open the app under this computer's address or name, so list that in `ALLOWED_HOSTS` too:

```bash
PUBLISH_ADDRESS=0.0.0.0 ALLOWED_HOSTS=localhost,192.168.1.20 docker compose up -d
```

A proxy on the same computer reaches the app without this. A proxy in another container reaches it through a Docker
network, also without this.

### Settings in a container

Settings cannot change keys, email or automatic deletion in a container, because the app cannot tell who is at its computer.
Pass them as environment variables.

When the container is reached under another host name than `localhost`, set `ALLOWED_HOSTS` to that name and set
a fixed `SESSION_SECRET_KEY` (both are passed through by `docker-compose.yml`).

## Cloud Deployment

Every platform needs the same three things: install the package with `pip install ".[web,files]"`, start
`uvicorn deepseek_wrapper.web:app --host 0.0.0.0 --port <port> --workers 1`, and set `DEEPSEEK_API_KEY`,
`ALLOWED_HOSTS` (the app's public host name) and `SESSION_SECRET_KEY`. The app has no login, so put it behind
authentication (see Production Deployment above).

### Heroku

The repository's `Procfile` starts the web process on Heroku's `$PORT`, and `requirements.txt` installs the package.

```bash
heroku create deepseek-wrapper
heroku config:set DEEPSEEK_API_KEY=your_api_key_here ALLOWED_HOSTS=deepseek-wrapper.herokuapp.com SESSION_SECRET_KEY=$(python -c "import secrets; print(secrets.token_hex(32))")
git push heroku main
```

Heroku's file system is temporary: settings saved from the UI and uploads are lost when the dyno restarts, so set
all settings as config vars.

### Other platforms (AWS Elastic Beanstalk, Azure App Service, ...)

Deploy the Docker image (both services run containers), or use the platform's Python runtime with the startup
command above. Elastic Beanstalk's Python platform otherwise looks for a WSGI `application`, and this is an ASGI
app, so it needs the startup command (for example in a `Procfile`). On Azure App Service, set it with
`az webapp config set --startup-file "uvicorn deepseek_wrapper.web:app --host 0.0.0.0 --port 8000 --workers 1"`.

## Environment Variables

The following environment variables can be configured for deployment.
For the DeepSeek settings, an environment variable overrides the settings file, which overrides the built-in default. The settings file is only written when you change a setting in the UI (for example the model); copy `config.example.json` to `config.json` to start from a template.

| Variable | Description | Default |
|----------|-------------|---------|
| `DEEPSEEK_API_KEY` | Your DeepSeek API key (required) | None |
| `DEEPSEEK_BASE_URL` | API base URL | https://api.deepseek.com/v1 |
| `DEEPSEEK_DEFAULT_MODEL` | Default model ID (retired names such as `deepseek-chat` are replaced by the default) | deepseek-flash |
| `DEEPSEEK_CONFIG_FILE` | Path of the settings file the app reads and writes | `config.json` in the working directory |
| `SESSION_SECRET_KEY` | Secret that signs the session cookie | Random per process (sessions reset on restart) |
| `ALLOWED_HOSTS` | Comma-separated host names the web UI answers to | localhost,127.0.0.1 |
| `SESSION_COOKIE_SECURE` | Set to `true` when the app is served over HTTPS, so the session cookie is never sent over plain HTTP | false |
| `SESSION_MAX_AGE` | How long the session cookie (and with it a chat that is not saved) lasts, in seconds | 1209600 (14 days) |
| `PUBLISH_ADDRESS` | Docker Compose only: the address of this computer the port is published on. `0.0.0.0` opens the app to your whole network; read [the warning](#sharing-it-on-your-network) first | 127.0.0.1 |
| `LOG_LEVEL` | Log level for the app (`DEBUG` adds metadata only, never message content) | INFO |
| `UPLOAD_DIR` | Directory where uploaded files are stored. Use a folder for uploads only: the app serves and deletes only the files it stored there | `uploads` in the working directory |
| `UPLOAD_RETENTION_DAYS` | Uploaded files older than this many days are deleted; `0` keeps them. Deleting a chat also deletes its uploads | 30 |
| `SAVE_CHATS` | Keep chats as files. Unset: the switch in Settings decides, and only a browser that has shown the access code can use saved chats. `true`: always save. In an app served to others or in a container, every visitor's chats are saved **and every visitor can read and delete all of them**. `false`: never | unset |
| `SAVED_CHATS_DIR` | Folder for the saved chats (plain, unencrypted files) | `saved_chats` in the working directory |
| `CHAT_RETENTION_DAYS` | Saved chats unchanged for this many days are deleted; `0` keeps them. Unset: the choice in Settings, which is Never at first | unset |
| `MAX_CONTEXT_TOKENS` | Rough token budget for the history sent with each message; the oldest messages are left out beyond it, and the reply says how many | 64000 |
| `UPLOAD_MAX_CHARS` | Most characters of an uploaded file's text sent to the model; longer files are cut and labeled as truncated | 20000 |
| `SEARCH_API_KEY` | API key for Web Search tool |  |
| `SEARCH_ENGINE_ID` | Search engine ID for the Web Search tool |  |
| `OPENWEATHERMAP_API_KEY` | API key for Weather tool |  |
| `EMAIL_SMTP_SERVER` | SMTP server for Email tool | smtp.gmail.com |
| `EMAIL_SMTP_PORT` | SMTP port | 587 |
| `EMAIL_USERNAME` | SMTP username |  |
| `EMAIL_PASSWORD` | SMTP password |  |
| `EMAIL_ALLOWED_RECIPIENTS` | Comma-separated addresses or `@domain` entries the email tool may send to, besides the account's own address |  |
| `EMAIL_DRY_RUN` | Log emails instead of sending them; only `false`, `0`, `no` or `off` sends real email | true |
| `EMAIL_TEMPLATE_DIR` | Email templates directory | ./email_templates |
| `WOLFRAM_ALPHA_APP_ID` | App ID for Wolfram Alpha tool |  |

## Scaling Considerations

For high-traffic deployments, consider:

1. Using a reverse proxy like Nginx in front of the application
2. Implementing Redis for session storage
3. Moving unsaved chats and settings out of process memory first, then deploying multiple workers or instances
4. Setting up a load balancer for horizontal scaling

## Security Recommendations

The page only runs its own scripts and three libraries from jsDelivr, and other sites cannot show it in a frame.

1. Always use HTTPS in production
2. Set up proper authentication if exposing to public internet
3. Keep your API key secure and use environment variables
4. Regularly update dependencies
5. Consider using a WAF (Web Application Firewall)

## Monitoring

`GET /healthz` answers `200` with `{"status": "ok", "version": ..., "api_key_set": ...}` as long as the app is up; it
reads no session and makes no API call, so it suits liveness probes. `GET /healthz?deep=1` also checks that the
DeepSeek API accepts the key (cached for 30 seconds) and answers `503` when it does not, for readiness probes or
alerts. The Docker image runs `/healthz` as its `HEALTHCHECK`, sending the first `ALLOWED_HOSTS` name as `Host`.

For production deployments, also set up monitoring of:

1. Application logs
2. Server metrics (CPU, memory, disk usage)
3. Request/response times
4. Error rates

Popular monitoring tools include Prometheus, Grafana, or cloud provider monitoring services.

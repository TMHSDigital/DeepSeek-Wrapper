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
uvicorn deepseek_wrapper.web:app --host 0.0.0.0 --port 8000 --workers 1
```

Keep a single worker: chat histories, the selected model, tools registered from the Settings panel and tool caches live in the server process, so with several workers each request could land on a process with different state.

The web UI has no login. It only answers requests whose `Host` header is listed in `ALLOWED_HOSTS` (default `localhost,127.0.0.1`), and it refuses state-changing requests sent from other sites. Before binding to `0.0.0.0`, set `ALLOWED_HOSTS` to the host names you serve it under, set a fixed `SESSION_SECRET_KEY`, and put it behind a reverse proxy that requires authentication.

## Docker Deployment

### Building the Docker Image

1. Ensure Docker is installed on your system
2. Build the image:
   ```bash
   docker build -t deepseek-wrapper .
   ```

### Running with Docker

```bash
docker run -d -p 8000:8000 --env-file .env --name deepseek-wrapper deepseek-wrapper
```

This will:
- Run the container in detached mode (`-d`)
- Map port 8000 from the container to your host
- Use your local `.env` file for environment variables
- Name the container "deepseek-wrapper"

### Docker Compose

For easier management, you can use Docker Compose:

```yaml
# docker-compose.yml
version: '3'
services:
  deepseek-wrapper:
    build: .
    ports:
      - "8000:8000"
    environment:
      - DEEPSEEK_API_KEY=${DEEPSEEK_API_KEY}
    volumes:
      - ./uploads:/app/uploads
    restart: unless-stopped
```

Run with:
```bash
docker-compose up -d
```

## Cloud Deployment

### Deploying to Heroku

1. Install the Heroku CLI and login
2. Initialize a Git repository if not already done:
   ```bash
   git init
   git add .
   git commit -m "Initial commit"
   ```
3. Create a Heroku app and deploy:
   ```bash
   heroku create deepseek-wrapper
   heroku config:set DEEPSEEK_API_KEY=your_api_key_here
   git push heroku main
   ```

### Deploying to AWS Elastic Beanstalk

1. Install the EB CLI and initialize your project:
   ```bash
   pip install awsebcli
   eb init
   ```
2. Create and deploy to an environment:
   ```bash
   eb create deepseek-wrapper-env
   ```
3. Set environment variables:
   ```bash
   eb setenv DEEPSEEK_API_KEY=your_api_key_here
   ```

### Deploying to Azure App Service

1. Install the Azure CLI and login:
   ```bash
   az login
   ```
2. Create an App Service and deploy:
   ```bash
   az webapp up --name deepseek-wrapper --resource-group your-resource-group --runtime "PYTHON:3.12"
   ```
3. Set environment variables:
   ```bash
   az webapp config appsettings set --name deepseek-wrapper --resource-group your-resource-group --settings DEEPSEEK_API_KEY=your_api_key_here
   ```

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
| `LOG_LEVEL` | Log level for the app (`DEBUG` adds metadata only, never message content) | INFO |
| `UPLOAD_DIR` | Directory where uploaded files are stored. Use a folder for uploads only: the app serves and deletes only the files it stored there | `uploads` in the working directory |
| `UPLOAD_RETENTION_DAYS` | Uploaded files older than this many days are deleted; `0` keeps them. New Chat also deletes that conversation's uploads | 30 |
| `MAX_CONTEXT_TOKENS` | Rough token budget for the history sent with each message; the oldest messages are left out beyond it | 64000 |
| `UPLOAD_MAX_CHARS` | Most characters of an uploaded file's text sent to the model; longer files are cut and labeled as truncated | 20000 |
| `SEARCH_API_KEY` | API key for Web Search tool |  |
| `SEARCH_ENGINE_ID` | Search engine ID for the Web Search tool |  |
| `OPENWEATHERMAP_API_KEY` | API key for Weather tool |  |
| `EMAIL_SMTP_SERVER` | SMTP server for Email tool | smtp.gmail.com |
| `EMAIL_SMTP_PORT` | SMTP port | 587 |
| `EMAIL_USERNAME` | SMTP username |  |
| `EMAIL_PASSWORD` | SMTP password |  |
| `EMAIL_ALLOWED_RECIPIENTS` | Comma-separated addresses or `@domain` entries the email tool may send to | The account's own address |
| `EMAIL_DRY_RUN` | Log emails instead of sending them; only `false`, `0`, `no` or `off` sends real email | true |
| `EMAIL_TEMPLATE_DIR` | Email templates directory | ./email_templates |
| `WOLFRAM_ALPHA_APP_ID` | App ID for Wolfram Alpha tool |  |

## Scaling Considerations

For high-traffic deployments, consider:

1. Using a reverse proxy like Nginx in front of the application
2. Implementing Redis for session storage
3. Moving chat history and settings out of process memory first, then deploying multiple workers or instances
4. Setting up a load balancer for horizontal scaling

## Security Recommendations

1. Always use HTTPS in production
2. Set up proper authentication if exposing to public internet
3. Keep your API key secure and use environment variables
4. Regularly update dependencies
5. Consider using a WAF (Web Application Firewall)

## Monitoring

For production deployments, set up monitoring:

1. Application logs
2. Server metrics (CPU, memory, disk usage)
3. Request/response times
4. Error rates

Popular monitoring tools include Prometheus, Grafana, or cloud provider monitoring services. 
# Getting Started

You need:

- Python 3.10 or newer
- A DeepSeek API key, from [platform.deepseek.com](https://platform.deepseek.com)
- Git, or a downloaded copy of the source

## Installation

**1. Clone the repository or download the source code**

```bash
git clone https://github.com/TMHSDigital/DeepSeek-Wrapper.git
cd DeepSeek-Wrapper
```

**2. Create a virtual environment (recommended)**

```bash
# On Windows
python -m venv .venv
.\.venv\Scripts\activate

# On macOS/Linux
python -m venv .venv
source .venv/bin/activate
```

**3. Install the required dependencies**

```bash
pip install -r requirements.txt
```

This installs the package itself in editable mode, with the web UI, PDF/Word extraction and development extras.

**4. Set up environment variables**

- Copy the `.env.example` file to `.env`, or create a new `.env` file
- Open the `.env` file and add your DeepSeek API key:

```
DEEPSEEK_API_KEY=your_api_key_here
```

Windows PowerShell quickstart to create `.env`:

```powershell
"DEEPSEEK_API_KEY=sk-your-key" | Out-File -FilePath .env -Encoding ascii
```

## Running the chat page

On Windows, double-click `DeepSeek Chat.cmd` in the project folder. It opens the chat if it already runs, picks another
port if 8000 is taken, and stops the chat when you close its window.

Anywhere, from a terminal:

```bash
deepseek-wrapper web --open
```

This opens [http://127.0.0.1:8000](http://127.0.0.1:8000). Send a message; the reply should start within a few seconds.
If no key is set, the page asks for one, tests it and saves it to `.env`.

While changing the code, use `uvicorn deepseek_wrapper.web:app --reload`. Each reload drops chats that are not saved.

## If something does not work

- **"No DeepSeek API key is set"**: the app reads `.env` from the folder you start it in, or the nearest one above it.
- **`deepseek-wrapper` is not found**: activate the virtual environment first, or run `python -m deepseek_wrapper web`.
- **Port 8000 is in use**: add `--port 8001`.

More in the [FAQ](faq.md).

## Next

- [Web UI Guide](web-ui-guide.md)
- [API Reference](api-reference.md)

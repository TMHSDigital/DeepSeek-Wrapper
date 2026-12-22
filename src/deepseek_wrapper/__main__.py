"""Command line (``deepseek-wrapper`` or ``python -m deepseek_wrapper``).

``web`` starts the web UI; ``ask`` answers one prompt; ``chat`` is an interactive chat in the terminal.
"""
import argparse
import ipaddress
import os
import sys
import threading
import webbrowser

from .cli_chat import add_model_options, run_ask, run_chat


def build_parser():
    parser = argparse.ArgumentParser(prog="deepseek-wrapper", description="DeepSeek Wrapper")
    commands = parser.add_subparsers(dest="command", required=True)
    web = commands.add_parser("web", help="start the chat web UI")
    web.add_argument("--host", default="127.0.0.1", help="address to listen on (default: 127.0.0.1)")
    web.add_argument("--port", type=int, default=8000, help="port to listen on (default: 8000)")
    web.add_argument("--open", action="store_true", help="open the chat in the default browser")

    ask = commands.add_parser("ask", help="answer one prompt (text piped to stdin is included)",
                              description="Answer one prompt. Text piped to stdin is sent before the prompt.")
    ask.add_argument("prompt", nargs="?", help="the question or instruction")
    add_model_options(ask)
    ask.add_argument("--no-stream", action="store_true", help="print the reply when it is complete")
    ask.add_argument("--json", action="store_true",
                     help="print content, reasoning, usage and finish_reason as one JSON object")

    chat = commands.add_parser("chat", help="chat interactively in the terminal")
    add_model_options(chat)
    return parser


def browser_host(host):
    """The host to open in the browser: localhost for a loopback or any-address bind."""
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return host
    return "localhost" if address.is_loopback or address.is_unspecified else host


def open_page(url, port):
    """Open the chat, with a ticket that tells it the page is on this computer."""
    try:
        from .local_access import LocalAccess, page_address
        url = page_address(url, LocalAccess().ticket(os.getcwd(), port))
    except Exception:  # the page opens anyway, and Settings asks for the code
        pass
    webbrowser.open(url)


def run_web(host, port, open_browser):
    try:
        import uvicorn
    except ImportError:
        sys.exit('The web UI needs its extra: pip install "deepseek-wrapper[web]" (or -e ".[web]" from a clone)')
    if open_browser:
        url = f"http://{browser_host(host)}:{port}/"
        threading.Timer(1.5, open_page, args=(url, port)).start()
    # One worker: chat histories and settings live in the server process.
    uvicorn.run("deepseek_wrapper.web:app", host=host, port=port, workers=1)


def main(argv=None):
    args = build_parser().parse_args(argv)
    if args.command == "web":
        run_web(args.host, args.port, args.open)
    elif args.command == "ask":
        sys.exit(run_ask(args))
    elif args.command == "chat":
        sys.exit(run_chat(args))


if __name__ == "__main__":
    main()

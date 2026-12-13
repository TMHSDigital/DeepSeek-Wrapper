"""Command line: ``deepseek-wrapper web`` (or ``python -m deepseek_wrapper web``) starts the web UI."""
import argparse
import ipaddress
import sys
import threading
import webbrowser


def build_parser():
    parser = argparse.ArgumentParser(prog="deepseek-wrapper", description="DeepSeek Wrapper")
    commands = parser.add_subparsers(dest="command", required=True)
    web = commands.add_parser("web", help="start the chat web UI")
    web.add_argument("--host", default="127.0.0.1", help="address to listen on (default: 127.0.0.1)")
    web.add_argument("--port", type=int, default=8000, help="port to listen on (default: 8000)")
    web.add_argument("--open", action="store_true", help="open the chat in the default browser")
    return parser


def browser_host(host):
    """The host to open in the browser: localhost for a loopback or any-address bind."""
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        return host
    return "localhost" if address.is_loopback or address.is_unspecified else host


def run_web(host, port, open_browser):
    try:
        import uvicorn
    except ImportError:
        sys.exit('The web UI needs its extra: pip install "deepseek-wrapper[web]" (or -e ".[web]" from a clone)')
    if open_browser:
        url = f"http://{browser_host(host)}:{port}/"
        threading.Timer(1.5, webbrowser.open, args=(url,)).start()
    # One worker: chat histories and settings live in the server process.
    uvicorn.run("deepseek_wrapper.web:app", host=host, port=port, workers=1)


def main(argv=None):
    args = build_parser().parse_args(argv)
    if args.command == "web":
        run_web(args.host, args.port, args.open)


if __name__ == "__main__":
    main()

"""Terminal commands: ``deepseek-wrapper ask`` and ``deepseek-wrapper chat`` (#149).

Both use the library's sync streaming. Reply text goes to stdout and
reasoning to stderr, so ``ask`` output can be piped or redirected cleanly.
"""
import json
import sys
from typing import Any, Callable, Dict, List, Optional, TextIO

from .config import MissingAPIKeyError
from .errors import DeepSeekAPIError, DeepSeekAuthError

EXIT_ERROR = 1
EXIT_USAGE = 2
EXIT_AUTH = 3

CHAT_HELP = "Type a message and press Enter. /reset starts over, /exit (or Ctrl+D) quits, Ctrl+C stops a reply."


def add_model_options(parser):
    parser.add_argument("--model", help="model to use (default: the configured default model)")
    parser.add_argument("--system", help="system prompt")
    parser.add_argument("--max-tokens", type=int, help="maximum reply length in tokens")
    parser.add_argument("--temperature", type=float, help="sampling temperature, 0 to 2")
    parser.add_argument("--no-reasoning", action="store_true",
                        help="do not print the model's reasoning (printed to stderr by default)")


def request_options(args) -> Dict[str, Any]:
    options = {}
    if args.model:
        options["model"] = args.model
    if args.max_tokens is not None:
        options["max_tokens"] = args.max_tokens
    if args.temperature is not None:
        options["temperature"] = args.temperature
    return options


def _default_client():
    from .client import DeepSeekClient
    return DeepSeekClient()


def _fail(stderr: TextIO, error: Exception) -> int:
    """Print one readable line for an error and return its exit code."""
    if isinstance(error, MissingAPIKeyError):
        stderr.write("error: no DeepSeek API key. Set DEEPSEEK_API_KEY (or add it to .env).\n")
        return EXIT_AUTH
    if isinstance(error, DeepSeekAuthError):
        stderr.write("error: the DeepSeek API refused the API key. Check DEEPSEEK_API_KEY.\n")
        return EXIT_AUTH
    message = str(error) or type(error).__name__
    stderr.write(f"error: {message.splitlines()[0]}\n")
    return EXIT_ERROR


def _stream_reply(client, messages, options, show_reasoning, stdout, stderr):
    """Stream one reply. Return (text, stopped); Ctrl+C stops the reply and keeps the text so far."""
    parts = []
    in_reasoning = False
    stopped = False
    stream = client.chat_completion_stream(messages, **options)
    try:
        for event in stream:
            if event["type"] == "reasoning" and show_reasoning:
                if not in_reasoning:
                    stderr.write("[reasoning]\n")
                    in_reasoning = True
                stderr.write(event["text"])
                stderr.flush()
            elif event["type"] == "content":
                if in_reasoning:
                    stderr.write("\n[answer]\n")
                    stderr.flush()
                    in_reasoning = False
                parts.append(event["text"])
                stdout.write(event["text"])
                stdout.flush()
    except KeyboardInterrupt:
        stopped = True
    finally:
        close = getattr(stream, "close", None)
        if close:
            close()
        if parts and not parts[-1].endswith("\n"):
            stdout.write("\n")
            stdout.flush()
        if stopped:
            stderr.write("[stopped]\n")
    return "".join(parts), stopped


def run_ask(args, stdin: TextIO = None, stdout: TextIO = None, stderr: TextIO = None,
            make_client: Callable[[], Any] = _default_client) -> int:
    stdin, stdout, stderr = stdin or sys.stdin, stdout or sys.stdout, stderr or sys.stderr
    piped = "" if stdin.isatty() else stdin.read()
    prompt = "\n\n".join(part for part in (piped.strip(), (args.prompt or "").strip()) if part)
    if not prompt:
        stderr.write("error: give a prompt, or pipe text in (for example: git diff | deepseek-wrapper ask \"review\")\n")
        return EXIT_USAGE
    messages: List[Dict[str, str]] = []
    if args.system:
        messages.append({"role": "system", "content": args.system})
    messages.append({"role": "user", "content": prompt})
    options = request_options(args)
    try:
        client = make_client()
        if args.json:
            result = client.chat_completion_full(messages, **options)
            stdout.write(json.dumps({"content": result.content, "reasoning": result.reasoning,
                                     "usage": result.usage, "finish_reason": result.finish_reason},
                                    ensure_ascii=False) + "\n")
        elif args.no_stream:
            result = client.chat_completion_full(messages, **options)
            if result.reasoning and not args.no_reasoning:
                stderr.write(f"[reasoning]\n{result.reasoning}\n[answer]\n")
            stdout.write(result.content + ("" if result.content.endswith("\n") else "\n"))
        else:
            _, stopped = _stream_reply(client, messages, options, not args.no_reasoning, stdout, stderr)
            if stopped:
                return 130
    except KeyboardInterrupt:
        stderr.write("[stopped]\n")
        return 130
    except (MissingAPIKeyError, DeepSeekAPIError) as e:
        return _fail(stderr, e)
    return 0


def run_chat(args, stdin: TextIO = None, stdout: TextIO = None, stderr: TextIO = None,
             make_client: Callable[[], Any] = _default_client) -> int:
    stdin, stdout, stderr = stdin or sys.stdin, stdout or sys.stdout, stderr or sys.stderr
    try:
        client = make_client()
    except MissingAPIKeyError as e:
        return _fail(stderr, e)
    options = request_options(args)
    system: Optional[Dict[str, str]] = {"role": "system", "content": args.system} if args.system else None
    history: List[Dict[str, str]] = []
    stderr.write(CHAT_HELP + "\n")
    while True:
        stdout.write("> ")
        stdout.flush()
        try:
            line = stdin.readline()
        except KeyboardInterrupt:
            stdout.write("\n")
            continue
        if not line:  # end of input (Ctrl+D, or Ctrl+Z then Enter on Windows)
            stdout.write("\n")
            return 0
        text = line.strip()
        if not text:
            continue
        if text in ("/exit", "/quit"):
            return 0
        if text == "/reset":
            history = []
            stderr.write("Started a new conversation.\n")
            continue
        if text == "/help":
            stderr.write(CHAT_HELP + "\n")
            continue
        history.append({"role": "user", "content": text})
        messages = ([system] if system else []) + history
        try:
            reply, _ = _stream_reply(client, messages, options, not args.no_reasoning, stdout, stderr)
        except DeepSeekAuthError as e:
            return _fail(stderr, e)
        except DeepSeekAPIError as e:
            _fail(stderr, e)
            history.pop()  # let the user send it again
            continue
        if reply:
            # A reply stopped with Ctrl+C keeps the text that arrived, as in the web UI.
            history.append({"role": "assistant", "content": reply})
        else:
            history.pop()  # nothing arrived: drop the unanswered turn

"""#149: `deepseek-wrapper ask` and `deepseek-wrapper chat`, with a fake client (no network)."""
import io
import json

import pytest

from deepseek_wrapper import __main__ as cli
from deepseek_wrapper.cli_chat import run_ask, run_chat
from deepseek_wrapper.client import ChatResult
from deepseek_wrapper.config import MissingAPIKeyError
from deepseek_wrapper.errors import DeepSeekAPIError, DeepSeekAuthError


class FakeStdin(io.StringIO):
    def __init__(self, text="", tty=False):
        super().__init__(text)
        self.tty = tty

    def isatty(self):
        return self.tty


class FakeClient:
    def __init__(self, replies=None, reasoning=None, error=None, interrupt_after=None):
        self.replies = list(replies or ["Hello there"])
        self.reasoning = reasoning
        self.error = error
        self.interrupt_after = interrupt_after
        self.calls = []

    def chat_completion_stream(self, messages, **options):
        self.calls.append(([dict(m) for m in messages], options))
        if self.error:
            raise self.error
        reply = self.replies.pop(0)
        if self.reasoning:
            yield {"type": "reasoning", "text": self.reasoning}
        for i, word in enumerate(reply.split(" ")):
            if self.interrupt_after is not None and i == self.interrupt_after:
                raise KeyboardInterrupt
            yield {"type": "content", "text": word if i == 0 else " " + word}
        yield {"type": "finish", "reason": "stop"}

    def chat_completion_full(self, messages, **options):
        self.calls.append(([dict(m) for m in messages], options))
        if self.error:
            raise self.error
        return ChatResult(content=self.replies.pop(0), reasoning=self.reasoning,
                          usage={"prompt_tokens": 3, "completion_tokens": 2}, finish_reason="stop")


def _args(command, *argv):
    return cli.build_parser().parse_args([command, *argv])


def _ask(argv, client, stdin=None):
    out, err = io.StringIO(), io.StringIO()
    code = run_ask(_args("ask", *argv), stdin=stdin or FakeStdin(tty=True), stdout=out, stderr=err,
                   make_client=lambda: client)
    return code, out.getvalue(), err.getvalue()


def _chat(lines, client, argv=()):
    out, err = io.StringIO(), io.StringIO()
    code = run_chat(_args("chat", *argv), stdin=FakeStdin("".join(line + "\n" for line in lines), tty=True),
                    stdout=out, stderr=err, make_client=lambda: client)
    return code, out.getvalue(), err.getvalue()


def test_ask_streams_the_reply_to_stdout():
    client = FakeClient(["Hello there"])
    code, out, err = _ask(["say hi"], client)

    assert code == 0
    assert out == "Hello there\n"
    assert client.calls[0][0] == [{"role": "user", "content": "say hi"}]


def test_ask_sends_piped_text_before_the_prompt():
    client = FakeClient()
    _ask(["review this"], client, stdin=FakeStdin("diff --git a b\n+x\n"))

    assert client.calls[0][0][-1]["content"] == "diff --git a b\n+x\n\nreview this"


def test_ask_accepts_piped_text_alone():
    client = FakeClient()
    code, _, _ = _ask([], client, stdin=FakeStdin("just this"))

    assert code == 0 and client.calls[0][0][-1]["content"] == "just this"


def test_ask_without_any_prompt_is_a_usage_error():
    client = FakeClient()
    code, out, err = _ask([], client)

    assert code == 2 and "give a prompt" in err
    assert client.calls == []


def test_ask_passes_model_options_and_system_prompt():
    client = FakeClient()
    _ask(["hi", "--model", "deepseek-v4-pro", "--system", "Be brief.", "--max-tokens", "50",
          "--temperature", "0.2"], client)

    messages, options = client.calls[0]
    assert messages[0] == {"role": "system", "content": "Be brief."}
    assert options == {"model": "deepseek-v4-pro", "max_tokens": 50, "temperature": 0.2}


def test_reasoning_goes_to_stderr_and_can_be_hidden():
    code, out, err = _ask(["q"], FakeClient(["A"], reasoning="thinking..."))
    assert out == "A\n"
    assert "thinking..." in err

    code, out, err = _ask(["q", "--no-reasoning"], FakeClient(["A"], reasoning="thinking..."))
    assert out == "A\n" and "thinking" not in err


def test_ask_json_prints_one_object():
    code, out, _ = _ask(["q", "--json"], FakeClient(["Answer"], reasoning="why"))

    assert code == 0
    assert json.loads(out) == {"content": "Answer", "reasoning": "why",
                               "usage": {"prompt_tokens": 3, "completion_tokens": 2}, "finish_reason": "stop"}


def test_ask_no_stream_prints_the_whole_reply():
    code, out, _ = _ask(["q", "--no-stream"], FakeClient(["Whole reply"]))
    assert code == 0 and out == "Whole reply\n"


@pytest.mark.parametrize("error, code, message", [
    (DeepSeekAuthError("Invalid or missing API key."), 3, "refused the API key"),
    (DeepSeekAPIError("API request failed (500): boom\nmore"), 1, "error: API request failed (500): boom"),
])
def test_ask_errors_are_one_line_with_an_exit_code(error, code, message):
    result, out, err = _ask(["q"], FakeClient(error=error))

    assert result == code
    assert message in err and err.count("\n") == 1
    assert out == ""


def test_missing_key_is_explained():
    def no_key():
        raise MissingAPIKeyError("DeepSeek API key must be set")

    err = io.StringIO()
    code = run_ask(_args("ask", "q"), stdin=FakeStdin(tty=True), stdout=io.StringIO(), stderr=err,
                   make_client=no_key)
    assert code == 3 and "DEEPSEEK_API_KEY" in err.getvalue()


def test_ctrl_c_stops_an_ask_reply_and_keeps_the_text_so_far():
    code, out, err = _ask(["q"], FakeClient(["one two three"], interrupt_after=2))

    assert code == 130
    assert out == "one two\n" and "[stopped]" in err


def test_chat_keeps_the_conversation_across_turns():
    client = FakeClient(["first", "second"])
    code, out, _ = _chat(["hello", "and again", "/exit"], client, ["--system", "Be kind."])

    assert code == 0
    assert "first" in out and "second" in out
    assert client.calls[1][0] == [{"role": "system", "content": "Be kind."},
                                  {"role": "user", "content": "hello"},
                                  {"role": "assistant", "content": "first"},
                                  {"role": "user", "content": "and again"}]


def test_chat_reset_starts_over():
    client = FakeClient(["first", "second"])
    _, _, err = _chat(["hello", "/reset", "new topic"], client)

    assert "Started a new conversation" in err
    assert client.calls[1][0] == [{"role": "user", "content": "new topic"}]


def test_chat_ends_at_end_of_input():
    code, _, _ = _chat([], FakeClient())
    assert code == 0


def test_chat_keeps_a_stopped_reply_and_goes_on():
    client = FakeClient(["one two three", "next"], interrupt_after=1)
    code, out, err = _chat(["hello", "more"], client)

    assert code == 0 and "[stopped]" in err
    assert client.calls[1][0][-2:] == [{"role": "assistant", "content": "one"},
                                       {"role": "user", "content": "more"}]


def test_chat_api_error_lets_the_user_try_again():
    client = FakeClient(["ok"])
    client.error = DeepSeekAPIError("API request failed (503): busy")
    out, err = io.StringIO(), io.StringIO()

    class Recover(FakeStdin):
        def readline(self):
            line = super().readline()
            client.error = None if line == "retry\n" else client.error
            return line

    code = run_chat(_args("chat"), stdin=Recover("hello\nretry\n", tty=True), stdout=out, stderr=err,
                    make_client=lambda: client)
    assert code == 0 and "busy" in err.getvalue()
    assert client.calls[-1][0] == [{"role": "user", "content": "retry"}]


def test_main_runs_ask_and_exits_with_its_code(monkeypatch):
    seen = []
    monkeypatch.setattr(cli, "run_ask", lambda args: seen.append(args.prompt) or 0)
    with pytest.raises(SystemExit) as info:
        cli.main(["ask", "hi"])
    assert info.value.code == 0 and seen == ["hi"]

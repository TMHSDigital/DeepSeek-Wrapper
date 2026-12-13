import time

import pytest

from deepseek_wrapper import DeepSeekClient
from deepseek_wrapper.tools import Tool


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    from deepseek_wrapper import config_manager

    monkeypatch.setattr(config_manager, "DEFAULT_CONFIG_FILE", str(tmp_path / "config.json"))
    c = DeepSeekClient()
    for name in ("weather", "calculator"):
        c.register_tool(_FakeTool(name))
    return c


class _FakeTool(Tool):
    def __init__(self, name):
        self.name = name
        super().__init__()

    def _run(self, **kwargs):
        return kwargs


def test_parses_function_style_call(client):
    calls = client._parse_tool_calls('Let me check. weather(location="Paris", days=3)')

    assert calls == [{"name": "weather", "arguments": {"location": "Paris", "days": 3}}]


def test_parses_json_block_call(client):
    text = 'Sure.\n```json\n{"name": "calculator", "arguments": {"expression": "2+2"}}\n```'

    assert {"name": "calculator", "arguments": {"expression": "2+2"}} in client._parse_tool_calls(text)


def test_skips_names_that_appear_in_code_examples(client):
    text = "```python\nprint(x)\n```\nThen print(x=1)"

    assert all(call["name"] != "print" for call in client._parse_tool_calls(text))


def test_ignores_empty_argument_lists(client):
    assert client._parse_tool_calls("call weather() or weather( , )") == []


@pytest.mark.parametrize(
    "text",
    [
        "Python (a programming language) is popular in Paris (France).",
        "Use len(items) and print(x=1) to inspect it.",
        "The weather (sunny) was nice.",
        'Example:\n```python\nweather(location="Paris")\n```',
        '```json\n{"name": "send_money", "arguments": {"to": "x"}}\n```',
    ],
)
def test_ignores_prose_code_and_unknown_tools(client, text):
    assert client._parse_tool_calls(text) == []


LONG_INPUTS = {
    "unclosed-call": lambda: "f(" + "a" * 30,
    "unclosed-call-many-args": lambda: "f(" + "a " * 3000,
    "long-word": lambda: "a" * 200_000,
    "repeated-open-paren": lambda: "f(" * 50_000,
    "unclosed-json-fences": lambda: "```json{" * 3000,
    "unclosed-fence": lambda: "```" + " " * 100_000,
    "over-length-cap": lambda: "x" * 1_000_000,
    "long-word-in-call": lambda: "weather(" + "a" * 90_000 + ")",
    "long-names-in-call": lambda: "weather(" + "ab cd " * 15_000 + ")",
    "long-number-in-call": lambda: "weather(a=" + "1" * 90_000 + "x)",
}


@pytest.mark.parametrize("case", sorted(LONG_INPUTS))
def test_parsing_time_stays_linear_on_long_or_unbalanced_input(client, case):
    text = LONG_INPUTS[case]()
    start = time.perf_counter()
    client._parse_tool_calls(text)

    assert time.perf_counter() - start < 1.0


@pytest.mark.parametrize("args, expected", [
    ('days=3', {"days": 3}),
    ('temp=-1.5', {"temp": -1.5}),
    ('is_html=true, draft=False', {"is_html": True, "draft": False}),
    ('code="3", name=\'x\'', {"code": "3", "name": "x"}),
    ('note=""', {"note": ""}),
])
def test_function_style_arguments_are_typed(client, args, expected):
    calls = client._parse_tool_calls(f"weather({args})")

    assert calls == [{"name": "weather", "arguments": expected}]


def _scripted(client, monkeypatch, replies):
    seen = []

    def fake_chat(messages, **kwargs):
        seen.append(messages)
        return replies.pop(0)

    monkeypatch.setattr(client, "chat_completion", fake_chat)
    return seen


def test_tools_passed_to_the_call_are_run_without_registering(client, monkeypatch):
    from deepseek_wrapper.tools import CalculatorTool
    for name in client.list_tools():
        client.unregister_tool(name)
    seen = _scripted(client, monkeypatch, ['calculator(expression="2+2")', "It is 4."])

    answer, usage = client.chat_completion_with_tools(
        [{"role": "user", "content": "2+2?"}], tools=[CalculatorTool()])

    assert answer == "It is 4."
    assert usage == [{"name": "calculator", "arguments": {"expression": "2+2"}}]
    assert "4" in seen[-1][-1]["content"]  # the tool result went back to the model


def test_only_the_offered_tools_count_as_calls(client, monkeypatch):
    _scripted(client, monkeypatch, ['weather(location="Paris")'])
    offered = _FakeTool("calculator")

    answer, usage = client.chat_completion_with_tools(
        [{"role": "user", "content": "hi"}], tools=[offered])

    assert usage == [] and answer == 'weather(location="Paris")'

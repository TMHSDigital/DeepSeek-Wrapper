import time

import pytest

from deepseek_wrapper import DeepSeekClient


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    from deepseek_wrapper import config_manager

    monkeypatch.setattr(config_manager, "DEFAULT_CONFIG_FILE", str(tmp_path / "config.json"))
    return DeepSeekClient()


def test_parses_function_style_call(client):
    calls = client._parse_tool_calls('Let me check. weather(location="Paris", days=3)')

    assert calls == [{"name": "weather", "arguments": {"location": "Paris", "days": "3"}}]


def test_parses_json_block_call(client):
    text = 'Sure.\n```json\n{"name": "calculator", "arguments": {"expression": "2+2"}}\n```'

    assert {"name": "calculator", "arguments": {"expression": "2+2"}} in client._parse_tool_calls(text)


def test_skips_names_that_appear_in_code_examples(client):
    text = "```python\nprint(x)\n```\nThen print(x=1)"

    assert all(call["name"] != "print" for call in client._parse_tool_calls(text))


def test_ignores_empty_argument_lists(client):
    assert client._parse_tool_calls("call now() or later( , )") == []


LONG_INPUTS = {
    "unclosed-call": lambda: "f(" + "a" * 30,
    "unclosed-call-many-args": lambda: "f(" + "a " * 3000,
    "long-word": lambda: "a" * 200_000,
    "repeated-open-paren": lambda: "f(" * 50_000,
    "unclosed-json-fences": lambda: "```json{" * 3000,
    "unclosed-fence": lambda: "```" + " " * 100_000,
    "over-length-cap": lambda: "x" * 1_000_000,
}


@pytest.mark.parametrize("case", sorted(LONG_INPUTS))
def test_parsing_time_stays_linear_on_long_or_unbalanced_input(client, case):
    text = LONG_INPUTS[case]()
    start = time.perf_counter()
    client._parse_tool_calls(text)

    assert time.perf_counter() - start < 1.0

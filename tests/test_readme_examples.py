"""The README's tool-calling example works against the real return shape (#97)."""
import re
from pathlib import Path

from deepseek_wrapper import DeepSeekClient
from deepseek_wrapper.tools import CalculatorTool

README = Path(__file__).resolve().parents[1] / "README.md"


def test_readme_tool_usage_loop_runs(monkeypatch):
    loop = re.search(r"for tool in tool_usage:\n    print\(.*\)", README.read_text(encoding="utf-8")).group(0)
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    client = DeepSeekClient()
    client.register_tool(CalculatorTool())
    replies = ['calculator(expression="12*12")', "144"]
    monkeypatch.setattr(client, "chat_completion", lambda messages, **kw: replies.pop(0))

    _, tool_usage = client.chat_completion_with_tools([{"role": "user", "content": "12*12?"}])
    printed = []
    exec(loop, {"tool_usage": tool_usage, "print": printed.append})
    assert printed == ["Used calculator with args: {'expression': '12*12'}"]

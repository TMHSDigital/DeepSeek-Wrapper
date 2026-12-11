import copy
from unittest.mock import AsyncMock, patch

import pytest

from deepseek_wrapper import DeepSeekClient
from deepseek_wrapper.tools import CalculatorTool


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    from deepseek_wrapper import config_manager

    monkeypatch.setattr(config_manager, "DEFAULT_CONFIG_FILE", str(tmp_path / "config.json"))
    c = DeepSeekClient()
    c.register_tool(CalculatorTool())
    return c


MESSAGES = [{"role": "system", "content": "Be brief."}, {"role": "user", "content": "hi"}]


def test_sync_tool_loop_leaves_caller_messages_unchanged(client):
    messages = copy.deepcopy(MESSAGES)
    with patch.object(client, "chat_completion", return_value="hello") as completion:
        client.chat_completion_with_tools(messages)
        client.chat_completion_with_tools(messages)

    assert messages == MESSAGES
    sent_system = completion.call_args_list[1].args[0][0]["content"]
    assert sent_system.count("calculator") == completion.call_args_list[0].args[0][0]["content"].count("calculator")


@pytest.mark.asyncio
async def test_async_tool_loop_leaves_caller_messages_unchanged(client):
    messages = copy.deepcopy(MESSAGES)
    with patch.object(client, "async_chat_completion", AsyncMock(return_value="hello")):
        await client.async_chat_completion_with_tools(messages)
        await client.async_chat_completion_with_tools(messages)

    assert messages == MESSAGES

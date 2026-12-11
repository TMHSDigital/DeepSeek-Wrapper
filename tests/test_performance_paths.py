import asyncio
import json
from unittest.mock import AsyncMock, patch

import pytest

from deepseek_wrapper import DeepSeekClient, config_manager
from deepseek_wrapper.tools import Tool


SEEN = []


class LoopCheckTool(Tool):
    name = "probe"
    description = "Report whether it runs on the event loop thread."
    parameters = {"x": {"type": "string"}}
    required_params = ["x"]

    def _run(self, x):
        try:
            asyncio.get_running_loop()
            SEEN.append("on the event loop")
        except RuntimeError:
            SEEN.append("in a worker thread")
        return {"ok": True}


@pytest.mark.asyncio
async def test_async_tool_loop_runs_tools_off_the_event_loop(tmp_path, monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    monkeypatch.setattr(config_manager, "DEFAULT_CONFIG_FILE", str(tmp_path / "config.json"))
    client = DeepSeekClient()
    client.register_tool(LoopCheckTool())
    SEEN.clear()
    replies = ['probe(x="1")', "done"]

    with patch.object(client, "async_chat_completion", AsyncMock(side_effect=lambda *a, **k: replies.pop(0))):
        _, usage = await client.async_chat_completion_with_tools([{"role": "user", "content": "go"}])

    assert SEEN == ["in a worker thread"]


def test_config_file_is_read_once_until_it_changes(tmp_path, monkeypatch):
    path = tmp_path / "config.json"
    path.write_text(json.dumps({"extract_answer_only": True}))
    monkeypatch.setattr(config_manager, "DEFAULT_CONFIG_FILE", str(path))
    config_manager._file_cache.clear()
    reads = []
    real_load = json.load
    monkeypatch.setattr(config_manager.json, "load", lambda f: reads.append(1) or real_load(f))

    for _ in range(5):
        assert config_manager.get_config_value("extract_answer_only") is True
    assert len(reads) == 1

    config_manager.update_config("extract_answer_only", False)
    assert config_manager.get_config_value("extract_answer_only") is False


def test_chat_page_throttles_streaming_renders(web_client):
    page = web_client.get("/").text

    assert "requestAnimationFrame" in page
    assert "renderMarkdown(target.dataset.fullContent || '', { highlight: false })" in page
    assert "pre code:not(.hljs)" in page

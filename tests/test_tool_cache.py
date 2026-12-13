"""Tool result cache, tool status, and the tool-status / clear-caches routes (#60)."""
import pytest

from deepseek_wrapper.tools import CalculatorTool, DateTimeTool, Tool
from deepseek_wrapper.tools import base


class _Counter(Tool):
    name = "counter"
    required_params = ["x"]

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.calls = 0

    def _run(self, x, y=0):
        self.calls += 1
        if x == "boom":
            raise RuntimeError("failed")
        return {"x": x, "y": y}


class _Clock:
    def __init__(self, now=1_000.0):
        self.now = now

    def __call__(self):
        return self.now


@pytest.fixture
def clock(monkeypatch):
    c = _Clock()
    monkeypatch.setattr(base.time, "time", c)
    return c


def test_repeat_call_within_ttl_uses_the_cache(clock):
    tool = _Counter(cache_ttl=60)
    first = tool.run(x=1)
    second = tool.run(x=1)

    assert tool.calls == 1
    assert second is first
    assert (tool.cache_hits, tool.cache_misses) == (1, 1)


def test_expired_entry_runs_again(clock):
    tool = _Counter(cache_ttl=60)
    tool.run(x=1)
    clock.now += 61
    tool.run(x=1)

    assert tool.calls == 2


def test_failures_are_not_cached(clock):
    tool = _Counter()
    assert not tool.run(x="boom").success
    assert not tool.run(x="boom").success

    assert tool.calls == 2
    assert tool.cache == {}


def test_cache_key_ignores_argument_order_but_not_values():
    tool = _Counter()
    assert tool._get_cache_key(x=1, y=2) == tool._get_cache_key(y=2, x=1)
    assert tool._get_cache_key(x=1, y=2) != tool._get_cache_key(x=1, y=3)


def test_use_cache_false_stores_nothing():
    tool = _Counter(use_cache=False)
    tool.run(x=1)
    tool.run(x=1)

    assert tool.calls == 2
    assert tool.cache == {}


def test_cleanup_removes_only_expired_entries(clock):
    tool = _Counter(cache_ttl=60)
    tool.run(x="old")
    clock.now += 30
    tool.run(x="new")
    clock.now += 40  # "old" is 70 s old, "new" 40 s

    assert tool.cleanup_expired_cache() == 1
    assert len(tool.cache) == 1
    assert tool.run(x="new").content == {"x": "new", "y": 0} and tool.calls == 2


def test_cache_stats_count_expired_and_valid_entries(clock):
    """#144"""
    tool = _Counter(cache_ttl=60)
    tool.run(x="old")
    clock.now += 70
    tool.run(x="new")

    stats = tool.get_cache_stats()
    assert (stats["size"], stats["valid_entries"], stats["expired_entries"]) == (2, 1, 1)
    assert (stats["hits"], stats["misses"]) == (0, 2)


def test_run_drops_expired_entries_every_20_misses(clock):
    """#144: a busy tool's cache does not keep growing with expired results."""
    tool = _Counter(cache_ttl=60)
    for i in range(11):
        tool.run(x=f"old{i}")
    clock.now += 61
    for i in range(9):  # the 20th miss triggers the cleanup
        tool.run(x=f"new{i}")

    assert len(tool.cache) == 9
    assert tool.get_cache_stats()["expired_entries"] == 0


def test_missing_required_parameter_is_refused_without_running():
    tool = _Counter()
    result = tool.run(y=1)

    assert not result.success and "x" in result.error
    assert tool.calls == 0


def test_status_reports_api_key_fields():
    tool = _Counter()
    tool.api_key = "k"
    tool.has_valid_api_key = False
    status = tool.get_status()

    assert status["has_api_key"] is True
    assert status["api_key_valid"] is False
    assert status["name"] == "counter"


@pytest.fixture
def tools_client(web_app, web_client):
    """The web app's client with only the given tools registered."""
    def use(*tools):
        web_app.client._tool_registry.tools = {t.name: t for t in tools}
        return web_client
    return use


def test_tool_status_reports_builtin_tools_ready(tools_client):
    data = tools_client(CalculatorTool(), DateTimeTool()).get("/api/tool-status").json()

    assert [t["status"] for t in data["tools"]] == ["ready", "ready"]
    assert data["summary"]["ready"] == 2


def test_tool_status_reports_a_rejected_key_as_error(tools_client):
    keyed = _Counter()
    keyed.api_key = "k"
    keyed.has_valid_api_key = False
    data = tools_client(keyed).get("/api/tool-status").json()

    assert data["success"] is True
    assert data["tools"][0]["status"] == "error"
    assert data["summary"] == {"ready": 0, "error": 1, "not_configured": 0}


def test_tool_status_reports_wolfram_and_email_by_their_own_settings(tools_client, monkeypatch):
    from deepseek_wrapper.tools import WolframAlphaTool
    from deepseek_wrapper.tools.email_tool import EmailTool
    for name in ("EMAIL_USERNAME", "EMAIL_PASSWORD", "WOLFRAM_ALPHA_APP_ID"):
        monkeypatch.delenv(name, raising=False)
    configured = [WolframAlphaTool(app_id="x"), EmailTool(username="me@example.com", password="pw")]
    data = tools_client(*configured).get("/api/tool-status").json()
    assert [t["status"] for t in data["tools"]] == ["ready", "ready"]

    data = tools_client(WolframAlphaTool(), EmailTool()).get("/api/tool-status").json()
    assert [t["status"] for t in data["tools"]] == ["not_configured", "not_configured"]


def test_clear_caches_clears_every_tool(tools_client):
    tool = _Counter()
    tool.run(x=1)
    resp = tools_client(tool).post("/api/clear-caches")

    assert resp.status_code == 200 and resp.json()["tools_affected"] == ["counter"]
    assert tool.cache == {}


def test_clear_caches_for_an_unknown_tool_is_404(tools_client):
    resp = tools_client(_Counter()).post("/api/clear-caches", params={"tool_name": "nope"})

    assert resp.status_code == 404
    assert resp.json()["available_tools"] == ["counter"]


def test_clear_caches_refuses_cross_site_requests(tools_client):
    tool = _Counter()
    tool.run(x=1)
    resp = tools_client(tool).post("/api/clear-caches", headers={"Sec-Fetch-Site": "cross-site"})

    assert resp.status_code == 403
    assert tool.cache != {}


def test_shared_rate_limit_fails_fast_once_the_limit_is_reached(monkeypatch):
    """#105: a tool over its per-minute limit reports a failure instead of sleeping."""
    from deepseek_wrapper.tools import base
    monkeypatch.setattr(base.time, "sleep", lambda s: (_ for _ in ()).throw(AssertionError("slept")))
    tool = _Counter()
    tool.rate_limit, tool.request_timestamps = 2, []
    tool._apply_rate_limit()
    tool._apply_rate_limit()
    with pytest.raises(RuntimeError, match="2 requests per minute; try again in"):
        tool._apply_rate_limit()
    assert len(tool.request_timestamps) == 2


def test_tools_without_a_rate_limit_accept_any_number_of_calls():
    """#144: replaces a check on sleep, which the limiter no longer calls."""
    tool = _Counter()
    for _ in range(100):
        tool._apply_rate_limit()  # raises RuntimeError when over a limit
    assert not getattr(tool, "request_timestamps", [])

from typing import AsyncGenerator, Dict, Iterator, List, Optional, Any, Tuple
from .config import DeepSeekConfig
from .errors import DeepSeekAPIError, DeepSeekAuthError
from .utils import describe_error, retry
from .tools import Tool, ToolRegistry
import dataclasses
import httpx
import json
import logging
import re
import asyncio
import ssl
import threading
import time

logger = logging.getLogger(__name__)


def _api_error_from_response(response: httpx.Response) -> DeepSeekAPIError:
    """Build the error for a non-2xx response, keeping its HTTP status."""
    content_type = response.headers.get("content-type", "")
    try:
        detail = response.json() if content_type.startswith("application/json") else response.text
    except ValueError:
        detail = response.text
    # The API answers {"error": {"message": ...}}: show the message, not the whole object.
    if isinstance(detail, dict) and isinstance(detail.get("error"), dict) and detail["error"].get("message"):
        detail = detail["error"]["message"]
    if response.status_code == 401:
        return DeepSeekAuthError(f"Invalid or missing API key: {detail}")
    return DeepSeekAPIError(f"API request failed ({response.status_code}): {detail}", status_code=response.status_code)

# Usage fields DeepSeek adds for its context cache; kept when present.
CACHE_USAGE_FIELDS = ("prompt_cache_hit_tokens", "prompt_cache_miss_tokens")

# Text tool-call parsing. Each pattern is written so that a match attempt
# cannot backtrack over the rest of the input.
MAX_TOOL_PARSE_CHARS = 100_000

# Default reply length for every request method unless max_tokens is given.
DEFAULT_MAX_TOKENS = 1024
_JSON_BLOCK_PATTERN = re.compile(r"```json([^`]*)```")
_CODE_BLOCK_PATTERN = re.compile(r"```\w*([^`]*)```")
_FUNC_CALL_PATTERN = re.compile(r"\b(\w+)\(([^()]*)\)")
# name="text" | name='text' | name=12 / -1.5 | name=true / false. The name
# must start a word, so a failed attempt is not retried inside the same word.
_FUNC_ARG_PATTERN = re.compile(
    r"(?<!\w)(\w+)\s*=\s*(?:\"([^\"]*)\"|'([^']*)'|(-?\d+(?:\.\d+)?)|(true|false|True|False)\b)"
)


def _parse_call_arguments(args_str: str) -> Dict[str, Any]:
    """Arguments of a function-style tool call, with numbers and booleans typed."""
    args: Dict[str, Any] = {}
    for m in _FUNC_ARG_PATTERN.finditer(args_str):
        name, double_quoted, single_quoted, number, boolean = m.groups()
        if double_quoted is not None:
            args[name] = double_quoted
        elif single_quoted is not None:
            args[name] = single_quoted
        elif number is not None:
            try:
                args[name] = float(number) if "." in number else int(number)
            except ValueError:  # too many digits to convert
                args[name] = number
        else:
            args[name] = boolean.lower() == "true"
    return args

_ssl_context: Optional[ssl.SSLContext] = None
_ssl_context_lock = threading.Lock()


def _shared_ssl_context() -> ssl.SSLContext:
    """One TLS context per process, built with httpx's default trust settings.

    Building a context loads the CA bundle, which takes a noticeable time;
    every client shares this one instead of building its own.
    """
    global _ssl_context
    with _ssl_context_lock:
        if _ssl_context is None:
            _ssl_context = httpx.create_ssl_context()
        return _ssl_context


@dataclasses.dataclass
class ChatResult:
    """A chat completion with everything the API returned, not only the text."""
    content: str
    reasoning: Optional[str] = None
    usage: Optional[Dict[str, Any]] = None
    finish_reason: Optional[str] = None
    raw: Optional[Dict[str, Any]] = None


class _StreamParser:
    """Turn the text of a chat completion SSE stream into events.

    feed() returns content and reasoning events as they arrive;
    final_events() returns usage, finish and tool_calls events at the end.
    """

    def __init__(self):
        self.buffer = ""
        self.done = False
        self.calls: Dict[int, Dict[str, str]] = {}
        self.finish_reason = None
        self.usage = None

    def feed(self, chunk: str) -> List[Dict[str, Any]]:
        events = []
        self.buffer += chunk
        while "\n" in self.buffer and not self.done:
            line, self.buffer = self.buffer.split("\n", 1)
            line = line.strip()
            if not line or not line.startswith("data: "):
                continue
            data = line[6:]
            if data.strip() == "[DONE]":
                self.done = True
                break
            try:
                chunk_data = json.loads(data)
            except ValueError as e:
                logger.error(f"Error processing chunk: {e}")
                continue
            if chunk_data.get("usage"):
                self.usage = chunk_data["usage"]
            choices = chunk_data.get("choices") or []
            if not choices:
                continue
            self.finish_reason = choices[0].get("finish_reason") or self.finish_reason
            delta = choices[0].get("delta") or {}
            if delta.get("reasoning_content"):
                events.append({"type": "reasoning", "text": delta["reasoning_content"]})
            if delta.get("content"):
                events.append({"type": "content", "text": delta["content"]})
            for part in delta.get("tool_calls") or []:
                call = self.calls.setdefault(part.get("index", 0), {"id": "", "name": "", "arguments": ""})
                function = part.get("function") or {}
                call["id"] = part.get("id") or call["id"]
                call["name"] += function.get("name") or ""
                call["arguments"] += function.get("arguments") or ""
        return events

    def check_complete(self) -> None:
        if not self.done and self.finish_reason is None:
            # The connection closed cleanly, but the reply never finished.
            raise DeepSeekAPIError("The connection to the DeepSeek API closed before the reply was complete")

    def final_events(self) -> List[Dict[str, Any]]:
        events = []
        if self.usage:
            event = {"type": "usage", "prompt_tokens": int(self.usage.get("prompt_tokens") or 0),
                     "completion_tokens": int(self.usage.get("completion_tokens") or 0)}
            # DeepSeek reports prompt tokens served from its context cache (billed lower).
            for field in CACHE_USAGE_FIELDS:
                if self.usage.get(field) is not None:
                    event[field] = int(self.usage[field] or 0)
            events.append(event)
        if self.finish_reason:
            events.append({"type": "finish", "reason": self.finish_reason})
        if self.calls:
            ordered = [self.calls[i] for i in sorted(self.calls)]
            for n, call in enumerate(ordered):
                call["id"] = call["id"] or f"call_{n}"
            events.append({"type": "tool_calls", "calls": ordered})
        return events


class DeepSeekClient:
    """Client for interacting with DeepSeek LLM API."""
    def __init__(self, config: Optional[DeepSeekConfig] = None):
        self.config = config or DeepSeekConfig()
        tls = _shared_ssl_context()
        self._client = httpx.Client(timeout=self.config.timeout, verify=tls)
        self._async_client = httpx.AsyncClient(timeout=self.config.timeout, verify=tls)
        self._tool_registry = ToolRegistry()
        self._models_cache: Optional[Tuple[float, List[str]]] = None
        self.models_from_api = False  # whether the last model list came from the API
        self.key_refused = False  # whether that request said the key is wrong

    @property
    def _headers(self) -> Dict[str, str]:
        """Request headers, built from the current config (so a changed API key applies)."""
        return {
            "Authorization": f"Bearer {self.config.api_key}",
            "Content-Type": "application/json",
        }

    def __del__(self):
        """Close the synchronous client when garbage collected.

        The async client can only be closed from a running event loop: call
        ``await client.aclose()`` or use ``async with DeepSeekClient() as client``.
        """
        self.close()

    def close(self):
        """Close the synchronous client."""
        if hasattr(self, '_client') and self._client:
            self._client.close()

    async def aclose(self):
        """Close both HTTP clients."""
        self.close()
        if hasattr(self, '_async_client') and self._async_client:
            await self._async_client.aclose()

    def __enter__(self) -> "DeepSeekClient":
        return self

    def __exit__(self, *exc_info) -> None:
        self.close()

    async def __aenter__(self) -> "DeepSeekClient":
        return self

    async def __aexit__(self, *exc_info) -> None:
        await self.aclose()
    
    def register_tool(self, tool: Tool) -> None:
        """Register a tool with this client.
        
        Args:
            tool: The tool instance to register
        """
        self._tool_registry.register(tool)
        logger.info(f"Registered tool: {tool.name}")
    
    def unregister_tool(self, tool_name: str) -> None:
        """Unregister a tool by name.
        
        Args:
            tool_name: The name of the tool to unregister
        """
        self._tool_registry.unregister(tool_name)
        logger.info(f"Unregistered tool: {tool_name}")
    
    def list_tools(self) -> List[str]:
        """List all registered tool names.
        
        Returns:
            List of tool names
        """
        return self._tool_registry.list_tools()
    
    def clear_tool_caches(self) -> None:
        """Clear the caches for all registered tools.
        
        This is useful when you want to ensure fresh results from tool calls.
        """
        self._tool_registry.clear_all_caches()
        logger.info("Cleared all tool caches")
    
    def clear_tool_cache(self, tool_name: str) -> bool:
        """Clear the cache for a specific tool.
        
        Args:
            tool_name: The name of the tool whose cache to clear
            
        Returns:
            True if the tool was found and cache cleared, False otherwise
        """
        tool = self._tool_registry.get_tool(tool_name)
        if tool:
            tool.clear_cache()
            logger.info(f"Cleared cache for tool: {tool_name}")
            return True
        else:
            logger.warning(f"Tool not found: {tool_name}")
            return False
    
    def _get_tools_as_functions(self) -> List[Dict[str, Any]]:
        """Get registered tools as DeepSeek function schemas.
        
        Returns:
            List of function definition dictionaries
        """
        return self._tool_registry.get_schemas()
    
    def _parse_tool_calls(self, content: str,
                          known_tools: Optional[set] = None) -> List[Dict[str, Any]]:
        """Parse DeepSeek model responses for tool calls.
        
        This is a workaround until DeepSeek's API has native function calling.
        It handles common formats of tool/function calling in the AI's response.
        
        Args:
            content: The raw text response from the model
            known_tools: Names that count as tools (default: the registered tools)
            
        Returns:
            List of parsed tool calls with name and arguments
        """
        tool_calls = []
        # Every pattern below runs in linear time; the cap bounds the work further.
        content = (content or "")[:MAX_TOOL_PARSE_CHARS]
        # Only known tools count as calls, so ordinary prose and code are ignored.
        if known_tools is None:
            known_tools = set(self.list_tools())

        # Pattern 1: JSON format - {"name": "tool_name", "arguments": {...}}
        json_matches = _JSON_BLOCK_PATTERN.findall(content)

        for match in json_matches:
            try:
                data = json.loads(match.strip())
                if (isinstance(data, dict) and data.get("name") in known_tools
                        and isinstance(data.get("arguments"), dict)):
                    tool_calls.append({
                        "name": data["name"],
                        "arguments": data["arguments"]
                    })
            except Exception as e:
                logger.warning(f"Failed to parse JSON tool call: {e}")

        # Pattern 2: Function-like syntax - tool_name(arg1="value1", arg2="value2"),
        # outside fenced code blocks, with no space before the parenthesis.
        prose = _CODE_BLOCK_PATTERN.sub(" ", content) if "```" in content else content
        for name, args_str in _FUNC_CALL_PATTERN.findall(prose):
            if name not in known_tools or not args_str.strip(" \t\r\n,"):
                continue
            try:
                tool_calls.append({
                    "name": name,
                    "arguments": _parse_call_arguments(args_str)
                })
            except Exception as e:
                logger.warning(f"Failed to parse function-like tool call: {e}")

        return tool_calls
    
    def _execute_tool_calls(self, tool_calls: List[Dict[str, Any]],
                            tools_by_name: Optional[Dict[str, Tool]] = None) -> List[Dict[str, Any]]:
        """Execute tool calls and return the results.
        
        Args:
            tool_calls: List of tool calls with name and arguments
            tools_by_name: Tools offered for this request; others come from the registry
            
        Returns:
            List of tool call results
        """
        results = []
        
        for call in tool_calls:
            tool_name = call.get("name")
            args = call.get("arguments", {})
            
            logger.info("Executing tool call: %s (arguments: %s)", tool_name, sorted(args) if isinstance(args, dict) else "?")
            
            try:
                if tools_by_name and tool_name in tools_by_name:
                    result = tools_by_name[tool_name].run(**args)
                else:
                    result = self._tool_registry.run_tool(tool_name, **args)
                results.append({
                    "tool_name": tool_name,
                    "success": result.success,
                    "result": result.content if result.success else None,
                    "error": result.error if not result.success else None
                })
            except Exception as e:
                logger.error(f"Error executing tool {tool_name}: {e}", exc_info=True)
                results.append({
                    "tool_name": tool_name,
                    "success": False,
                    "result": None,
                    "error": str(e)
                })
        
        return results
    
    def _format_tool_results_as_message(self, results: List[Dict[str, Any]]) -> Dict[str, str]:
        """Format tool results as a user message to send back to the AI.
        
        Args:
            results: List of tool call results
            
        Returns:
            Message dictionary with role and content
        """
        content_parts = ["I've executed the tools you requested. Here are the results:"]
        
        for i, result in enumerate(results):
            tool_name = result.get("tool_name", "unknown_tool")
            success = result.get("success", False)
            
            content_parts.append(f"\n\nTool: {tool_name}")
            
            if success:
                result_data = result.get("result")
                if isinstance(result_data, dict) or isinstance(result_data, list):
                    # Format JSON data nicely
                    formatted_result = json.dumps(result_data, indent=2)
                    content_parts.append(f"Status: Success\nResult:\n```json\n{formatted_result}\n```")
                else:
                    content_parts.append(f"Status: Success\nResult: {result_data}")
            else:
                error = result.get("error", "Unknown error")
                content_parts.append(f"Status: Failed\nError: {error}")
        
        return {
            "role": "user",
            "content": "\n".join(content_parts)
        }

    def _request(self, endpoint: str, body_key: str, body: Any, default_max_tokens: int,
                 kwargs: Dict[str, Any]) -> Tuple[str, Dict[str, Any]]:
        """Build the URL and JSON payload for a completions or chat request."""
        payload = {
            "model": kwargs.get("model", self.config.default_model),
            body_key: body,
            "max_tokens": kwargs.get("max_tokens", default_max_tokens),
            **{k: v for k, v in kwargs.items() if k not in ("model", body_key, "max_tokens")},
        }
        if payload["max_tokens"] is None:
            del payload["max_tokens"]  # the API decides
        return f"{self.config.base_url}/{endpoint}", payload

    @retry()
    def chat_completion_full(self, messages: List[Dict[str, str]], **kwargs) -> "ChatResult":
        """Like chat_completion, but return the reasoning, usage and finish reason too."""
        url, payload = self._request("chat/completions", "messages", messages, DEFAULT_MAX_TOKENS, kwargs)
        return self._post(url, payload, "full")

    @retry()
    async def async_chat_completion_full(self, messages: List[Dict[str, str]], **kwargs) -> "ChatResult":
        """Asynchronous chat_completion_full."""
        url, payload = self._request("chat/completions", "messages", messages, DEFAULT_MAX_TOKENS, kwargs)
        return await self._apost(url, payload, "full")

    @staticmethod
    def _read_response(resp: httpx.Response, kind: str) -> Any:
        """Turn an HTTP response into the generated text, or raise DeepSeekAPIError."""
        try:
            if resp.status_code == 401:
                raise DeepSeekAuthError("Invalid or missing API key.")
            resp.raise_for_status()
            data = resp.json()
            if kind == "models":
                return data
            if not isinstance(data, dict) or not data.get("choices"):
                # A 200 without choices (an error body from a proxy, a changed API).
                raise DeepSeekAPIError("The API response had no choices", status_code=resp.status_code)
            choice = data["choices"][0]
            if kind == "full":
                message = choice.get("message") or {}
                return ChatResult(content=message.get("content") or "",
                                  reasoning=message.get("reasoning_content"),
                                  usage=data.get("usage"),
                                  finish_reason=choice.get("finish_reason"),
                                  raw=data)
            return choice["text"] if kind == "text" else choice["message"]["content"]
        except httpx.HTTPStatusError as e:
            raise _api_error_from_response(e.response) from e
        except DeepSeekAPIError:
            raise
        except Exception as e:
            # A response that cannot be read (not JSON, unexpected shape).
            raise DeepSeekAPIError(f"Unreadable API response: {describe_error(e)}") from e

    def _transport_error_message(self, e: BaseException) -> str:
        """Say what went wrong talking to the API; httpx timeouts have no text of their own."""
        if isinstance(e, httpx.TimeoutException):
            return f"DeepSeek API request timed out after {self.config.timeout:g}s ({type(e).__name__})"
        if isinstance(e, httpx.ConnectError):
            host = httpx.URL(self.config.base_url).host or self.config.base_url
            return f"Could not connect to the DeepSeek API at {host}: {describe_error(e)}"
        return describe_error(e)

    def _post(self, url: str, payload: Dict[str, Any], kind: str) -> Any:
        try:
            resp = self._client.post(url, json=payload, headers=self._headers)
        except Exception as e:
            raise DeepSeekAPIError(self._transport_error_message(e)) from e
        return self._read_response(resp, kind)

    async def _apost(self, url: str, payload: Dict[str, Any], kind: str) -> Any:
        try:
            resp = await self._async_client.post(url, json=payload, headers=self._headers)
        except Exception as e:
            raise DeepSeekAPIError(self._transport_error_message(e)) from e
        return self._read_response(resp, kind)

    @retry()
    def generate_text(self, prompt: str, **kwargs) -> str:
        """Text (FIM) completion via {base_url}/completions.

        DeepSeek serves this endpoint only on the beta base URL
        (https://api.deepseek.com/beta); use chat_completion for chat.
        """
        url, payload = self._request("completions", "prompt", prompt, DEFAULT_MAX_TOKENS, kwargs)
        return self._post(url, payload, "text")

    @retry()
    async def async_generate_text(self, prompt: str, **kwargs) -> str:
        """Asynchronous generate_text; needs the beta base URL too."""
        url, payload = self._request("completions", "prompt", prompt, DEFAULT_MAX_TOKENS, kwargs)
        return await self._apost(url, payload, "text")

    @retry()
    def chat_completion(self, messages: List[Dict[str, str]], **kwargs) -> str:
        """Synchronously generate chat completion from DeepSeek."""
        url, payload = self._request("chat/completions", "messages", messages, DEFAULT_MAX_TOKENS, kwargs)
        return self._post(url, payload, "chat")

    @retry()
    async def async_chat_completion(self, messages: List[Dict[str, str]], **kwargs) -> str:
        """Asynchronously generate chat completion from DeepSeek."""
        url, payload = self._request("chat/completions", "messages", messages, DEFAULT_MAX_TOKENS, kwargs)
        return await self._apost(url, payload, "chat")

    def _prepare_tool_messages(self, messages: List[Dict[str, str]],
                               tools: Optional[List[Tool]]) -> Optional[List[Dict[str, str]]]:
        """Copy the messages and add tool instructions to the system message.

        Returns None when no tools are available. The caller's messages are
        not modified.
        """
        available_tools = self._available_tools(tools)
        if not available_tools:
            return None

        function_defs = [schema for schema in (t.get_schema() for t in available_tools) if schema]
        tool_instructions = self._format_tool_instructions(function_defs)

        prepared = [dict(m) for m in messages]
        system_msg = next((m for m in prepared if m.get("role") == "system"), None)
        if system_msg:
            system_msg["content"] += f"\n\n{tool_instructions}"
        else:
            prepared.insert(0, {"role": "system", "content": tool_instructions})
        return prepared

    def _available_tools(self, tools: Optional[List[Tool]]) -> List[Tool]:
        """The tools offered for one request: the given ones (names or Tool objects), else all registered."""
        if not tools:
            return self._tool_registry.get_all_tools()
        resolved = [self._tool_registry.get_tool(t) if isinstance(t, str) else t for t in tools]
        return [t for t in resolved if t]

    def _offered_tools(self, tools: Optional[List[Tool]]) -> Optional[Dict[str, Tool]]:
        """Name -> tool for tools passed to one request (None: use the registry)."""
        return {t.name: t for t in self._available_tools(tools)} if tools else None

    def _tool_loop_options(self, kwargs: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "model": kwargs.get("model", self.config.default_model),
            "temperature": kwargs.get("temperature", 0.7),
            "max_tokens": kwargs.get("max_tokens", DEFAULT_MAX_TOKENS),
            **{k: v for k, v in kwargs.items() if k not in ("model", "temperature", "max_tokens")},
        }

    def _calls_to_run(self, response_content: str, max_tools_to_use: int,
                      offered: Optional[Dict[str, Tool]] = None) -> List[Dict[str, Any]]:
        """Tool calls in a response, or none if there are more than max_tools_to_use."""
        tool_calls = self._parse_tool_calls(response_content, set(offered) if offered else None)
        return tool_calls if tool_calls and len(tool_calls) <= max_tools_to_use else []

    def _append_tool_round(self, messages: List[Dict[str, str]], response_content: str,
                           tool_results: List[Dict[str, Any]]) -> None:
        messages.append({"role": "assistant", "content": response_content})
        messages.append(self._format_tool_results_as_message(tool_results))

    def chat_completion_with_tools(self, messages: List[Dict[str, str]],
                                   tools: Optional[List[Tool]] = None,
                                   tool_choice: str = "auto",
                                   max_tools_to_use: int = 3,
                                   **kwargs) -> Tuple[str, List[Dict[str, Any]]]:
        """Synchronously generate chat completion with tool usage from DeepSeek.

        Text-based tool calling: tool instructions are added to the system
        message and the reply is parsed for calls. The web UI's streaming
        path uses native tool calling instead (async_chat_completion_stream_with_tools).

        Args:
            messages: List of message dictionaries (not modified)
            tools: Optional list of specific tools to use, otherwise uses registered tools
            tool_choice: "auto" to let AI decide or "none" to disable tool use
            max_tools_to_use: Maximum number of tool calls to process in one turn
            **kwargs: Additional arguments to pass to the completion API

        Returns:
            A tuple containing (assistant_message, tool_usage_list)
        """
        prepared = self._prepare_tool_messages(messages, tools)
        if prepared is None:
            return self.chat_completion(messages, **kwargs), []
        if tool_choice == "none":
            return self.chat_completion(prepared, **kwargs), []

        options = self._tool_loop_options(kwargs)
        offered = self._offered_tools(tools)
        response = self.chat_completion(prepared, **options)
        tool_calls = self._calls_to_run(response, max_tools_to_use, offered)
        if not tool_calls:
            return response, []
        self._append_tool_round(prepared, response, self._execute_tool_calls(tool_calls, offered))
        return self.chat_completion(prepared, **options), tool_calls

    async def async_chat_completion_with_tools(self, messages: List[Dict[str, str]],
                                               tools: Optional[List[Tool]] = None,
                                               tool_choice: str = "auto",
                                               max_tools_to_use: int = 3,
                                               **kwargs) -> Tuple[str, List[Dict[str, Any]]]:
        """Asynchronous version of chat_completion_with_tools.

        Tools make blocking HTTP calls, so they run in a worker thread.
        """
        prepared = self._prepare_tool_messages(messages, tools)
        if prepared is None:
            return await self.async_chat_completion(messages, **kwargs), []
        if tool_choice == "none":
            return await self.async_chat_completion(prepared, **kwargs), []

        options = self._tool_loop_options(kwargs)
        offered = self._offered_tools(tools)
        response = await self.async_chat_completion(prepared, **options)
        tool_calls = self._calls_to_run(response, max_tools_to_use, offered)
        if not tool_calls:
            return response, []
        tool_results = await asyncio.to_thread(self._execute_tool_calls, tool_calls, offered)
        self._append_tool_round(prepared, response, tool_results)
        return await self.async_chat_completion(prepared, **options), tool_calls

    async def async_chat_completion_stream(self, messages: List[Dict[str, str]], **kwargs) -> AsyncGenerator[str, None]:
        """Stream chat completion from DeepSeek.

        A failed request is retried only while no text has been yielded yet;
        after that the error is raised, so callers never see repeated text.

        Returns:
            AsyncGenerator that yields content chunks as they arrive.
        """
        async for event in self.async_chat_completion_stream_events(messages, **kwargs):
            if event["type"] == "content":
                yield event["text"]

    async def _stream_events(self, messages: List[Dict[str, Any]], tools: Optional[List[Dict[str, Any]]] = None,
                             **kwargs) -> AsyncGenerator[Dict[str, Any], None]:
        """Stream one chat completion as typed events.

        Yields ``{"type": "content", "text": ...}`` for answer text,
        ``{"type": "reasoning", "text": ...}`` for reasoning text,
        ``{"type": "usage", "prompt_tokens": ..., "completion_tokens": ...}`` (plus
        ``prompt_cache_hit_tokens`` and ``prompt_cache_miss_tokens`` when the API reports them),
        ``{"type": "finish", "reason": ...}`` with the API's finish_reason
        (``"length"`` means the reply was cut off), and, when
        the model asks for tools, one final
        ``{"type": "tool_calls", "calls": [{"id", "name", "arguments"}]}``
        where ``arguments`` is the raw JSON string from the model.
        """
        url, payload = self._stream_request(messages, tools, kwargs)
        logger.debug("Streaming request: model=%s, %d messages, tools=%d",
                     payload["model"], len(messages), len(tools or []))

        parser = _StreamParser()
        try:
            async with self._async_client.stream('POST', url, json=payload, headers=self._headers) as resp:
                if resp.status_code == 401:
                    raise DeepSeekAuthError("Invalid or missing API key.")
                logger.debug(f"DeepSeek API response status: {resp.status_code}")
                if resp.status_code >= 400:
                    await resp.aread()
                resp.raise_for_status()
                async for chunk in resp.aiter_text():
                    for event in parser.feed(chunk):
                        yield event
                    if parser.done:
                        break
                parser.check_complete()
        except httpx.HTTPStatusError as e:
            raise _api_error_from_response(e.response) from e
        except DeepSeekAPIError:
            raise
        except Exception as e:
            raise DeepSeekAPIError(self._transport_error_message(e)) from e

        for event in parser.final_events():
            yield event

    async def async_chat_completion_stream_events(self, messages: List[Dict[str, Any]],
                                                  **kwargs) -> AsyncGenerator[Dict[str, Any], None]:
        """Stream a chat completion as ``content`` and ``reasoning`` events.

        ``reasoning`` events carry the model's ``reasoning_content`` (thinking mode);
        never send that text back to the API in later messages. A failed
        request is retried only while nothing has been yielded yet, so
        callers never receive the same text twice.
        """
        async for event in self._stream_events_with_retry(messages, **kwargs):
            if event["type"] != "tool_calls":
                yield event

    def _stream_request(self, messages, tools, kwargs):
        payload = {
            "model": kwargs.get("model", self.config.default_model),
            "messages": messages,
            "max_tokens": kwargs.get("max_tokens", DEFAULT_MAX_TOKENS),
            "stream": True,  # Enable streaming
            # Ask for token counts in a final chunk (yielded as a "usage" event).
            "stream_options": {"include_usage": True},
            **{k: v for k, v in kwargs.items() if k not in ("model", "max_tokens", "stream", "tools", "max_retries")},
        }
        if payload["max_tokens"] is None:
            del payload["max_tokens"]  # the API decides
        if tools:
            payload["tools"] = tools
        return f"{self.config.base_url}/chat/completions", payload

    def chat_completion_stream(self, messages: List[Dict[str, Any]], **kwargs) -> Iterator[Dict[str, Any]]:
        """Synchronous streaming: yields the same events as async_chat_completion_stream_events.

        ``content`` and ``reasoning`` events carry text; ``usage`` and
        ``finish`` events come at the end. A failed request is retried only
        while nothing has been yielded yet.
        """
        attempts = 0
        max_attempts = max(1, int(kwargs.pop("max_retries", self.config.max_retries) or 1))
        delay = 1.0
        while True:
            produced = False
            try:
                for event in self._sync_stream_events(messages, **kwargs):
                    if event["type"] == "tool_calls":
                        continue
                    produced = True
                    yield event
                return
            except Exception as e:
                attempts += 1
                if produced or not getattr(e, "retryable", True) or attempts >= max_attempts:
                    raise
                logger.warning(f"Attempt {attempts} failed: {describe_error(e)}. Retrying in {delay:.1f}s...")
                time.sleep(delay)
                delay *= 2.0

    def _sync_stream_events(self, messages, **kwargs) -> Iterator[Dict[str, Any]]:
        url, payload = self._stream_request(messages, None, kwargs)
        parser = _StreamParser()
        try:
            with self._client.stream('POST', url, json=payload, headers=self._headers) as resp:
                if resp.status_code == 401:
                    raise DeepSeekAuthError("Invalid or missing API key.")
                if resp.status_code >= 400:
                    resp.read()
                resp.raise_for_status()
                for chunk in resp.iter_text():
                    for event in parser.feed(chunk):
                        yield event
                    if parser.done:
                        break
                parser.check_complete()
        except httpx.HTTPStatusError as e:
            raise _api_error_from_response(e.response) from e
        except DeepSeekAPIError:
            raise
        except Exception as e:
            raise DeepSeekAPIError(self._transport_error_message(e)) from e
        yield from parser.final_events()

    async def _stream_events_with_retry(self, messages: List[Dict[str, Any]],
                                        **kwargs) -> AsyncGenerator[Dict[str, Any], None]:
        """``_stream_events``, retrying a failed request until its first event.

        Errors that are not retryable (such as 4xx other than 429) and errors
        after the first event are raised.
        """
        attempts = 0
        max_attempts = max(1, int(kwargs.pop("max_retries", self.config.max_retries) or 1))
        delay = 1.0
        while True:
            produced = False
            try:
                async for event in self._stream_events(messages, **kwargs):
                    produced = True
                    yield event
                return
            except Exception as e:
                attempts += 1
                if produced or not getattr(e, "retryable", True) or attempts >= max_attempts:
                    raise
                logger.warning(f"Attempt {attempts} failed: {describe_error(e)}. Retrying in {delay:.1f}s...")
                await asyncio.sleep(delay)
                delay *= 2.0

    async def async_chat_completion_stream_with_tools(self, messages: List[Dict[str, Any]],
                                                      max_tool_rounds: int = 3,
                                                      **kwargs) -> AsyncGenerator[Dict[str, Any], None]:
        """Stream a chat completion, running registered tools the model asks for.

        Uses DeepSeek's native ``tools`` parameter. Between tool rounds the
        tools run in a worker thread and their results are sent back as
        ``tool`` messages. Yields the events of ``_stream_events`` (except
        ``tool_calls``), plus ``{"type": "tool_call", "name": ..., "arguments": ...}`` before a
        tool runs and ``{"type": "tool_result", "name": ..., "success": ...}``
        after. If the model rejects the ``tools`` parameter before producing
        any output, the request is repeated without tools.

        The caller's ``messages`` are not modified.
        """
        history = [dict(m) for m in messages]
        tools = [{"type": "function", "function": schema} for schema in self._get_tools_as_functions()]

        for round_number in range(max_tool_rounds + 1):
            offer_tools = tools if round_number < max_tool_rounds else None
            calls = None
            produced = False
            reasoning = []
            try:
                async for event in self._stream_events_with_retry(history, tools=offer_tools, **kwargs):
                    if event["type"] == "tool_calls":
                        calls = event["calls"]
                    else:
                        produced = True
                        if event["type"] == "reasoning":
                            reasoning.append(event["text"])
                        yield event
            except DeepSeekAPIError as e:
                if not (offer_tools and not produced and e.status_code == 400):
                    raise
                logger.warning(f"Model rejected tool definitions, continuing without tools: {e}")
                tools = []
                async for event in self._stream_events_with_retry(history, **kwargs):
                    if event["type"] != "tool_calls":
                        yield event
                return

            if not calls:
                return

            assistant_turn = {
                "role": "assistant",
                "content": "",
                "tool_calls": [
                    {"id": c["id"], "type": "function", "function": {"name": c["name"], "arguments": c["arguments"]}}
                    for c in calls
                ],
            }
            if reasoning:
                # Thinking-mode models require the reasoning of a tool-calling
                # turn to be sent back with it while the tool loop continues.
                assistant_turn["reasoning_content"] = "".join(reasoning)
            history.append(assistant_turn)
            for call in calls:
                try:
                    arguments = json.loads(call["arguments"] or "{}")
                    if not isinstance(arguments, dict):
                        raise ValueError("arguments must be a JSON object")
                except ValueError as e:
                    yield {"type": "tool_call", "name": call["name"], "arguments": {}}
                    result = {"tool_name": call["name"], "success": False, "result": None,
                              "error": f"Invalid arguments: {e}"}
                else:
                    yield {"type": "tool_call", "name": call["name"], "arguments": arguments}
                    result = (await asyncio.to_thread(
                        self._execute_tool_calls, [{"name": call["name"], "arguments": arguments}]))[0]
                content = result["result"] if result["success"] else {"error": result["error"]}
                history.append({
                    "role": "tool",
                    "tool_call_id": call["id"],
                    "content": content if isinstance(content, str) else json.dumps(content, default=str),
                })
                yield {"type": "tool_result", "name": call["name"], "success": result["success"]}

    def _format_tool_instructions(self, function_defs: List[Dict[str, Any]]) -> str:
        """Format tool instructions for the system message.
        
        Args:
            function_defs: List of function definitions from tool schemas
            
        Returns:
            String with formatted tool instructions
        """
        if not function_defs:
            return ""
            
        instructions = (
            "\nYou have access to the following tools:\n" + 
            json.dumps(function_defs, indent=2) + 
            "\n\nTo use a tool, respond with a message that includes either:"
            "\n1. JSON with the tool name and arguments: ```json\n{\"name\": \"tool_name\", \"arguments\": {\"arg1\": \"value1\"}}\n```"
            "\n2. A function-like syntax: tool_name(arg1=\"value1\", arg2=\"value2\")"
            "\n\nIf you need to use multiple tools, specify them clearly one after another."
        )
        
        return instructions 

    def set_default_model(self, model_name: str) -> bool:
        """Change the default model to use for requests.
        
        Args:
            model_name: The name of the model to use
            
        Returns:
            True if successful, False if the model is not supported
        """
        if model_name in self.get_available_models():
            self.config.set_default_model(model_name)
            return True
        return False
    
    def get_default_model(self) -> str:
        """Get the current default model.
        
        Returns:
            Current default model name
        """
        return self.config.default_model
    
    MODEL_LIST_TTL = 600  # seconds to reuse the API's model list
    MODEL_LIST_RETRY_AFTER = 60  # after a failure, use the built-in list this long before asking again
    MODEL_LIST_TIMEOUT = 5.0  # the list is a convenience; do not wait the full request timeout

    def _fetch_models(self) -> List[str]:
        """Ask the API which models it serves (GET /models)."""
        resp = self._client.get(f"{self.config.base_url.rstrip('/')}/models", headers=self._headers,
                                timeout=min(self.MODEL_LIST_TIMEOUT, self.config.timeout))
        data = self._read_response(resp, "models")
        models = [m["id"] for m in data.get("data", []) if isinstance(m, dict) and m.get("id")]
        if not models:
            raise DeepSeekAPIError("The model list from the API was empty.")
        return models

    def account_balance(self) -> Optional[Dict[str, Any]]:
        """What GET /user/balance says about the account, or None when it says nothing usable.

        Like GET /models this is not a model call. The address has no version in it.
        """
        base = re.sub(r"/v1$", "", self.config.base_url.rstrip("/"))
        resp = self._client.get(f"{base}/user/balance", headers=self._headers,
                                timeout=min(self.MODEL_LIST_TIMEOUT, self.config.timeout))
        data = self._read_response(resp, "models")
        return data if isinstance(data, dict) and isinstance(data.get("balance_infos"), list) else None

    def get_available_models(self, refresh: bool = False) -> List[str]:
        """Get the models the API serves, falling back to the built-in list.

        The API's list is cached for MODEL_LIST_TTL seconds; after a failure
        the built-in list is used for MODEL_LIST_RETRY_AFTER seconds.

        Args:
            refresh: Ask the API now, whatever is cached.

        Returns:
            List of available model names
        """
        now = time.monotonic()
        if not refresh and self._models_cache and now - self._models_cache[0] < self.MODEL_LIST_TTL:
            return list(self._models_cache[1])
        try:
            models = self._fetch_models()
        except Exception as e:
            logger.warning("Could not get the model list from the API (%s); using the built-in list",
                           describe_error(e))
            fallback = self.config.get_available_models()
            self.models_from_api = False
            self.key_refused = isinstance(e, DeepSeekAuthError)
            # Cache the fallback briefly so a down API does not slow every request.
            self._models_cache = (now - self.MODEL_LIST_TTL + self.MODEL_LIST_RETRY_AFTER, fallback)
            return list(fallback)
        self._models_cache = (now, models)
        self.models_from_api = True
        self.key_refused = False
        return list(models)

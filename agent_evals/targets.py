"""Targets: the agent under test. Each turns a case's input into a Result.

- PythonTarget  "python:package.module:function"  the function takes the input and returns a str, a dict or a Result
- HTTPTarget    "http://host/path"                 POSTs {"input": ...} (or a template) and reads fields from the JSON reply
- MCPTarget     "mcp-stdio:<command ...>"           calls one tool on an MCP server over stdio; the input names the tool

Dict results are mapped with these keys if present: answer, status, tool_calls, citations, tokens.
"""

from __future__ import annotations

import importlib
import json
import shlex
import time
import urllib.request
from typing import Any, Callable

from .cases import Case, Result


def _to_result(out: Any) -> Result:
    if isinstance(out, Result):
        return out
    if isinstance(out, str):
        return Result(answer=out)
    if isinstance(out, dict):
        calls = out.get("tool_calls") or []
        calls = [c["tool"] if isinstance(c, dict) and "tool" in c else (c.get("name") if isinstance(c, dict) else c) for c in calls]
        return Result(
            answer=str(out.get("answer", "")),
            status=out.get("status"),
            tool_calls=[str(c) for c in calls],
            citations=list(out.get("citations") or []),
            tokens=int(out.get("tokens") or 0),
            raw=out,
        )
    raise TypeError(f"target returned {type(out).__name__}; expected str, dict or Result")


class Target:
    name = "target"

    def call(self, case: Case) -> Any:  # pragma: no cover - interface
        raise NotImplementedError

    def run(self, case: Case) -> Result:
        start = time.perf_counter()
        try:
            r = _to_result(self.call(case))
        except Exception as e:  # a crash is a failed case, not a crashed run
            r = Result(answer="", error=f"{type(e).__name__}: {e}")
        r.latency_ms = r.latency_ms or (time.perf_counter() - start) * 1000
        return r


class PythonTarget(Target):
    def __init__(self, fn: Callable[[Any], Any], name: str | None = None):
        self.fn = fn
        self.name = name or f"python:{fn.__module__}:{fn.__name__}"

    @classmethod
    def from_spec(cls, spec: str) -> "PythonTarget":
        import os
        import sys

        module, _, attr = spec.partition(":")
        if os.getcwd() not in sys.path:  # like `python -m`, so a module in the current folder can be named
            sys.path.insert(0, os.getcwd())
        if not attr:
            raise ValueError("python target must look like python:package.module:function")
        return cls(getattr(importlib.import_module(module), attr), name=f"python:{spec}")

    def call(self, case: Case) -> Any:
        return self.fn(case.input)


class HTTPTarget(Target):
    def __init__(self, url: str, timeout: float = 120.0, headers: dict | None = None):
        self.url, self.timeout, self.headers = url, timeout, headers or {}
        self.name = url

    def call(self, case: Case) -> Any:
        body = case.input if isinstance(case.input, dict) else {"input": case.input}
        req = urllib.request.Request(
            self.url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json", **self.headers}, method="POST"
        )
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:  # noqa: S310 - the URL is the user's own target
            return json.loads(resp.read())


class MCPTarget(Target):
    """Calls a tool on an MCP server started over stdio. Case input: {"tool": "...", "arguments": {...}}.

    The answer is the tool's text content joined; tool_calls is [tool]. Needs the `mcp` package.
    """

    def __init__(self, command: list[str], timeout: float = 60.0):
        self.command, self.timeout = command, timeout
        self.name = "mcp-stdio:" + " ".join(command)

    def call(self, case: Case) -> Any:
        import anyio

        return anyio.run(self._call, case.input)

    async def _call(self, spec: dict) -> Result:
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        import os

        # Pass this process's environment on, so settings like TALLY_URL reach the server.
        params = StdioServerParameters(command=self.command[0], args=self.command[1:], env=dict(os.environ))
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                res = await session.call_tool(spec["tool"], spec.get("arguments", {}))
        text = "\n".join(getattr(c, "text", "") for c in res.content if getattr(c, "type", "") == "text")
        is_error = getattr(res, "is_error", getattr(res, "isError", False))
        return Result(answer=text, status="error" if is_error else "ok", tool_calls=[spec["tool"]])


def target_from_spec(spec: str) -> Target:
    if spec.startswith("python:"):
        return PythonTarget.from_spec(spec[len("python:"):])
    if spec.startswith(("http://", "https://")):
        return HTTPTarget(spec)
    if spec.startswith("mcp-stdio:"):
        return MCPTarget(shlex.split(spec[len("mcp-stdio:"):]))
    raise ValueError(f"unknown target {spec!r}: use python:module:function, http(s)://..., or mcp-stdio:<command>")

"""No response decoding or parsing directly inside an async function.

Shared by all PilcQ integrations: copy unchanged to tests/.

This reads the source code, so a call is caught even when no test runs it.
It does not follow calls into ordinary functions: keep the runtime parser
guard in conftest.py for those. A call that is really harmless can be allowed
with a comment on the same line: ``# loop-ok: <reason>``.
"""

from __future__ import annotations

import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1] / "custom_components"

# Method or function names that decode or parse when called.
FORBIDDEN_NAMES = {
    "decode",
    "fromstring",
    "json_loads",
    "json_loads_array",
    "json_loads_object",
    "BeautifulSoup",
    "PdfReader",
}
# Same, but only for these exact calls, to leave unrelated methods alone.
FORBIDDEN_DOTTED = {
    "json.load",
    "json.loads",
    "orjson.loads",
    "ET.parse",
    "csv.reader",
    "csv.DictReader",
    "feedparser.parse",
    "yaml.safe_load",
}
# Methods of an aiohttp response, which decode in the event loop when awaited.
FORBIDDEN_AWAITED = {"json", "text"}


def _dotted(node: ast.expr) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return f"{_dotted(node.value)}.{node.attr}"
    return ""


class _Finder(ast.NodeVisitor):
    def __init__(self) -> None:
        self.in_async = False
        self.found: list[tuple[int, str]] = []

    def _enter(self, node: ast.AST, is_async: bool) -> None:
        outer, self.in_async = self.in_async, is_async
        self.generic_visit(node)
        self.in_async = outer

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        self._enter(node, True)

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        self._enter(node, False)

    def visit_Lambda(self, node: ast.Lambda) -> None:
        self._enter(node, False)

    def visit_Await(self, node: ast.Await) -> None:
        call = node.value
        if (
            self.in_async
            and isinstance(call, ast.Call)
            and isinstance(call.func, ast.Attribute)
            and call.func.attr in FORBIDDEN_AWAITED
        ):
            self.found.append((call.lineno, f"await ….{call.func.attr}()"))
        self.generic_visit(node)

    def visit_Call(self, node: ast.Call) -> None:
        if self.in_async:
            func = node.func
            name = func.attr if isinstance(func, ast.Attribute) else _dotted(func)
            if name in FORBIDDEN_NAMES or _dotted(func) in FORBIDDEN_DOTTED:
                self.found.append((node.lineno, f"{_dotted(func) or name}()"))
        self.generic_visit(node)


def find_problems(source: str) -> list[tuple[int, str]]:
    """Return (line, call) for every forbidden call in an async function."""
    finder = _Finder()
    finder.visit(ast.parse(source))
    lines = source.splitlines()
    return [(n, what) for n, what in finder.found if "# loop-ok:" not in lines[n - 1]]


def test_no_decoding_or_parsing_in_async_code() -> None:
    """Responses are decoded and parsed in an executor job."""
    files = sorted(ROOT.rglob("*.py"))
    assert files, f"no source files under {ROOT}"
    problems = [
        f"{path.relative_to(ROOT)}:{line} {what}"
        for path in files
        for line, what in find_problems(path.read_text(encoding="utf-8"))
    ]
    assert not problems, "Run these in an executor job:\n" + "\n".join(problems)


def test_guard_catches_the_faults_it_is_for() -> None:
    """The guard itself works."""
    bad = (
        "async def f(resp, body):\n"
        "    await resp.json()\n"
        "    await resp.text()\n"
        "    body.decode()\n"
        "    json.loads(body)\n"
    )
    assert [line for line, _ in find_problems(bad)] == [2, 3, 4, 5]
    good = (
        "async def f(hass, resp):\n"
        "    raw = await resp.read()\n"
        "    await hass.async_add_executor_job(json.loads, raw)\n"
        "    await asyncio.to_thread(raw.decode, 'utf-8')\n"
        "def g(raw):\n"
        "    return json.loads(raw)\n"
    )
    assert find_problems(good) == []

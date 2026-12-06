"""前端与接口契约的一致性：不启动浏览器，直接把前端源码与 contracts/api.md、backend/schemas.py 对账。"""

from __future__ import annotations

import inspect
import re
from pathlib import Path

import pytest
from pydantic import BaseModel

from backend import schemas

ROOT = Path(__file__).resolve().parents[1]
API_MD = ROOT / "contracts" / "api.md"
SRC = ROOT / "frontend" / "src"
TYPES_TS = SRC / "api" / "types.ts"
DIST = ROOT / "frontend" / "dist"

METHODS = "GET|POST|PUT|PATCH|DELETE"


def _norm(path: str) -> str:
    """把 `{account_id}` 与 `${seg(accountId)}` 都归一成 `{}`。"""
    return re.sub(r"\$\{[^}]*\}|\{[^}]*\}", "{}", path)


def _doc_endpoints() -> list[tuple[str, str]]:
    rows = re.findall(rf"^\|\s*\d+\s*\|\s*`({METHODS}) (/api[^`]*)`", API_MD.read_text(encoding="utf-8"), re.M)
    return [(method, _norm(path)) for method, path in rows]


def _client_endpoints() -> list[tuple[str, str]]:
    call = re.compile(rf'\b(?:request|openStream|fileUrl)(?:<[^>(]*>)?\(\s*"({METHODS})"\s*,\s*([`"])(/api/.*?)\2')
    found: list[tuple[str, str]] = []
    for name in ("client.ts", "sse.ts"):
        text = (SRC / "api" / name).read_text(encoding="utf-8")
        found += [(m.group(1), _norm(m.group(3))) for m in call.finditer(text)]
    return found


def test_client_covers_exactly_the_47_documented_endpoints():
    documented = _doc_endpoints()
    assert len(documented) == 47, "接口总表应有 47 行"
    used = _client_endpoints()
    assert sorted(used) == sorted(documented), (
        f"前端漏接：{sorted(set(documented) - set(used))}；前端多接：{sorted(set(used) - set(documented))}"
    )
    assert len(used) == len(set(used)), "每个接口应只在客户端里出现一次"


def _union_members(name: str) -> set[str]:
    text = TYPES_TS.read_text(encoding="utf-8")
    match = re.search(rf"export type {name} =(.*?);", text, re.S)
    assert match, f"types.ts 缺少 {name}"
    return set(re.findall(r'"([^"]+)"', match.group(1)))


@pytest.mark.parametrize(
    "name",
    [
        "Urgency", "Workspace", "AccountProvider", "SyncState", "AIStatus", "AISource", "ParseSource",
        "LLMConfigSource", "RuleField", "RuleOperator", "ConditionLogic", "ChatRole", "FinishReason",
        "McpTransport", "McpServerState", "ApprovalStatus", "ApprovalOrigin", "ErrorCode",
    ],
)
def test_enum_unions_match_backend(name):
    backend = {member.value for member in getattr(schemas, name)}
    assert _union_members(name) == backend


def test_categories_and_version_match_backend():
    text = TYPES_TS.read_text(encoding="utf-8")
    cats = re.search(r"export const CATEGORIES = \[(.*?)\] as const", text, re.S)
    assert cats
    assert re.findall(r'"([^"]+)"', cats.group(1)) == [c.value for c in schemas.Category]
    assert re.search(r'export const CONTRACT_VERSION = "([^"]+)"', text).group(1) == schemas.CONTRACT_VERSION


def _ts_interfaces() -> dict[str, tuple[set[str], set[str]]]:
    """interface 名 → (全部字段, 可选字段)，已展开 extends。"""
    text = TYPES_TS.read_text(encoding="utf-8")
    raw: dict[str, tuple[str | None, set[str], set[str]]] = {}
    for m in re.finditer(r"(?:export )?interface (\w+)(?: extends (\w+))? \{\n(.*?)\n\}", text, re.S):
        fields: set[str] = set()
        optional: set[str] = set()
        for line in m.group(3).splitlines():
            f = re.match(r"^  (\w+)(\?)?:", line)
            if f:
                fields.add(f.group(1))
                if f.group(2):
                    optional.add(f.group(1))
        raw[m.group(1)] = (m.group(2), fields, optional)

    def expand(name: str) -> tuple[set[str], set[str]]:
        parent, fields, optional = raw[name]
        if parent:
            pf, po = expand(parent)
            return pf | fields, po | optional
        return set(fields), set(optional)

    return {name: expand(name) for name in raw}


def test_interfaces_match_pydantic_models():
    ts = _ts_interfaces()
    models = {
        name: cls
        for name, cls in inspect.getmembers(schemas, inspect.isclass)
        if issubclass(cls, BaseModel) and cls.__module__ == schemas.__name__
    }
    shared = sorted(set(ts) & set(models))
    assert len(shared) >= 55, f"对账的模型太少：{shared}"
    problems: list[str] = []
    for name in shared:
        fields, optional = ts[name]
        model = models[name]
        backend_fields = set(model.model_fields)
        if fields != backend_fields:
            problems.append(f"{name}: 前端缺 {sorted(backend_fields - fields)}，前端多 {sorted(fields - backend_fields)}")
        required_but_optional = {k for k, f in model.model_fields.items() if f.is_required()} & optional
        if required_but_optional:
            problems.append(f"{name}: 必填字段在前端被标成可选 {sorted(required_but_optional)}")
    assert not problems, "\n".join(problems)


def test_every_response_and_request_model_of_the_api_exists_in_the_frontend():
    """接口总表里点名的模型（请求与响应）都要有前端类型。"""
    text = API_MD.read_text(encoding="utf-8")
    names = set(re.findall(r"`([A-Z][A-Za-z]+)`", "\n".join(l for l in text.splitlines() if l.startswith("| ") and "/api" in l)))
    ts = set(_ts_interfaces())
    # query 模型与 McpServerToggle 在客户端以内联参数形式出现，其余必须有 interface
    inline_ok = {"CategoryStatsQuery", "DraftListQuery", "McpToolListQuery", "McpServerToggle", "AgentEvent"}
    missing = {n for n in names if hasattr(schemas, n) and n not in ts and n not in inline_ok}
    assert not missing, f"前端缺少类型：{sorted(missing)}"


def _source_files() -> list[Path]:
    return [p for p in SRC.rglob("*") if p.suffix in {".ts", ".tsx"} and ".test." not in p.name]


def test_frontend_security_rules():
    code = {p: p.read_text(encoding="utf-8") for p in _source_files()}
    assert code, "找不到前端源码"
    joined = "\n".join(code.values())
    assert "dangerouslySetInnerHTML" not in joined, "不得把邮件内容当 HTML 注入页面"
    assert "innerHTML" not in re.sub(r"//.*", "", joined)
    assert "sessionStorage" not in joined, "API Key 等敏感信息不能被前端持久化"
    # localStorage 只允许布局偏好（列宽 / 折叠）使用，且仅限 store/layout.ts 一个文件
    allowed = SRC / "store" / "layout.ts"
    users = [p for p, text in code.items() if "localStorage" in text]
    assert users == [allowed], f"localStorage 只能由 store/layout.ts 使用：{users}"
    layout_code = code[allowed].lower()
    for word in ("api_key", "apikey", "token", "password", "secret", "email"):
        assert word not in layout_code, f"布局存储里不能出现敏感字段：{word}"
    assert re.search(r'<iframe[^>]*sandbox=""', joined), "HTML 原文必须放进无权限沙箱 iframe"
    assert not re.search(r"https?://[^\"'`\s]*/api", joined), "前端必须用相对路径 /api 访问后端，不能写死主机与端口"
    assert "eval(" not in joined and "new Function(" not in joined


def test_built_bundle_references_existing_assets():
    index = DIST / "index.html"
    if not index.is_file():
        pytest.skip("frontend/dist 尚未构建")
    html = index.read_text(encoding="utf-8")
    refs = re.findall(r'(?:src|href)="(/assets/[^"]+)"', html)
    assert refs, "index.html 没有引用任何构建产物"
    for ref in refs:
        assert (DIST / ref.lstrip("/")).is_file(), f"缺少 {ref}"

"""Notion REST API 얇은 래퍼 (표준 라이브러리만 사용)."""
import json
import time
import urllib.error
import urllib.request

import config

API = "https://api.notion.com/v1"


class NotionError(Exception):
    pass


def _req(method: str, path: str, body: dict | None = None, retries: int = 3, token: str | None = None):
    data = json.dumps(body).encode() if body is not None else None
    for attempt in range(retries + 1):
        req = urllib.request.Request(
            API + path, data=data, method=method,
            headers={"Authorization": f"Bearer {token or config.NOTION_TOKEN()}",
                     "Notion-Version": config.NOTION_VERSION(),
                     "Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(req, timeout=15) as r:
                raw = r.read()
                return json.loads(raw) if raw else {}
        except urllib.error.HTTPError as e:
            # 429(요청 한도 초과)·5xx 는 잠깐 쉬고 재시도, 나머지는 바로 실패
            if (e.code == 429 or e.code >= 500) and attempt < retries:
                time.sleep(float(e.headers.get("Retry-After", 1 + attempt)))
                continue
            raise NotionError(f"{method} {path} -> {e.code}: {e.read()[:300]!r}") from e


def list_children(block_id: str, token: str | None = None) -> list[dict]:
    results, cursor = [], None
    while True:
        q = f"?page_size=100" + (f"&start_cursor={cursor}" if cursor else "")
        out = _req("GET", f"/blocks/{block_id}/children{q}", token=token)
        results += out.get("results", [])
        if not out.get("has_more"):
            return results
        cursor = out["next_cursor"]


def append_children(block_id: str, children: list[dict], after: str | None = None) -> list[dict]:
    """after 를 주면 그 블록 바로 뒤에 넣는다 (카테고리 위치 유지용)."""
    body = {"children": children}
    if after:
        body["after"] = after
    out = _req("PATCH", f"/blocks/{block_id}/children", body)
    return out.get("results", [])


def get_block(block_id: str) -> dict:
    return _req("GET", f"/blocks/{block_id}")


def update_block(block_id: str, payload: dict) -> dict:
    return _req("PATCH", f"/blocks/{block_id}", payload)


def delete_block(block_id: str) -> None:
    _req("DELETE", f"/blocks/{block_id}")


def recently_edited_pages(limit: int = 60, token: str | None = None) -> list[dict]:
    """연동에 공유된 페이지를 최근 수정 순으로 (검색 API는 무료). token 으로 워크스페이스를 고른다."""
    results, cursor = [], None
    while len(results) < limit:
        body = {"filter": {"property": "object", "value": "page"},
                "sort": {"direction": "descending", "timestamp": "last_edited_time"},
                "page_size": min(20, limit - len(results))}
        if cursor:
            body["start_cursor"] = cursor
        out = _req("POST", "/search", body, token=token)
        results += out.get("results", [])
        if not out.get("has_more"):
            break
        cursor = out["next_cursor"]
    return results


def page_title(page: dict) -> str:
    for prop in page.get("properties", {}).values():
        if prop.get("type") == "title":
            return "".join(t.get("plain_text", "") for t in prop["title"])
    return "(제목 없음)"


def page_text(page_id: str, max_chars: int = 6000, max_depth: int = 3, token: str | None = None) -> str:
    """페이지 본문을 평문으로. 토큰 절약을 위해 max_chars 에서 자른다."""
    lines: list[str] = []
    size = 0

    def walk(block_id: str, depth: int):
        nonlocal size
        for b in list_children(block_id, token=token):
            if size >= max_chars:
                return
            t = b["type"]
            body = b.get(t, {})
            if t == "child_page":
                lines.append(f"[하위 페이지] {body.get('title', '')}")
                continue  # 하위 페이지는 따로 수정 시각이 있으니 따로 분석된다
            if "rich_text" in body:
                text = "".join(x.get("plain_text", "") for x in body["rich_text"])
                if t == "to_do":
                    text = ("[x] " if body.get("checked") else "[ ] ") + text
                if text.strip():
                    lines.append("  " * depth + text)
                    size += len(text)
            elif t == "table_row":
                cells = [" ".join(x.get("plain_text", "") for x in c) for c in body.get("cells", [])]
                lines.append("  " * depth + " | ".join(cells))
                size += sum(map(len, cells))
            if b.get("has_children") and depth < max_depth:
                walk(b["id"], depth + 1)

    walk(page_id, 0)
    return "\n".join(lines)[:max_chars]

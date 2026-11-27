"""Claude API 호출 (표준 라이브러리만 사용). 키가 없거나 실패하면 None."""
import json
import urllib.request

import config


def enabled() -> bool:
    return bool(config.ANTHROPIC_API_KEY())


def ask(prompt: str, max_tokens: int = 1500, timeout: int = 30) -> str | None:
    """max_tokens 에는 모델의 생각(thinking) 토큰도 포함된다 → 답이 잘리지 않게 넉넉히.
    날짜 해석·완료 판단 같은 단순 판단이라 effort 는 low (생각을 짧게 → 비용·지연 감소)."""
    if not enabled():
        return None
    body = json.dumps({
        "model": config.ANTHROPIC_MODEL(),
        "max_tokens": max_tokens,
        "output_config": {"effort": "low"},
        "messages": [{"role": "user", "content": prompt}],
    }).encode()
    req = urllib.request.Request(
        "https://api.anthropic.com/v1/messages", data=body, method="POST",
        headers={"x-api-key": config.ANTHROPIC_API_KEY(),
                 "anthropic-version": "2023-06-01",
                 "content-type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            out = json.loads(r.read())
        return "".join(c.get("text", "") for c in out.get("content", []))
    except Exception as e:  # LLM은 보조 수단 — 실패해도 본 기능은 계속
        print(f"[llm] request failed: {e}")
        return None


def ask_json(prompt: str, **kw):
    raw = ask(prompt, **kw)
    if not raw or "{" not in raw:
        return None
    try:
        return json.loads(raw[raw.index("{"): raw.rindex("}") + 1])
    except ValueError:
        print(f"[llm] not json: {raw[:200]}")
        return None

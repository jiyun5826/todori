"""Discord Interactions 엔드포인트 (API Gateway -> 이 Lambda).

디스코드는 3초 안에 응답이 없으면 실패 처리한다. 노션 API + LLM 은 그보다 오래 걸릴 수 있어서
  1) 서명 검증 후 바로 '처리 중'(지연 응답)으로 답하고
  2) 같은 함수를 비동기(Event)로 다시 호출해 실제 작업을 한 뒤
  3) 원래 메시지를 결과로 수정한다.
"""
import base64
import json

from nacl.exceptions import BadSignatureError
from nacl.signing import VerifyKey

import config

# 디스코드 3초 제한: boto3 import·클라이언트 생성(약 2~3초)을 요청 처리 중이 아니라
# Lambda 초기화 단계에서 미리 해 둔다. (테스트 환경엔 boto3 가 없어도 됨)
try:
    import boto3
    _LAMBDA = boto3.client("lambda")
except Exception:  # noqa: BLE001 — 로컬 테스트 등
    _LAMBDA = None

PING, COMMAND, COMPONENT, AUTOCOMPLETE = 1, 2, 3, 4
R_PONG, R_MESSAGE, R_DEFERRED, R_DEFERRED_UPDATE, R_AUTOCOMPLETE = 1, 4, 5, 6, 8
EPHEMERAL = 64


def _resp(obj: dict, status: int = 200) -> dict:
    return {"statusCode": status, "headers": {"Content-Type": "application/json"},
            "body": json.dumps(obj, ensure_ascii=False)}


def verify(headers: dict, body: str) -> bool:
    sig, ts = headers.get("x-signature-ed25519"), headers.get("x-signature-timestamp")
    if not sig or not ts:
        return False
    try:
        VerifyKey(bytes.fromhex(config.DISCORD_PUBLIC_KEY())).verify((ts + body).encode(), bytes.fromhex(sig))
        return True
    except (BadSignatureError, ValueError):
        return False


def _user_id(data: dict) -> str | None:
    return ((data.get("member") or {}).get("user") or data.get("user") or {}).get("id")


def _options(data: dict) -> dict:
    return {o["name"]: o.get("value") for o in data.get("data", {}).get("options", [])}


def handler(event, context):
    if event.get("worker"):  # 2단계: 비동기로 다시 불린 경우
        return worker(event["interaction"])

    headers = {k.lower(): v for k, v in (event.get("headers") or {}).items()}
    body = event.get("body") or ""
    if event.get("isBase64Encoded"):
        body = base64.b64decode(body).decode()
    if not verify(headers, body):
        return _resp({"error": "invalid signature"}, 401)

    data = json.loads(body)
    kind = data.get("type")
    if kind == PING:
        return _resp({"type": R_PONG})
    if _user_id(data) != config.DISCORD_USER_ID():
        return _resp({"type": R_MESSAGE, "data": {"content": "이 봇은 주인만 쓸 수 있어요 🙂", "flags": EPHEMERAL}})
    if kind == AUTOCOMPLETE:
        return _resp({"type": R_AUTOCOMPLETE, "data": {"choices": autocomplete(data)}})
    if kind in (COMMAND, COMPONENT):
        _LAMBDA.invoke(
            FunctionName=context.function_name, InvocationType="Event",
            Payload=json.dumps({"worker": True, "interaction": data}).encode())
        return _resp({"type": R_DEFERRED if kind == COMMAND else R_DEFERRED_UPDATE})
    return _resp({"error": "unknown interaction"}, 400)


def autocomplete(data: dict) -> list[dict]:
    import todos
    typed, focused = "", ""
    opts = {o["name"]: o.get("value") for o in data["data"].get("options", [])}
    for o in data["data"].get("options", []):
        if o.get("focused"):
            typed, focused = str(o.get("value", "")), o["name"]
    if focused == "category":  # 고른 구역의 기존 카테고리 목록
        names = [c for c in todos.categories(opts.get("type") or "now") if typed in c]
        if typed and typed not in names:
            names.insert(0, typed)  # 새 카테고리도 그대로 쓸 수 있게
        return [{"name": c[:100], "value": c[:100]} for c in names[:25]]
    items = [t for t in todos.active() if typed in t.title]
    items.sort(key=lambda t: (t.due is None, t.due or t.registered))
    # value 는 제목 자체 (블록 ID 는 '마감 지남' 이동 때 바뀌어서 쓰면 안 됨)
    return [{"name": (f"{t.title} ({t.d_label(todos.today_kst())})")[:100], "value": t.title[:100]}
            for t in items[:25]]


def worker(data: dict):
    """한 인터랙션은 한 번만 처리한다 (Lambda 비동기 재시도·중복 호출로 할 일이 여러 번 등록되는 것 방지)."""
    import discord_api
    import store
    key = f"ia#{data.get('id', '')}"
    if data.get("id") and store.get(key):
        print(f"[worker] skip duplicate {key}")
        return
    if data.get("id"):
        store.put(key, ttl_days=1)
    token = data["token"]
    try:
        if data["type"] == COMPONENT and data["data"]["custom_id"].startswith("pick:done"):
            content, components = on_done_pick((data["data"].get("values") or [""])[0])
            discord_api.edit_original(token, content, components)
        elif data["type"] == COMPONENT:
            content, components = on_button(data["data"]["custom_id"])
            discord_api.edit_original(token, content, components)
        elif data["data"]["name"] == "todo":  # 자연어 → 등록·목록은 바로, 수정·완료는 확인 버튼
            import nlp
            content, components = nlp.handle(str(_options(data).get("text", "")))
            discord_api.edit_original(token, content, components)
        elif data["data"]["name"] == "list":
            discord_api.edit_original(token, *list_message())
        else:
            discord_api.edit_original(token, on_command(data["data"]["name"], _options(data)))
    except Exception as e:
        print(f"[worker] error: {e!r}")
        try:  # 오류 알림도 실패할 수 있음 (예: 디스코드가 이미 시간 초과 처리) → 예외를 밖으로 던지지 않음
            discord_api.edit_original(token, f"⚠️ 처리 중 오류가 났어요: {str(e)[:300]}")
        except Exception as e2:  # noqa: BLE001
            print(f"[worker] could not report error: {e2!r}")


SECTION = {"now": "🔥 지금 할 일", "must": "📌 해야 할 일", "wish": "💭 하고 싶은 일"}


def on_command(name: str, opts: dict) -> str:
    import reports
    import todos
    today = todos.today_kst()
    if name in ("add", "wish"):
        kind = "wish" if name == "wish" else (opts.get("type") or "now")
        t = todos.add(str(opts.get("text", "")), kind, today, category=str(opts.get("category") or ""))
        due = f"마감 {todos.md(t.due)} ({t.d_label(today)})" if t.due else "마감 없음"
        where = SECTION[t.kind] + (f" › {t.category}" if t.category else "")
        return f"✅ 등록: **{t.title}** · {due} · {where}"
    if name == "list":
        return reports.listing(todos.active(today), today)
    if name == "done":
        t = todos.complete(str(opts.get("item", "")), today)
        return f"🎉 완료: **{t.title}** (내일 아침에 보관함으로 정리돼요)" if t else "그 할 일을 못 찾았어요 🤔 `/list`로 확인해 보세요."
    return f"모르는 명령어예요: {name}"


def list_message(note: str = "") -> tuple:
    """목록 Embed + 완료 드롭다운."""
    import reports
    import todos
    today = todos.today_kst()
    items = todos.active(today)
    return reports.listing(items, today, note), reports.done_menu(items)


def on_done_pick(title: str) -> tuple:
    """드롭다운에서 고른 할 일을 완료 처리하고, 목록을 새로 그려서 돌려준다."""
    import todos
    t = todos.complete(title)
    note = f"🎉 완료: **{t.title}**" if t else f"🤔 **{title}** 을(를) 못 찾았어요 (이미 완료됐을 수도)"
    return list_message(note)


def on_button(custom_id: str) -> tuple[str, list]:
    from datetime import date

    import autodetect
    import store
    import todos
    kind, answer, sid = custom_id.split(":", 2)
    if kind == "to":
        import nlp
        return nlp.on_button(answer, sid), []
    sugg = store.get(f"sugg#{sid}")
    if not sugg:
        return "이 제안은 만료됐어요 (14일 지남).", []
    title = sugg["title"]
    if kind == "miss":  # 놓친 할 일 제안
        if answer == "add":
            due = date.fromisoformat(sugg["due"]) if sugg.get("due") else None
            t = todos.add(title, "now", due=due)
            when = f" · 마감 {todos.md(t.due)}" if t.due else ""
            return f"🔥 지금 할 일에 추가했어요: **{t.title}**{when}", []
        return f"👌 **{title}** — 무시할게요. 이 페이지에서는 다시 안 물어요.", []
    if answer == "yes":
        t = todos.complete(title)
        return (f"🎉 완료 처리했어요: **{title}**" if t
                else f"**{title}**은(는) 이미 완료됐거나 없어요."), []
    autodetect.snooze(title, sugg["page_id"])
    return f"👌 **{title}** — 알겠어요, 이 페이지에서는 {autodetect.NOPE_DAYS}일 동안 다시 안 물어볼게요.", []

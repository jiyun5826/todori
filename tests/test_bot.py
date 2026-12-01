"""리포트 / 디스코드 인터랙션 / 자동 감지 테스트."""
import json
from datetime import date

import pytest
from nacl.signing import SigningKey

import autodetect
import interactions
import llm
import notion
import reports
import todos
from conftest import utc

FRI = date(2026, 11, 27)
SUN = date(2026, 11, 29)


def txt(e):
    return "\n".join([e["title"], e["description"], e["footer"]["text"]])


def T(title, due=None, reg=date(2026, 11, 20), container="must", checked=False, done=None):
    return todos.Todo("x", container, title, due, reg, checked, done)


# ---------- reports ----------

def test_morning_sections():
    msg = txt(reports.morning([T("k6", date(2026, 11, 25), container="overdue"),
                           T("과제", FRI), T("발표", date(2026, 11, 29)),
                           T("블로그"), T("이미 끝", FRI, checked=True)], FRI, archived_yesterday=2))
    assert "🚨 **마감 지남 (1)**\n• k6 · 11/25 (D+2)" in msg
    assert "📌 **오늘 마감 (1)**\n• 과제" in msg
    assert "발표 · 11/29 (D-2)" in msg
    assert "**마감 없이 3일 넘게 그대로 (1)**\n블로그" in msg
    assert "이미 끝" not in msg
    assert "어제 완료 2개" in msg


def test_evening_none_when_nothing_due():
    assert reports.evening([T("블로그")], FRI) is None
    assert "내일 마감" in reports.evening([T("스페인어", date(2026, 11, 28))], FRI)


def test_weekly():
    msg = txt(reports.weekly([T("k6", date(2026, 11, 25)), T("시험", date(2026, 12, 1))],
                             [T("과제", checked=True, done=date(2026, 11, 26))], SUN))
    assert "11/23~11/29" in msg and "완료 1개**\n• 과제" in msg
    assert "k6 · 4일 지남" in msg and "12/1 (화) 시험" in msg


# ---------- interactions ----------

@pytest.fixture
def signed(monkeypatch):
    key = SigningKey.generate()
    monkeypatch.setenv("DISCORD_PUBLIC_KEY", key.verify_key.encode().hex())
    monkeypatch.setenv("DISCORD_USER_ID", "me")

    def make(payload, tamper=False):
        body = json.dumps(payload)
        ts = "1700000000"
        sig = key.sign((ts + body).encode()).signature.hex()
        return {"headers": {"X-Signature-Ed25519": sig, "X-Signature-Timestamp": ts},
                "body": body + (" " if tamper else "")}
    return make


def test_ping(signed):
    out = interactions.handler(signed({"type": 1}), None)
    assert out["statusCode"] == 200 and json.loads(out["body"]) == {"type": 1}


def test_bad_signature_rejected(signed):
    assert interactions.handler(signed({"type": 1}, tamper=True), None)["statusCode"] == 401


def test_stranger_blocked(signed):
    out = interactions.handler(signed({"type": 2, "user": {"id": "someone"}, "data": {"name": "list"}}), None)
    assert "주인만" in json.loads(out["body"])["data"]["content"]


def test_command_flow(fake):
    assert "스페인어 암기" in interactions.on_command("add", {"text": "내일까지 스페인어 암기"})
    assert "스페인어 암기" in str(interactions.on_command("list", {}))
    assert "완료" in interactions.on_command("done", {"item": "스페인어 암기"})


def test_button_yes_and_no(fake, fake_store):
    todos.add("사이 아키텍처 그리기", "must")
    fake_store["sugg#abc"] = {"title": "사이 아키텍처 그리기", "page_id": "p1"}
    msg, comps = interactions.on_button("sugg:no:abc")
    assert "7일 동안" in msg and comps == []
    assert autodetect.snoozed("사이 아키텍처 그리기", "p1", FRI)       # [아직] → 억제 키 저장
    msg, comps = interactions.on_button("sugg:yes:abc")
    assert "완료 처리" in msg and fake.children["c-must"][0]["to_do"]["checked"]
    assert "만료" in interactions.on_button("sugg:yes:zzz")[0]


# ---------- autodetect ----------

def test_autodetect_only_settled_changed_pages_and_suggests(monkeypatch, fake_store, dms):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    monkeypatch.setenv("MAX_PAGES_PER_SYNC", "5")
    monkeypatch.setenv("NOTION_TODO_PAGE_ID", "todo-page")
    fake_store["cursor#pages"] = {"value": "2026-11-27T00:00:00+00:00"}
    pages = [  # 최근 수정 순
        {"id": "editing", "last_edited_time": "2026-11-27T00:55:00.000Z", "properties": {}},
        {"id": "todo-page", "last_edited_time": "2026-11-27T00:20:00.000Z", "properties": {}},
        {"id": "aloc", "last_edited_time": "2026-11-27T00:10:00.000Z", "url": "u",
         "properties": {"t": {"type": "title", "title": [{"plain_text": "ALOC 3주차 보고서"}]}}},
        {"id": "old", "last_edited_time": "2026-11-26T23:00:00.000Z", "properties": {}},
    ]
    monkeypatch.setattr(notion, "recently_edited_pages", lambda token=None: pages)
    read = []
    monkeypatch.setattr(notion, "page_text", lambda pid, token=None: read.append(pid) or "정지윤(BE): 아키텍처 다이어그램 완성")
    monkeypatch.setattr(llm, "ask_json", lambda prompt, **kw: {
        "done": [{"todo": "사이 아키텍처 그리기", "evidence": "아키텍처 다이어그램 완성"}]})

    n = autodetect.run([T("사이 아키텍처 그리기"), T("스페인어 암기")], now=utc("2026-11-27T01:00:00"))
    assert n == 1
    assert read == ["aloc"]                     # 수정 중·할일 페이지·이미 본 페이지는 안 읽음
    assert "사이 아키텍처 그리기" in dms[0][0] and dms[0][1]  # 버튼 포함
    assert fake_store["cursor#pages"]["value"] == "2026-11-27T00:10:00.000Z"

    # 같은 페이지는 다시 바뀌기 전까지 분석 안 함 ([아직] 반복 방지)
    read.clear()
    autodetect.run([T("사이 아키텍처 그리기")], now=utc("2026-11-27T01:10:00"))
    assert read == []


def test_autodetect_reads_aloc_workspace_with_own_token_and_cursor(monkeypatch, fake_store, dms):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    monkeypatch.setenv("NOTION_TOKEN", "mine")
    monkeypatch.setenv("NOTION_ALOC_TOKEN", "aloc-tok")
    fake_store["cursor#pages"] = {"value": "2026-11-27T00:00:00+00:00"}
    fake_store["cursor#pages#aloc"] = {"value": "2026-11-27T00:00:00+00:00"}
    by_token = {
        "mine": [{"id": "cs", "last_edited_time": "2026-11-27T00:05:00.000Z", "properties": {}}],
        "aloc-tok": [{"id": "report", "last_edited_time": "2026-11-27T00:15:00.000Z", "url": "u",
                      "properties": {"t": {"type": "title", "title": [{"plain_text": "3주차 보고서"}]}}}],
    }
    monkeypatch.setattr(notion, "recently_edited_pages", lambda token=None: by_token[token])
    read = []
    monkeypatch.setattr(notion, "page_text", lambda pid, token=None: read.append((pid, token)) or "정지윤: 완료")
    monkeypatch.setattr(llm, "ask_json", lambda prompt, **kw: {
        "done": [{"todo": "보고서 쓰기", "evidence": "완료"}]} if "3주차" in prompt else {"done": []})

    n = autodetect.run([T("보고서 쓰기")], now=utc("2026-11-27T01:00:00"))
    assert n == 1
    assert read == [("cs", "mine"), ("report", "aloc-tok")]  # 각 페이지를 자기 워크스페이스 토큰으로 읽음
    assert fake_store["cursor#pages"]["value"] == "2026-11-27T00:05:00.000Z"
    assert fake_store["cursor#pages#aloc"]["value"] == "2026-11-27T00:15:00.000Z"


@pytest.fixture
def detect(monkeypatch, fake_store, dms):
    """알록 워크스페이스 하나에 페이지 하나가 있는 자동 감지 환경. answers 로 LLM 응답을 바꾼다."""
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    monkeypatch.setenv("NOTION_TOKEN", "mine")
    monkeypatch.setenv("NOTION_ALOC_TOKEN", "aloc-tok")
    monkeypatch.setattr(todos, "today_kst", lambda: FRI)
    monkeypatch.setattr(autodetect, "today_kst", lambda: FRI)
    env = {"pages": {"mine": [], "aloc-tok": []}, "answers": [], "read": []}

    def pages(token=None):
        if isinstance(env["pages"][token], Exception):
            raise env["pages"][token]
        return env["pages"][token]
    monkeypatch.setattr(notion, "recently_edited_pages", pages)
    monkeypatch.setattr(notion, "page_text", lambda pid, token=None: env["read"].append(pid) or "정지윤(BE): 내용")
    monkeypatch.setattr(llm, "ask_json", lambda prompt, **kw: env["answers"].pop(0) if env["answers"] else {"done": []})
    for ws in ("cursor#pages", "cursor#pages#aloc"):
        fake_store[ws] = {"value": "2026-11-27T00:00:00+00:00"}
    env["store"], env["dms"] = fake_store, dms
    return env


def page(pid, t):
    return {"id": pid, "last_edited_time": t, "url": "u",
            "properties": {"t": {"type": "title", "title": [{"plain_text": "ALOC 회의록"}]}}}


def test_snoozed_todo_not_sent_to_llm_again(detect, monkeypatch):
    autodetect.snooze("보고서 쓰기", "p1", FRI)
    seen = []
    monkeypatch.setattr(autodetect, "judge", lambda title, text, todos, want=False: seen.append([t.title for t in todos]) or {"done": [], "missing": []})
    detect["pages"]["aloc-tok"] = [page("p1", "2026-11-27T00:10:00.000Z")]
    autodetect.run([T("보고서 쓰기"), T("스페인어")], now=utc("2026-11-27T01:00:00"))
    assert seen == [["스페인어"]]            # [아직] 누른 할 일은 그 페이지에서 후보에서 빠짐


def test_llm_failure_holds_cursor(detect):
    detect["pages"]["aloc-tok"] = [page("p1", "2026-11-27T00:10:00.000Z")]
    detect["answers"] = [None]               # LLM 실패
    autodetect.run([T("a")], now=utc("2026-11-27T01:00:00"))
    assert detect["store"]["cursor#pages#aloc"]["value"] == "2026-11-27T00:00:00+00:00"  # 안 넘어감
    detect["answers"] = [{"done": []}]
    autodetect.run([T("a")], now=utc("2026-11-27T01:10:00"))
    assert detect["read"] == ["p1", "p1"]     # 다음 sync 에서 다시 분석
    assert detect["store"]["cursor#pages#aloc"]["value"] == "2026-11-27T00:10:00.000Z"


def test_workspace_error_isolated_and_warned_once(detect):
    detect["pages"]["aloc-tok"] = notion.NotionError("POST /search -> 401")
    detect["pages"]["mine"] = [page("m1", "2026-11-27T00:10:00.000Z")]
    autodetect.run([T("a")], now=utc("2026-11-27T01:00:00"))
    autodetect.run([T("a")], now=utc("2026-11-27T01:10:00"))
    assert detect["read"] == ["m1"]           # 내 노션은 계속 감지
    warns = [d for d in detect["dms"] if "읽기 실패" in d[0]]
    assert len(warns) == 1 and "알록" in warns[0][0]   # 경고는 하루 1번


def test_daily_llm_cap(detect, monkeypatch):
    monkeypatch.setenv("LLM_DAILY_CAP", "2")
    monkeypatch.setenv("MAX_PAGES_PER_SYNC", "5")
    detect["pages"]["aloc-tok"] = [page(f"p{i}", f"2026-11-27T00:1{i}:00.000Z") for i in range(3)]
    autodetect.run([T("a")], now=utc("2026-11-27T01:00:00"))
    assert detect["read"] == ["p0", "p1"]     # 하루 상한 2번에서 멈춤, p2 는 커서 뒤에 남음
    assert detect["store"]["cursor#pages#aloc"]["value"] == "2026-11-27T00:11:00.000Z"


def test_missing_todo_suggested_from_aloc_only_and_add_button(fake, detect, monkeypatch):
    detect["pages"]["mine"] = [page("m1", "2026-11-27T00:05:00.000Z")]
    detect["pages"]["aloc-tok"] = [page("p1", "2026-11-27T00:10:00.000Z")]
    prompts = []
    import llm as _llm
    answers = iter([{"done": []},
                    {"done": [], "missing": [{"title": "ERD 정리", "due": "2026-12-03", "evidence": "정지윤(BE): 12/3까지 ERD"}]}])
    monkeypatch.setattr(_llm, "ask_json", lambda prompt, **kw: prompts.append(prompt) or next(answers))
    n = autodetect.run([T("a")], now=utc("2026-11-27T01:00:00"))
    assert n == 1
    assert '"missing"' not in prompts[0] and '"missing"' in prompts[1]   # 내 노션에는 안 물음
    msg, comps = detect["dms"][-1]
    assert "ERD 정리" in msg and "12/3" in msg and "miss:add:" in str(comps)

    sid = str(comps).split("miss:add:")[1][:12]
    text, _ = interactions.on_button(f"miss:add:{sid}")
    assert "추가했어요" in text
    assert fake.lines("c-now") == ["ERD 정리 · 📅 2026-12-03 · 등록 11/27"]

    # 같은 페이지가 또 바뀌어도 같은 제안은 다시 안 보냄
    detect["pages"]["aloc-tok"] = [page("p1", "2026-11-27T00:40:00.000Z")]
    detect["pages"]["mine"] = []
    answers2 = iter([{"done": [], "missing": [{"title": "ERD 정리", "due": None, "evidence": "x"}]}])
    monkeypatch.setattr(_llm, "ask_json", lambda prompt, **kw: next(answers2))
    assert autodetect.run([T("a")], now=utc("2026-11-27T01:30:00")) == 0


def test_wish_not_nagged_in_morning_but_in_weekly():
    wish = todos.Todo("x", "wish", "기타 배우기", None, date(2026, 11, 10), False, kind="wish")
    must = T("블로그")
    assert "기타 배우기" not in txt(reports.morning([wish, must], FRI))
    assert "블로그" in txt(reports.morning([wish, must], FRI))
    assert "💭 **하고 싶은 일 (1)**" in txt(reports.weekly([wish], [], SUN))


def test_wish_command(fake, monkeypatch):
    monkeypatch.setattr(todos, "today_kst", lambda: FRI)
    assert "기타 배우기" in interactions.on_command("wish", {"text": "기타 배우기"})
    assert fake.lines("c-wish") == ["기타 배우기 · 등록 11/27"]


def test_autodetect_off_without_key(monkeypatch, fake_store):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    assert autodetect.run([T("a")]) == 0


def test_alerts_go_to_channel_when_set(monkeypatch):
    import discord_api
    calls = []
    monkeypatch.setattr(discord_api, "_req", lambda m, path, body=None, auth=True: calls.append((m, path)) or {"id": "dm1"})
    monkeypatch.setattr(discord_api, "_dm_channel", None)
    monkeypatch.setenv("DISCORD_CHANNEL_ID", "ch-todori")
    discord_api.send_dm("hi")
    assert calls == [("POST", "/channels/ch-todori/messages")]   # DM 채널을 만들지 않음

    calls.clear()
    monkeypatch.delenv("DISCORD_CHANNEL_ID")
    discord_api.send_dm("hi")
    assert calls == [("POST", "/users/@me/channels"), ("POST", "/channels/dm1/messages")]


def test_llm_request_uses_low_effort_and_room_for_thinking(monkeypatch):
    import io
    import urllib.request
    sent = {}

    class R(io.BytesIO):
        def __enter__(self): return self
        def __exit__(self, *a): pass

    def fake_urlopen(req, timeout=None):
        sent.update(json.loads(req.data))
        return R(json.dumps({"content": [{"type": "text", "text": "{}"}]}).encode())
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    llm.ask("hi")
    assert sent["output_config"] == {"effort": "low"}
    assert sent["max_tokens"] >= 1000          # 생각 토큰까지 들어가도 답이 안 잘리게


def test_worker_runs_each_interaction_once(fake, fake_store, monkeypatch):
    import discord_api
    edits = []
    monkeypatch.setattr(discord_api, "edit_original", lambda token, content, components=None: edits.append(content))
    monkeypatch.setattr(todos, "today_kst", lambda: FRI)
    data = {"id": "i1", "token": "t", "type": 2, "data": {"name": "add", "options": [{"name": "text", "value": "깃 배포"}]}}
    interactions.worker(data)
    interactions.worker(data)          # 같은 인터랙션 재시도
    assert fake.lines("c-now") == ["깃 배포 · 등록 11/27"]
    assert len(edits) == 1


def test_worker_error_report_failure_does_not_raise(fake, fake_store, monkeypatch):
    import discord_api
    def boom(*a, **k):
        raise RuntimeError("404 Unknown Webhook")
    monkeypatch.setattr(discord_api, "edit_original", boom)
    interactions.worker({"id": "i2", "token": "t", "type": 2, "data": {"name": "list"}})  # 예외 없이 끝나야 함


def test_list_two_columns_and_done_menu(fake, monkeypatch):
    monkeypatch.setattr(todos, "today_kst", lambda: FRI)
    now = todos.Todo("a", "now", "레쥬메 작성", None, FRI, False, kind="now", category="포트폴리오")
    must = todos.Todo("b", "must", "AI Practitioner", None, FRI, False, kind="must")
    wish = todos.Todo("c", "wish", "기타", None, FRI, False, kind="wish")
    late = todos.Todo("d", "overdue", "k6", date(2026, 11, 25), FRI, False)
    es = reports.listing([now, must, wish, late], FRI)
    assert [e["color"] for e in es] == [reports.RED, reports.BLUE, reports.GRAY]
    assert [f["inline"] for f in es[1]["fields"]] == [True, True]
    assert "__포트폴리오__\n• 레쥬메 작성" in es[1]["fields"][0]["value"]
    menu = reports.done_menu([now, must])
    assert len(menu) == 1 and [o["value"] for o in menu[0]["components"][0]["options"]] == ["레쥬메 작성", "AI Practitioner"]
    many = [todos.Todo(str(i), "now", f"일{i}", None, FRI, False, kind="now") for i in range(26)] + [must]
    assert len(reports.done_menu(many)) == 2


def test_done_pick_completes_and_redraws(fake, monkeypatch):
    monkeypatch.setattr(todos, "today_kst", lambda: FRI)
    interactions.on_command("add", {"text": "스페인어 암기"})
    embed, menu = interactions.on_done_pick("스페인어 암기")
    assert "🎉 완료: **스페인어 암기**" in str(embed)

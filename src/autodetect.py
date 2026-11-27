"""자동 완료 감지 + (알록) 놓친 할 일 제안 — 최근 바뀐 노션 페이지를 읽고 DM으로 제안.

비용 제어 (설계 결정):
  1) 노션 검색 API(무료)로 '최근 수정 순' 페이지를 받아서
  2) 지난번 확인 이후 바뀌었고 + 수정이 EDIT_SETTLE_MINUTES 분 이상 멈춘 페이지만
  3) sync 한 번에 MAX_PAGES_PER_SYNC 개, 하루 LLM_DAILY_CAP 번까지만 LLM 에 보낸다.
  페이지 하나당 LLM 1회 — 완료 판단과 놓친 할 일 찾기를 한 번에 묻는다.

실패 처리:
  - LLM 실패 → 그 페이지 직전에서 커서를 멈춘다 (다음 sync 에서 다시 분석)
  - 워크스페이스 하나가 노션 에러 → 그 워크스페이스만 건너뛰고, 하루 1번만 DM 경고

참고: 노션 검색 API는 '제목'만 검색해서, 할 일 제목으로 검색하면 'ALOC 3주차 보고서' 같은
페이지를 못 찾는다. 그래서 '제목 검색' 대신 '바뀐 페이지 → 관련 할 일 찾기' 방향으로 뒤집었다.
"""
import hashlib
import uuid
from datetime import date, datetime, timedelta, timezone

import config
import discord_api
import llm
import notion
import store
from dateparse import today_kst
from todos import Todo, md

CURSOR_KEY = "cursor#pages"
NOPE_DAYS = 7          # [아직]/[무시] 후 같은 (할 일, 페이지) 를 다시 묻지 않는 기간
MISS_PER_SYNC = 3      # 놓친 할 일 제안: sync 당 최대
MISS_PER_DAY = 5       # 놓친 할 일 제안: 하루 최대
MISSING_WORKSPACES = {"aloc"}  # 놓친 할 일은 담당이 명확한 알록에서만 (내 노션은 나중 목표)


def _ts(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def _cursor_key(ws: str) -> str:
    return CURSOR_KEY if ws == "main" else f"{CURSOR_KEY}#{ws}"  # main 은 기존 키 그대로


def _h(*parts: str) -> str:
    return hashlib.sha1("|".join(p.strip() for p in parts).encode()).hexdigest()[:16]


# ---------- 억제 키 / 카운터 ----------

def nope_key(title: str, page_id: str) -> str:
    return f"nope#{_h(title, page_id.replace('-', ''))}"


def snooze(title: str, page_id: str, today: date | None = None) -> None:
    until = (today or today_kst()) + timedelta(days=NOPE_DAYS)
    store.put(nope_key(title, page_id), ttl_days=NOPE_DAYS + 2, until=until.isoformat())


def snoozed(title: str, page_id: str, today: date) -> bool:
    item = store.get(nope_key(title, page_id))  # DynamoDB TTL 삭제는 늦을 수 있어서 날짜로 직접 확인
    return bool(item) and date.fromisoformat(item["until"]) > today


def _count(name: str, today: date) -> int:
    item = store.get(f"{name}#{today.isoformat()}")
    return int(item["n"]) if item else 0


def _bump(name: str, today: date) -> None:
    store.put(f"{name}#{today.isoformat()}", ttl_days=3, n=_count(name, today) + 1)


# ---------- 페이지 고르기 ----------

def changed_pages(now: datetime, ws: str = "main", token: str | None = None) -> tuple[list[dict], str]:
    """(분석할 페이지들, 새 커서). 커서 = 이 워크스페이스에서 여기까지 확인했다는 last_edited_time."""
    saved = store.get(_cursor_key(ws))
    cursor = _ts(saved["value"]) if saved else now - timedelta(hours=6)
    settle = now - timedelta(minutes=config.EDIT_SETTLE_MINUTES())
    skip = {config.TODO_PAGE_ID().replace("-", "")}  # 할 일 페이지 자신은 봇이 계속 고치니까 제외

    pages = []
    for p in notion.recently_edited_pages(token=token):
        edited = _ts(p["last_edited_time"])
        if edited <= cursor:
            break  # 최근 수정 순이라 여기부터는 다 확인한 것
        if edited > settle or p["id"].replace("-", "") in skip:
            continue  # 아직 수정 중일 수 있음 → 다음 번에
        pages.append(p)
    pages.sort(key=lambda p: p["last_edited_time"])  # 오래된 것부터 처리해야 커서가 안 건너뜀
    return pages, cursor.isoformat()


# ---------- LLM 판단 ----------

def judge(page_title: str, text: str, todos: list[Todo], want_missing: bool = False) -> dict | None:
    """{"done": [...], "missing": [...]} — LLM 실패면 None ('없음'과 구분해야 커서를 멈출 수 있음)."""
    listing = "\n".join(f"- {t.title} (등록 {md(t.registered)})" for t in todos) or "(없음)"
    missing_rule = (
        '- "missing": 페이지에 사용자 이름과 함께 사용자가 해야 할 일이 적혀 있는데 '
        "[열린 할 일]에 없는 것. 담당이 사용자라고 분명하고 아직 안 끝난 것만. "
        "마감이 적혀 있으면 YYYY-MM-DD, 없으면 null.\n" if want_missing else "")
    shape = ('{"done": [{"todo": "할 일 제목 그대로", "evidence": "근거 한 줄"}], '
             '"missing": [{"title": "짧은 할 일 제목", "due": "YYYY-MM-DD 또는 null", "evidence": "근거 한 줄"}]}'
             if want_missing else '{"done": [{"todo": "할 일 제목 그대로", "evidence": "근거 한 줄"}]}')
    data = llm.ask_json(
        f"너는 할 일 도우미다. 사용자 이름: {config.OWNER_NAMES()}\n"
        "아래 노션 페이지를 보고 판단하라.\n"
        '- "done": 사용자의 [열린 할 일] 중 이 페이지에 \'이미 끝냈다\'는 명확한 근거가 있는 것만.\n'
        "- 페이지에 여러 사람 몫이 있으면 사용자 이름이 붙은 부분만 근거로 본다.\n"
        "- 계획·예정·TODO·체크 안 된 항목은 완료 근거가 아니다. 애매하면 고르지 마라.\n"
        f"{missing_rule}"
        f"- JSON으로만 답: {shape}\n\n"
        f"[열린 할 일]\n{listing}\n\n[페이지 제목] {page_title}\n[페이지 내용]\n{text}",
        max_tokens=2000,
    )
    if not isinstance(data, dict):
        return None
    return {"done": data.get("done") or [], "missing": data.get("missing") or []}


# ---------- DM ----------

def _new_sugg(**attrs) -> str:
    sid = uuid.uuid4().hex[:12]  # 버튼 custom_id 는 100자 제한 → 짧은 키로 저장
    store.put(f"sugg#{sid}", ttl_days=14, **attrs)
    return sid


def suggest(t: Todo, page: dict, evidence: str) -> None:
    sid = _new_sugg(title=t.title, page_id=page["id"])
    discord_api.send_dm(
        f"🤔 **{t.title}** — 끝난 것 같아요!\n"
        f"> {evidence[:300]}\n"
        f"근거 페이지: {notion.page_title(page)} ({page.get('url', '')})",
        components=discord_api.buttons(("완료", f"sugg:yes:{sid}", 3), ("아직", f"sugg:no:{sid}", 2)),
    )


def suggest_missing(title: str, due: str | None, page: dict, evidence: str) -> None:
    sid = _new_sugg(title=title, due=due or "", page_id=page["id"])
    when = f" · 📅 {md(date.fromisoformat(due))}" if due else ""
    discord_api.send_dm(
        f"📝 **{title}**{when} — 할 일에 없어요\n"
        f"> {evidence[:300]}\n"
        f"근거 페이지: {notion.page_title(page)} ({page.get('url', '')})",
        components=discord_api.buttons(("할 일로 추가", f"miss:add:{sid}", 3), ("무시", f"miss:no:{sid}", 2)),
    )


def _valid_due(s) -> str | None:
    try:
        return date.fromisoformat(str(s)).isoformat()
    except ValueError:
        return None


def warn_once(ws: str, err: Exception, today: date) -> None:
    key = f"warn#{ws}#{today.isoformat()}"
    if store.get(key):
        return
    store.put(key, ttl_days=3, msg=str(err)[:200])
    name = {"aloc": "알록 노션", "main": "내 노션"}.get(ws, ws)
    discord_api.send_dm(f"⚠️ {name} 읽기 실패 — integration 연결을 확인해 주세요.\n> {str(err)[:200]}")


# ---------- 실행 ----------

def run(open_todos: list[Todo], now: datetime | None = None) -> int:
    """보낸 제안 개수를 돌려준다. 워크스페이스(내 노션, 알록 노션)마다 커서를 따로 둔다."""
    if not llm.enabled():
        return 0
    now = now or datetime.now(timezone.utc)
    today = today_kst()
    budget = config.MAX_PAGES_PER_SYNC()  # sync 당, 워크스페이스 합산
    sent, miss_sent = 0, 0
    remaining = list(open_todos)

    for ws, token in config.watch_workspaces():
        want_missing = ws in MISSING_WORKSPACES
        if not remaining and not want_missing:
            continue
        try:
            pages, cursor = changed_pages(now, ws, token)
            for page in pages:
                if budget == 0 or _count("llm", today) >= config.LLM_DAILY_CAP():
                    break  # 커서를 여기까지만 옮기면 남은 페이지는 다음 sync / 다음 날 이어서
                text = notion.page_text(page["id"], token=token)
                if text.strip():
                    budget -= 1
                    _bump("llm", today)
                    candidates = [t for t in remaining if not snoozed(t.title, page["id"], today)]
                    result = judge(notion.page_title(page), text, candidates, want_missing)
                    if result is None:
                        break  # LLM 실패: 커서를 이 페이지 직전에 멈춰 다음 sync 에서 다시 분석
                    by_title = {t.title: t for t in candidates}
                    for item in result["done"]:
                        t = by_title.get(str(item.get("todo", "")).strip())
                        if t and t in remaining:
                            suggest(t, page, str(item.get("evidence", "")))
                            remaining.remove(t)  # 같은 할 일을 한 번에 두 번 제안하지 않음
                            sent += 1
                    for item in result["missing"] if want_missing else []:
                        title = str(item.get("title", "")).strip()
                        if (not title or miss_sent >= MISS_PER_SYNC
                                or _count("miss", today) >= MISS_PER_DAY
                                or snoozed(title, page["id"], today)):
                            continue
                        suggest_missing(title, _valid_due(item.get("due")), page, str(item.get("evidence", "")))
                        snooze(title, page["id"], today)  # 다음 수정 때 같은 제안을 또 보내지 않음
                        _bump("miss", today)
                        miss_sent += 1
                        sent += 1
                cursor = page["last_edited_time"]
            store.put(_cursor_key(ws), value=cursor)
        except notion.NotionError as e:  # 워크스페이스 하나가 끊겨도 나머지는 계속
            print(f"[autodetect] {ws}: {e}")
            warn_once(ws, e, today)
    return sent

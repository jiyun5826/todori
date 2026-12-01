"""/todo — 자연어 한 줄을 등록·수정·완료·목록으로 바꾼다.

LLM 은 '무엇을 할지(계획)'만 JSON 으로 정하고, 실행은 코드가 한다.
  - 등록·목록: 바로 실행 (잘못 들어가도 지우면 그만)
  - 수정·완료: 대상과 바뀔 내용을 보여 주고 [적용]/[취소] 버튼으로 확인
    (LLM 이 이름이 비슷한 다른 할 일을 고르는 실수를 사람이 막는다)
"""
import uuid
from datetime import date

import discord_api
import llm
import reports
import store
import todos
from todos import md

WD = "월화수목금토일"
SECTION = {"now": "🔥 지금 할 일", "must": "📌 해야 할 일", "wish": "💭 하고 싶은 일"}


def _prompt(text: str, open_todos: list, cats: dict, today: date) -> str:
    listing = "\n".join(
        f"- {t.title} | 구역={t.kind} | 카테고리={t.category or '-'} | 마감={t.due.isoformat() if t.due else '-'}"
        for t in open_todos) or "(없음)"
    cat_lines = "\n".join(f"- {k}: {', '.join(v) or '(없음)'}" for k, v in cats.items())
    return (
        f"너는 할 일 봇의 명령 해석기다. 오늘은 {today.isoformat()} ({WD[today.weekday()]}요일), 한국 시간.\n"
        "사용자 문장을 아래 중 하나의 계획으로 바꿔 JSON 으로만 답하라.\n"
        '1) 등록: {"action":"add","title":"짧은 할 일 제목(날짜 표현 제외)","due":"YYYY-MM-DD 또는 null",'
        '"kind":"now|must|wish","category":"카테고리 또는 null","new_category":false}\n'
        '2) 수정: {"action":"edit","target":"[열린 할 일]의 제목 그대로","title":"새 제목 또는 null",'
        '"due":"YYYY-MM-DD, 마감을 없애면 \\"none\\", 안 바꾸면 null","kind":"now|must|wish 또는 null",'
        '"category":"새 카테고리 또는 null","new_category":false}\n'
        '3) 완료: {"action":"done","target":"[열린 할 일]의 제목 그대로"}\n'
        '4) 목록: {"action":"list"}\n'
        '5) 모르겠음: {"action":"unknown","reason":"짧게"}\n'
        "규칙:\n"
        "- kind: 기본 now(지금 할 일). 자격증·공부처럼 길게 가는 일이라고 사용자가 말하면 must(해야 할 일). "
        "'~하고 싶다', '언젠가' 같은 바람이면 wish(하고 싶은 일).\n"
        "- category: 그 구역의 [카테고리] 중 내용상 가장 맞는 것. 맞는 게 없으면 null. "
        "사용자가 카테고리 이름을 직접 말했을 때만 목록에 없는 이름을 쓰고 new_category=true. wish 는 항상 null.\n"
        "- target 은 반드시 [열린 할 일] 목록의 제목을 글자 그대로. 해당하는 게 없거나 둘 이상이 애매하면 unknown.\n"
        "- '금요일'처럼 요일만 말하면 오늘 이후 가장 가까운 그 요일.\n\n"
        f"[카테고리]\n{cat_lines}\n\n[열린 할 일]\n{listing}\n\n[사용자 문장]\n{text}"
    )


def _date(v) -> date | None | str:
    """'none' → None(마감 삭제), 날짜 문자열 → date, 그 외 → 'keep'."""
    if v in (None, "", "null"):
        return "keep"
    if str(v).lower() == "none":
        return None
    try:
        return date.fromisoformat(str(v)[:10])
    except ValueError:
        return "keep"


def _category(plan: dict, kind: str, cats: dict) -> str | None:
    c = (plan.get("category") or "").strip()
    if not c or kind not in todos.CATEGORIZED:
        return None
    if c in cats.get(kind, []) or plan.get("new_category"):
        return c
    return None  # LLM 이 마음대로 만든 이름은 버린다


def _fmt_due(d) -> str:
    return f"{md(d)}({WD[d.weekday()]})" if d else "마감 없음"


def handle(text: str, today: date | None = None) -> tuple[str, list]:
    today = today or todos.today_kst()
    if not llm.enabled():
        return "자연어 입력은 LLM 키가 있어야 써요. `/add`로 등록해 주세요.", []
    open_todos = todos.active(today)
    cats = {k: todos.categories(k) for k in todos.CATEGORIZED}
    plan = llm.ask_json(_prompt(text, open_todos, cats, today), max_tokens=1500)
    if not isinstance(plan, dict):
        return "🤔 지금은 이해하지 못했어요. 잠시 뒤 다시 하거나 `/add`·`/done`을 써 주세요.", []
    action = plan.get("action")

    if action == "add":
        kind = plan.get("kind") if plan.get("kind") in todos.KINDS else "now"
        due = _date(plan.get("due"))
        title = (plan.get("title") or text).strip()
        t = todos.add(title, kind, today, due=due if isinstance(due, date) else None,
                      category=_category(plan, kind, cats) or "", parse=False)
        where = SECTION[t.kind] + (f" › {t.category}" if t.category else "")
        return f"✅ 등록: **{t.title}** · {_fmt_due(t.due)} · {where}", []

    if action == "list":
        return reports.listing(open_todos, today), reports.done_menu(open_todos)

    target = todos.find(str(plan.get("target", "")), open_todos) if action in ("edit", "done") else None
    if action in ("edit", "done") and (not target or target.title != str(plan.get("target", "")).strip()):
        return f"🤔 어떤 할 일인지 못 찾았어요: \"{plan.get('target', '')}\" — `/list`로 이름을 확인해 주세요.", []

    if action == "done":
        sid = _save({"op": "done", "title": target.title})
        return (f"🎉 **{target.title}** 완료 처리할까요?",
                discord_api.buttons(("완료", f"to:apply:{sid}", 3), ("취소", f"to:cancel:{sid}", 2)))

    if action == "edit":
        kind = plan.get("kind") if plan.get("kind") in todos.KINDS else None
        due = _date(plan.get("due"))
        category = _category(plan, kind or target.kind, cats)
        new_title = (plan.get("title") or "").strip() or None
        lines = []
        if new_title and new_title != target.title:
            lines.append(f"제목: {target.title} → {new_title}")
        if due != "keep" and due != target.due:
            lines.append(f"마감: {_fmt_due(target.due)} → {_fmt_due(due)}")
        if kind and kind != target.kind:
            lines.append(f"구역: {SECTION[target.kind]} → {SECTION[kind]}")
        if category is not None and category != target.category:
            lines.append(f"카테고리: {target.category or '-'} → {category}")
        if not lines:
            return f"🤔 **{target.title}**에서 무엇을 바꿀지 모르겠어요.", []
        sid = _save({"op": "edit", "title": target.title, "new_title": new_title or "",
                     "due": "keep" if due == "keep" else (due.isoformat() if due else "none"),
                     "kind": kind or "", "category": "" if category is None else category,
                     "has_category": category is not None})
        return ("✏️ **" + target.title + "** 이렇게 바꿀까요?\n" + "\n".join(f"• {x}" for x in lines),
                discord_api.buttons(("적용", f"to:apply:{sid}", 3), ("취소", f"to:cancel:{sid}", 2)))

    return f"🤔 무슨 뜻인지 모르겠어요. ({plan.get('reason', '')}) — `/add`·`/done`·`/list`도 쓸 수 있어요.", []


def _save(action: dict) -> str:
    sid = uuid.uuid4().hex[:12]
    store.put(f"to#{sid}", ttl_days=1, **action)
    return sid


def on_button(answer: str, sid: str, today: date | None = None) -> str:
    a = store.get(f"to#{sid}")
    if not a:
        return "이 요청은 만료됐어요 (하루 지남)."
    store.put(f"to#{sid}", ttl_days=1, used=True, **{k: v for k, v in a.items() if k not in ("pk", "used", "ttl")})
    if a.get("used"):
        return "이미 처리한 요청이에요."
    if answer != "apply":
        return f"👌 취소했어요: **{a['title']}**"
    if a["op"] == "done":
        t = todos.complete(a["title"], today)
        return f"🎉 완료: **{a['title']}**" if t else f"**{a['title']}**은(는) 이미 완료됐거나 없어요."
    due = a.get("due", "keep")
    t = todos.edit(a["title"], today,
                   new_title=a.get("new_title") or None,
                   due="keep" if due == "keep" else (None if due == "none" else date.fromisoformat(due)),
                   kind=a.get("kind") or None,
                   category=a.get("category") if a.get("has_category") else None)
    if not t:
        return f"**{a['title']}**을(를) 못 찾았어요 (이미 완료됐거나 이름이 바뀌었을 수 있어요)."
    where = SECTION.get(t.kind, "") + (f" › {t.category}" if t.category else "")
    return f"✏️ 수정했어요: **{t.title}** · {_fmt_due(t.due)} · {where}"

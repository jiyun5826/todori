"""DM으로 보낼 메시지 만들기 (아침 요약 / 밤 리마인드 / 주간 회고 / 목록)."""
from datetime import date, timedelta

import config
from todos import Todo, md

WD = "월화수목금토일"


def _line(t: Todo, today: date, extra: str = "") -> str:
    due = f" · {md(t.due)} ({t.d_label(today)})" if t.due else ""
    return f"• {t.title}{due}{extra}"


def _sort(ts):
    return sorted(ts, key=lambda t: (t.due or date.max, t.registered))


def morning(todos: list[Todo], today: date, archived_yesterday: int = 0) -> str:
    open_ = [t for t in todos if not t.checked]
    overdue = _sort(t for t in open_ if t.due and t.due < today)
    today_ = [t for t in open_ if t.due == today]
    soon = _sort(t for t in open_ if t.due and today < t.due <= today + timedelta(days=3))
    stale = sorted((t for t in open_ if t.kind == "now" and not t.due and t.age(today) >= config.STALE_DAYS()),
                   key=lambda t: -t.age(today))

    out = [f"☀️ **{md(today)} ({WD[today.weekday()]}) 오늘의 할 일**"]
    if overdue:
        out += ["", "🚨 **마감 지남**"] + [_line(t, today) for t in overdue]
    if today_:
        out += ["", "📌 **오늘 마감**"] + [_line(t, today) for t in today_]
    if soon:
        out += ["", "📅 **3일 안에 마감**"] + [_line(t, today) for t in soon]
    if stale:
        out += ["", f"⏳ **마감 없이 {config.STALE_DAYS()}일 넘은 일**"] + \
               [_line(t, today, f" · 등록 {t.age(today)}일째") for t in stale]
    if len(out) == 1:
        out += ["", "급한 일 없음 👍"]
    out += ["", f"진행 중 {len(open_)}개" + (f" · 어제 완료 {archived_yesterday}개 보관함으로 정리" if archived_yesterday else "")]
    return "\n".join(out)


def evening(todos: list[Todo], today: date) -> str | None:
    open_ = [t for t in todos if not t.checked]
    due_today = [t for t in open_ if t.due == today]
    tomorrow = [t for t in open_ if t.due == today + timedelta(days=1)]
    if not due_today and not tomorrow:
        return None
    out = ["🌙 **밤 리마인드**"]
    if due_today:
        out += ["", "⏰ **오늘 마감인데 아직!**"] + [_line(t, today) for t in due_today]
    if tomorrow:
        out += ["", "📅 **내일 마감**"] + [_line(t, today) for t in tomorrow]
    return "\n".join(out)


def weekly(todos: list[Todo], done_week: list[Todo], today: date) -> str:
    start = today - timedelta(days=6)
    open_ = [t for t in todos if not t.checked]
    overdue = _sort(t for t in open_ if t.due and t.due < today)
    old = sorted((t for t in open_ if t.kind == "now" and t.age(today) >= 14), key=lambda t: -t.age(today))
    musts = sorted((t for t in open_ if t.kind == "must" and not t.due), key=lambda t: t.registered)
    wishes = sorted((t for t in open_ if t.kind == "wish" and not t.due), key=lambda t: t.registered)
    next_week = _sort(t for t in open_ if t.due and today < t.due <= today + timedelta(days=7))

    out = [f"📊 **이번 주 회고 ({md(start)}~{md(today)})**", ""]
    if done_week:
        names = ", ".join(t.title for t in sorted(done_week, key=lambda t: t.done))
        out.append(f"✅ **완료 {len(done_week)}개**: {names}")
    else:
        out.append("✅ 이번 주 완료한 일 없음 — 다음 주엔 하나라도!")
    if overdue:
        out += ["", f"🚨 **마감 넘긴 일 {len(overdue)}개**"] + \
               [f"• {t.title} ({(today - t.due).days}일 지남)" for t in overdue]
    if old:
        out += ["", "⏳ **오래 묵은 일**"] + [f"• {t.title} (등록 {t.age(today)}일째)" for t in old[:5]]
    if next_week:
        out += ["", f"📅 **다음 주 마감 {len(next_week)}개**"] + \
               [f"• {md(t.due)} ({WD[t.due.weekday()]}) {t.title}" for t in next_week]
    if musts:
        out += ["", f"📌 **해야 할 일 {len(musts)}개** (이번 주에 하나 진척 내볼까요?)"] + \
               [f"• {_cat(t)}{t.title} (등록 {t.age(today)}일째)" for t in musts[:3]]
    if wishes:
        out += ["", "💭 **하고 싶은 일** (이번 주에 하나 골라볼까요?)"] +                [f"• {t.title} (등록 {t.age(today)}일째)" for t in wishes[:3]]
    return "\n".join(out)


def _cat(t: Todo) -> str:
    return f"[{t.category}] " if t.category else ""


def listing(todos: list[Todo], today: date) -> str:
    open_ = [t for t in todos if not t.checked]
    if not open_:
        return "진행 중인 할 일이 없어요 🎉"
    groups = [("🚨 마감 지남", "overdue"), ("🔥 지금 할 일", "now"), ("📌 해야 할 일", "must"),
              ("💭 하고 싶은 일", "wish")]
    out = []
    for label, key in groups:
        items = [t for t in open_ if t.container == key]
        if not items:
            continue
        out.append(f"**{label}**")
        if key in ("now", "must"):  # 카테고리별로 묶어서 (노션 순서 그대로)
            cats = list(dict.fromkeys(t.category for t in items))
            for c in cats:
                if c:
                    out.append(f"__{c}__")
                out += [_line(t, today) for t in _sort(x for x in items if x.category == c)]
        else:
            out += [(_line(t, today) if key != "overdue" else _line(replace_title(t), today)) for t in _sort(items)]
        out.append("")
    return "\n".join(out).strip()


def replace_title(t: Todo) -> Todo:
    from dataclasses import replace
    return replace(t, title=_cat(t) + t.title)

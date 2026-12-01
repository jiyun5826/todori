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


def _embed(title: str, lines: list[str], footer: str, color: int) -> dict:
    desc = "\n".join(lines).strip()
    if len(desc) > 4000:
        desc = desc[:3990] + "\n…"
    return {"title": title, "description": desc, "color": color, "footer": {"text": footer}}


def _grouped(ts: list[Todo], limit: int = 8) -> list[str]:
    """카테고리별로 한 줄씩: **카테고리** · a, b, c  (limit 개 넘으면 '외 N개')."""
    shown, rest = ts[:limit], len(ts) - limit
    cats = list(dict.fromkeys(t.category for t in shown))
    out = []
    for c in cats:
        names = ", ".join(t.title for t in shown if t.category == c)
        label = c or ("기타" if len(cats) > 1 else "")
        out.append(f"**{label}** · {names}" if label else names)
    if rest > 0:
        out.append(f"-# … 외 {rest}개 · `/list` 로 전체 보기")
    return out


def _capped(lines: list[str], limit: int = 5) -> list[str]:
    return lines[:limit] + ([f"-# … 외 {len(lines) - limit}개"] if len(lines) > limit else [])


RED, ORANGE, GREEN, BLUE, GRAY = 0xE5484D, 0xF5A524, 0x30A46C, 0x5B8DEF, 0x80848E


def morning(todos: list[Todo], today: date, archived_yesterday: int = 0) -> dict:
    open_ = [t for t in todos if not t.checked]
    overdue = _sort(t for t in open_ if t.due and t.due < today)
    today_ = [t for t in open_ if t.due == today]
    soon = _sort(t for t in open_ if t.due and today < t.due <= today + timedelta(days=3))
    stale = sorted((t for t in open_ if t.kind == "now" and not t.due and t.age(today) >= config.STALE_DAYS()),
                   key=lambda t: -t.age(today))

    out: list[str] = []
    if overdue:
        out += [f"🚨 **마감 지남 ({len(overdue)})**"] + [_line(t, today) for t in overdue] + [""]
    if today_:
        out += [f"📌 **오늘 마감 ({len(today_)})**"] + [_line(t, today) for t in today_] + [""]
    if soon:
        out += [f"📅 **3일 안에 마감 ({len(soon)})**"] + [_line(t, today) for t in soon] + [""]
    if stale:
        out += [f"⏳ **마감 없이 {config.STALE_DAYS()}일 넘게 그대로 ({len(stale)})**"] + _grouped(stale)
    if not out:
        out = ["급한 일 없음 👍"]
    footer = f"진행 중 {len(open_)}개 · 오늘 마감 {len(today_)}개" +              (f" · 어제 완료 {archived_yesterday}개 정리" if archived_yesterday else "")
    color = RED if overdue else ORANGE if today_ else GREEN
    return _embed(f"☀️ {md(today)} ({WD[today.weekday()]}) 오늘의 할 일", out, footer, color)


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


def weekly(todos: list[Todo], done_week: list[Todo], today: date) -> dict:
    start = today - timedelta(days=6)
    open_ = [t for t in todos if not t.checked]
    overdue = _sort(t for t in open_ if t.due and t.due < today)
    old = sorted((t for t in open_ if t.kind == "now" and t.age(today) >= 14), key=lambda t: -t.age(today))
    musts = sorted((t for t in open_ if t.kind == "must" and not t.due), key=lambda t: t.registered)
    wishes = sorted((t for t in open_ if t.kind == "wish" and not t.due), key=lambda t: t.registered)
    next_week = _sort(t for t in open_ if t.due and today < t.due <= today + timedelta(days=7))

    if done_week:
        out = [f"✅ **완료 {len(done_week)}개**"] +               _capped([f"• {t.title}" for t in sorted(done_week, key=lambda t: t.done)])
    else:
        out = ["✅ 이번 주 완료한 일 없음 — 다음 주엔 하나라도!"]
    if overdue:
        out += ["", f"🚨 **마감 넘긴 일 ({len(overdue)})**"] +                _capped([f"• {t.title} · {(today - t.due).days}일 지남" for t in overdue])
    if next_week:
        out += ["", f"📅 **다음 주 마감 ({len(next_week)})**"] +                _capped([f"• {md(t.due)} ({WD[t.due.weekday()]}) {t.title}" for t in next_week])
    if old:
        out += ["", f"⏳ **2주 넘게 묵은 일 ({len(old)})**"] + _grouped(old, 5)
    if musts:
        out += ["", f"📌 **해야 할 일 ({len(musts)})** — 하나라도 진척 내볼까요?"] + _grouped(musts, 6)
    if wishes:
        out += ["", f"💭 **하고 싶은 일 ({len(wishes)})** — 하나 골라볼까요?"] + _grouped(wishes, 3)
    footer = f"이번 주 완료 {len(done_week)}개 · 남은 할 일 {len(open_)}개"
    return _embed(f"📊 이번 주 회고 ({md(start)}~{md(today)})", out, footer, BLUE)


def _cat(t: Todo) -> str:
    return f"[{t.category}] " if t.category else ""


def _field(name: str, lines: list[str], inline: bool) -> dict:
    """embed field 값은 1024자 제한 → 넘치면 '외 N개'로 자른다."""
    kept: list[str] = []
    for i, ln in enumerate(lines):
        rest = sum(1 for x in lines[i:] if x.startswith("•"))
        if len("\n".join(kept + [ln])) > 1000:
            kept.append(f"… 외 {rest}개")
            break
        kept.append(ln)
    return {"name": name, "value": "\n".join(kept) or "-", "inline": inline}


def _section_lines(items: list[Todo], today: date, by_cat: bool) -> list[str]:
    if not by_cat:
        return [_line(t, today) for t in _sort(items)]
    out = []
    for c in dict.fromkeys(t.category for t in items):
        if out:
            out.append("​")  # 카테고리 사이 빈 줄 (그냥 빈 줄은 디스코드가 지울 수 있어서 폭 0 문자)
        if c:
            out.append(f"__{c}__")
        out += [_line(t, today) for t in _sort(x for x in items if x.category == c)]
    return out


def listing(todos: list[Todo], today: date, note: str = "") -> list[dict] | str:
    """목록 — 마감 지남(빨강) / 지금·해야 할 일 두 칸(파랑) / 하고 싶은 일(회색) 박스."""
    open_ = [t for t in todos if not t.checked]
    if not open_:
        return (note + "\n" if note else "") + "진행 중인 할 일이 없어요 🎉"
    sec = {k: [t for t in open_ if t.container == k] for k in ("overdue", "now", "must", "wish")}
    embeds = []
    if sec["overdue"]:  # 빨간 박스
        embeds.append({"color": RED, "fields": [_field(
            f"🚨 마감 지남 ({len(sec['overdue'])})",
            [_line(replace_title(t), today) for t in _sort(sec["overdue"])], False)]})
    main = [_field(f"{label} ({len(sec[k])})", _section_lines(sec[k], today, True), True)
            for k, label in (("now", "🔥 지금 할 일"), ("must", "📌 해야 할 일")) if sec[k]]
    if main:  # 파란 박스, 두 칸
        embeds.append({"color": BLUE, "fields": main})
    if sec["wish"]:  # 회색 박스
        embeds.append({"color": GRAY, "fields": [_field(
            f"💭 하고 싶은 일 ({len(sec['wish'])})", _section_lines(sec["wish"], today, False), False)]})
    embeds[0]["title"] = "📋 할 일 목록"
    if note:
        embeds[0]["description"] = note
    embeds[-1]["footer"] = {"text": f"진행 중 {len(open_)}개 · 아래에서 골라 바로 완료"}
    return embeds


def done_menu(todos: list[Todo]) -> list:
    """완료 드롭다운 (select 하나당 25개 제한 → 지금 할 일 / 나머지로 나눔)."""
    open_ = _sort(t for t in todos if not t.checked)
    groups = [("🔥 지금 할 일 완료…", [t for t in open_ if t.kind == "now"]),
              ("📌 해야 할 일 · 💭 하고 싶은 일 완료…", [t for t in open_ if t.kind != "now"])]
    if len(open_) <= 25:
        groups = [("✅ 완료할 일 선택…", open_)]
    rows = []
    for i, (ph, items) in enumerate(groups):
        if not items:
            continue
        rows.append({"type": 1, "components": [{
            "type": 3, "custom_id": f"pick:done:{i}", "placeholder": ph,
            "options": [{"label": t.title[:100], "value": t.title[:100],
                         **({"description": t.category[:100]} if t.category else {})}
                        for t in items[:25]]}]})
    return rows


def replace_title(t: Todo) -> Todo:
    from dataclasses import replace
    return replace(t, title=_cat(t) + t.title)

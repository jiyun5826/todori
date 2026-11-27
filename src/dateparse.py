"""한국어 자연어 마감일 파서.

"내일까지 스페인어 암기" -> ("스페인어 암기", date(내일))
규칙 기반으로 먼저 찾고, 못 찾으면 (ANTHROPIC_API_KEY가 있을 때) LLM으로 한 번 더 시도한다.
"""
import calendar
import re
from datetime import date, datetime, timedelta, timezone

import llm

KST = timezone(timedelta(hours=9))  # 한국은 서머타임이 없어서 고정 오프셋으로 충분
WEEKDAYS = {"월": 0, "화": 1, "수": 2, "목": 3, "금": 4, "토": 5, "일": 6}
WEEK_OFFSET = {None: 0, "이번": 0, "이번 ": 0, "다음": 1, "다다음": 2}

# 날짜 표현 뒤에 붙는 조사/어미 (함께 지운다)
_SUFFIX = r"\s*(?:까지(?:는|만)?|안에|내로|내에|중에|중|에)?"


def today_kst() -> date:
    return datetime.now(KST).date()


def _week_start(d: date, offset: int) -> date:
    return d - timedelta(days=d.weekday()) + timedelta(days=7 * offset)


def _month_day(today: date, m: int, d: int) -> date:
    result = date(today.year, m, d)
    if result < today - timedelta(days=60):  # 한참 지난 날짜면 내년으로 해석
        result = date(today.year + 1, m, d)
    return result


def _end_of_month(y: int, m: int) -> date:
    return date(y, m, calendar.monthrange(y, m)[1])


def _next_month(today: date):
    return (today.year + 1, 1) if today.month == 12 else (today.year, today.month + 1)


# (정규식, 날짜 계산 함수) — 위에서부터 먼저 매칭되는 것 하나만 사용
_RULES = [
    (r"(\d{4})[-./](\d{1,2})[-./](\d{1,2})",
     lambda m, t: date(int(m[1]), int(m[2]), int(m[3]))),
    (r"(\d{1,2})\s*월\s*(\d{1,2})\s*일",
     lambda m, t: _month_day(t, int(m[1]), int(m[2]))),
    (r"(?<![\d/])(\d{1,2})/(\d{1,2})(?![\d/])",
     lambda m, t: _month_day(t, int(m[1]), int(m[2]))),
    (r"(이번|다음|다다음)\s*주\s*([월화수목금토일])요일",
     lambda m, t: _week_start(t, WEEK_OFFSET[m[1]]) + timedelta(days=WEEKDAYS[m[2]])),
    (r"(?:(이번|다음|다다음)\s*)?주말",
     lambda m, t: _week_start(t, WEEK_OFFSET[m[1]]) + timedelta(days=5)),
    (r"(이번|다음|다다음)\s*주(?!말)",
     lambda m, t: _week_start(t, WEEK_OFFSET[m[1]]) + timedelta(days=6)),
    (r"(?<![가-힣])([월화수목금토일])요일",
     lambda m, t: t + timedelta(days=(WEEKDAYS[m[1]] - t.weekday()) % 7)),
    (r"(\d+)\s*일\s*(?:후|뒤)",
     lambda m, t: t + timedelta(days=int(m[1]))),
    (r"(\d+)\s*주\s*(?:후|뒤)",
     lambda m, t: t + timedelta(weeks=int(m[1]))),
    (r"다음\s*달\s*(?:말|안)",
     lambda m, t: _end_of_month(*_next_month(t))),
    (r"(?:이번\s*달|이달)\s*(?:말|안)|월말",
     lambda m, t: _end_of_month(t.year, t.month)),
    (r"내일\s*모레", lambda m, t: t + timedelta(days=2)),
    (r"오늘|금일", lambda m, t: t),
    (r"내일", lambda m, t: t + timedelta(days=1)),
    (r"모레", lambda m, t: t + timedelta(days=2)),
    (r"글피", lambda m, t: t + timedelta(days=3)),
]
_COMPILED = [(re.compile("(?:" + p + ")" + _SUFFIX), f) for p, f in _RULES]


def _clean(title: str) -> str:
    title = re.sub(r"\s+", " ", title).strip()
    return title.strip(" ~,·-:")


def parse_rules(text: str, today: date | None = None):
    today = today or today_kst()
    for rx, fn in _COMPILED:
        m = rx.search(text)
        if not m:
            continue
        try:
            due = fn(m, today)
        except ValueError:  # 2/30 같은 잘못된 날짜
            continue
        title = _clean(text[: m.start()] + " " + text[m.end():])
        return (title or _clean(text)), due
    return _clean(text), None


def parse_llm(text: str, today: date):
    """규칙으로 못 찾았을 때만 호출. 키가 없거나 실패하면 None."""
    if not llm.enabled():
        return None
    data = llm.ask_json(
        f"오늘은 {today.isoformat()} ({'월화수목금토일'[today.weekday()]}요일)이다.\n"
        "다음 할 일 문장에서 할 일 제목과 마감일을 뽑아라. 마감 표현이 없으면 due는 null.\n"
        "제목에서는 마감 표현만 빼고 나머지 단어는 그대로 둔다.\n"
        'JSON 한 줄로만 답하라: {"title": "...", "due": "YYYY-MM-DD" 또는 null}\n\n'
        f"문장: {text}",
        max_tokens=1000, timeout=15,
    )
    if not data:
        return None
    try:
        due = date.fromisoformat(data["due"]) if data.get("due") else None
    except ValueError:
        due = None
    return _clean(data.get("title") or text), due


def parse(text: str, today: date | None = None):
    today = today or today_kst()
    title, due = parse_rules(text, today)
    if due is None:
        llm = parse_llm(text, today)
        if llm:
            return llm
    return title, due

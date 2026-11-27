"""할 일 모델 + 노션 체크리스트 동기화 (핵심 로직).

노션 구조 (CS 페이지 안):
  🚨 마감 지남   (콜아웃)  — 마감이 지났는데 안 한 일. 봇이 자동으로 옮김
  🔥 지금 할 일  (콜아웃)  — /todo (기본). 마감·3일 넘게 묵음 알림 대상
  📌 해야 할 일  (콜아웃)  — /todo type:해야 할 일. 길게 가는 일 — 아침 재촉 없음, 주간 회고에서만
  💭 하고 싶은 일 (콜아웃)  — /wish. 마감 적었을 때만 알림, 주간 회고에서 가볍게 언급
  ✅ 완료 보관함 (토글)    — 체크한 다음 날 아침 8시에 옮겨짐

카테고리: 지금 할 일·해야 할 일 콜아웃 안의 '할 일이 아닌 줄'(굵은 글씨 등)이 카테고리 제목.
  그 아래 할 일들이 그 카테고리. 마감 지남·보관함으로 옮길 땐 메타(· 📂 카테고리)로 기억했다가 돌아갈 때 씀.

한 줄 형태:  [제목] · 📅 @마감 · 🚨 2일 지남 · 등록 11/27 · 지금할일 · 📂 사이 · 완료 11/28
  - 제목 뒤는 전부 회색(gray) 글씨 = 봇이 관리하는 메타데이터
  - "등록" 메타가 없는 줄 = 사람이 노션에 직접 쓴 새 항목 → 봇이 자연어 해석 후 정리
"""
import re
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta

import config
import dateparse
import notion
from dateparse import KST, today_kst

GRAY = "gray"
KIND_LABEL = {"now": "지금할일", "must": "해야할일", "wish": "하고싶은일"}
KINDS = tuple(KIND_LABEL)
CATEGORIZED = ("now", "must")  # 카테고리 제목을 쓰는 구역
FALLBACK_CATEGORY = "기타"
LABEL_KIND = {v: k for k, v in KIND_LABEL.items()}


@dataclass
class Todo:
    block_id: str
    container: str          # "overdue" | "now" | "must" | "wish" | "archive"
    title: str
    due: date | None
    registered: date
    checked: bool
    done: date | None = None
    kind: str = "now"      # 원래 구역 (마감 지남에서 돌아갈 곳)
    normalized: bool = True
    meta_text: str = field(default="", repr=False)  # 현재 회색 텍스트 (변경 비교용)
    category: str = ""      # 카테고리 제목 (없으면 "")

    def age(self, today: date) -> int:
        return (today - self.registered).days

    def d_label(self, today: date) -> str:
        if not self.due:
            return "마감 없음"
        n = (self.due - today).days
        return "D-day" if n == 0 else (f"D-{n}" if n > 0 else f"D+{-n}")


def md(d: date) -> str:
    return f"{d.month}/{d.day}"


def resolve_md(month: int, day: int, today: date) -> date:
    """'11/27' 처럼 연도 없는 과거 날짜를 가장 가까운 과거(또는 오늘)로 해석."""
    try:
        d = date(today.year, month, day)
    except ValueError:
        d = date(today.year - 1, month, day)
    return d if d <= today + timedelta(days=1) else date(today.year - 1, month, day)


def containers() -> dict[str, str]:
    return {"overdue": config.OVERDUE_ID(), "now": config.NOW_ID(), "must": config.MUST_ID(),
            "wish": config.WISH_ID(), "archive": config.ARCHIVE_ID()}


# ---------- 노션 블록 <-> Todo ----------

# 봇이 쓰는 회색 메타 조각 (meta_segments / build_rich_text 와 형식을 맞출 것)
META_RE = re.compile(r" · (?:📅 |🚨 \d+일 지남|(?:등록|완료) \d{1,2}/\d{1,2}(?![\d/])"
                     r"|(?:지금할일|해야할일|하고싶은일)(?!\S)|📂 .+?(?= · |$))")


def _split_gray(s: str) -> tuple[list[str], list[str]]:
    """회색 텍스트를 (봇 메타 조각들, 메타가 아닌 조각들) 로 나눈다.
    노션에서 줄 끝에 이어 쓰면 새 글자도 회색이 되므로, 아는 형식만 메타로 인정."""
    meta, rest, pos = [], [], 0
    for m in META_RE.finditer(s):
        rest.append(s[pos:m.start()])
        meta.append(m[0])
        pos = m.end()
    rest.append(s[pos:])
    return meta, rest


def block_text(block: dict) -> str:
    """할 일이 아닌 블록(문단·제목)의 글자 — 카테고리 제목으로 쓴다."""
    body = block.get(block.get("type", ""), {})
    return "".join(x.get("plain_text", "") for x in body.get("rich_text", [])).strip()


def parse_block(block: dict, container: str, today: date | None = None, heading: str = "") -> Todo | None:
    if block.get("type") != "to_do":
        return None
    today = today or today_kst()
    body = block["to_do"]
    title_parts, meta_parts, gray_parts, due = [], [], [], None
    for rt in body.get("rich_text", []):
        is_gray = rt.get("annotations", {}).get("color") == GRAY
        if rt.get("type") == "mention" and rt["mention"].get("type") == "date":
            due = due or date.fromisoformat(rt["mention"]["date"]["start"][:10])
            title_parts.append(" ")
            continue
        text = rt.get("plain_text", "")
        if not is_gray:
            title_parts.append(text)
            continue
        gray_parts.append(text)
        found, rest = _split_gray(text)
        meta_parts += found
        title_parts.append(" ".join(rest))  # 메타가 빠진 자리는 띄어쓰기로
    meta = "".join(meta_parts)
    title = re.sub(r"\s+", " ", "".join(title_parts)).strip().rstrip("·").strip()

    created = datetime.fromisoformat(block["created_time"].replace("Z", "+00:00")).astimezone(KST).date()
    m = re.search(r"등록 (\d{1,2})/(\d{1,2})", meta)
    registered = resolve_md(int(m[1]), int(m[2]), today) if m else created
    m = re.search(r"완료 (\d{1,2})/(\d{1,2})", meta)
    done = resolve_md(int(m[1]), int(m[2]), today) if m else None
    m = re.search(r"(지금할일|해야할일|하고싶은일)", meta)
    kind = LABEL_KIND[m[1]] if m else (container if container in KINDS else "now")
    m = re.search(r" · 📂 (.+?)(?= · |$)", meta)
    category = heading if container in CATEGORIZED else (m[1].strip() if m else "")

    return Todo(block["id"], container, title, due, registered, bool(body.get("checked")),
                done, kind, normalized="등록" in meta,
                # 회색 전체를 저장: 제목으로 복구된 회색이 있으면 expected 와 달라져 다시 써짐
                meta_text="".join(gray_parts), category=category)


def _text(s: str, gray: bool = False) -> dict:
    rt = {"type": "text", "text": {"content": s}}
    if gray:
        rt["annotations"] = {"color": GRAY}
    return rt


def meta_segments(t: Todo, today: date) -> list[str]:
    """제목 뒤 회색 텍스트 (마감 멘션 제외). 순서가 곧 화면 표시 순서."""
    seg = []
    if t.container == "overdue" and t.due and not t.checked:
        seg.append(f" · 🚨 {(today - t.due).days}일 지남")
    seg.append(f" · 등록 {md(t.registered)}")
    if t.container in ("overdue", "archive"):
        seg.append(f" · {KIND_LABEL[t.kind]}")
        if t.category:
            seg.append(f" · 📂 {t.category}")
    if t.done:
        seg.append(f" · 완료 {md(t.done)}")
    return seg


def build_rich_text(t: Todo, today: date) -> list[dict]:
    rts = [_text(t.title)]
    if t.due:
        rts += [_text(" · 📅 ", True),
                {"type": "mention", "mention": {"type": "date", "date": {"start": t.due.isoformat()}},
                 "annotations": {"color": GRAY}}]
    rts += [_text(s, True) for s in meta_segments(t, today)]
    return rts


def expected_meta_text(t: Todo, today: date) -> str:
    """parse_block 이 다시 읽었을 때 나올 회색 텍스트 — 현재 값과 비교해 변경 여부 판단."""
    return (" · 📅 " if t.due else "") + "".join(meta_segments(t, today))


def to_block(t: Todo, today: date) -> dict:
    return {"object": "block", "type": "to_do",
            "to_do": {"rich_text": build_rich_text(t, today), "checked": t.checked}}


# ---------- 읽기 ----------

def load(names=("overdue", "now", "must", "wish"), today: date | None = None) -> list[Todo]:
    today = today or today_kst()
    out = []
    for name in names:
        cid = containers()[name]
        if not cid:
            continue
        heading = ""
        for b in notion.list_children(cid):
            if b.get("type") != "to_do":
                heading = block_text(b) or heading
                continue
            t = parse_block(b, name, today, heading)
            if t and t.title:
                out.append(t)
    return out


def categories(kind: str) -> list[str]:
    """구역 안의 카테고리 제목들 (위에서부터)."""
    cid = containers().get(kind)
    if kind not in CATEGORIZED or not cid:
        return []
    out = []
    for b in notion.list_children(cid):
        name = block_text(b) if b.get("type") != "to_do" else ""
        if name and name not in out:
            out.append(name)
    return out


def active(today: date | None = None) -> list[Todo]:
    return [t for t in load(today=today) if not t.checked]


# ---------- 쓰기 ----------

def _heading_block(name: str) -> dict:
    return {"object": "block", "type": "paragraph",
            "paragraph": {"rich_text": [{"type": "text", "text": {"content": name}, "annotations": {"bold": True}}]}}


def _insert(target: str, t: Todo, today: date) -> dict | None:
    """할 일 블록을 구역에 넣는다. 카테고리 구역이면 그 카테고리 제목 아래 맨 끝에."""
    cid = containers()[target]
    if target not in CATEGORIZED:
        created = notion.append_children(cid, [to_block(t, today)])
        return created[0] if created else None
    children = notion.list_children(cid)
    has_headings = any(b.get("type") != "to_do" and block_text(b) for b in children)
    category = t.category or (FALLBACK_CATEGORY if has_headings else "")
    if not category:  # 카테고리를 안 쓰는 구역
        created = notion.append_children(cid, [to_block(t, today)])
        return created[0] if created else None
    after, inside = None, False
    for b in children:
        is_heading = b.get("type") != "to_do" and block_text(b)
        if is_heading:
            if inside:
                break  # 다음 카테고리 시작 → 그 직전 블록 뒤에 넣는다
            inside = block_text(b) == category
        if inside:
            after = b["id"]
    if after is None:  # 처음 보는 카테고리 → 구역 맨 아래에 제목부터 만든다
        created = notion.append_children(cid, [_heading_block(category), to_block(t, today)])
        return created[-1] if created else None
    created = notion.append_children(cid, [to_block(t, today)], after=after)
    return created[0] if created else None


def _write(t: Todo, target: str, today: date) -> Todo:
    """구역이 같으면 텍스트만 수정, 다르면 새로 만들고 원래 블록 삭제 (노션 API엔 이동이 없음)."""
    new = replace(t, container=target)
    if target == t.container:
        notion.update_block(t.block_id, {"to_do": {"rich_text": build_rich_text(new, today),
                                                     "checked": new.checked}})
        return new
    created = _insert(target, new, today)
    notion.delete_block(t.block_id)
    return replace(new, block_id=created["id"] if created else t.block_id)


def desired_container(t: Todo, today: date) -> str:
    if t.container == "archive":
        return "archive"
    if not t.checked and t.due and t.due < today:
        return "overdue"
    if t.container == "overdue" and (t.checked or not t.due or t.due >= today):
        # 체크한 건 아침 정리 때까지 제자리, 마감을 미룬 건 원래 구역으로
        return "overdue" if t.checked else t.kind
    return t.container


def reconcile(t: Todo, today: date) -> Todo:
    """한 항목을 '있어야 할 모습'으로 맞춘다. 바뀐 게 없으면 API 호출 없음."""
    if not t.normalized:
        title, due = dateparse.parse(t.title, today)
        t = replace(t, title=title or t.title, due=t.due or due, normalized=True)
        t.meta_text = None  # 강제로 다시 쓰기
    if t.checked and not t.done:
        t = replace(t, done=today)          # 체크를 처음 발견한 날 = 완료일
    if not t.checked and t.done:
        t = replace(t, done=None)           # 체크를 풀면 완료일도 지움
    target = desired_container(t, today)
    if target != t.container or t.meta_text != expected_meta_text(replace(t, container=target), today):
        return _write(t, target, today)
    return t


def sync(today: date | None = None) -> list[Todo]:
    today = today or today_kst()
    result = []
    for t in load(today=today):
        try:
            result.append(reconcile(t, today))
        except notion.NotionError as e:  # 한 줄 실패해도 나머지는 계속
            print(f"[sync] {t.title}: {e}")
            result.append(t)
    return result


def archive_finished(today: date | None = None) -> list[Todo]:
    """어제까지 체크한 항목을 보관함으로 (오늘 체크한 건 하루 더 보이게 둠)."""
    today = today or today_kst()
    moved = []
    for t in load(today=today):
        if t.checked and t.done and t.done < today:
            moved.append(_write(t, "archive", today))
    return moved


def add(text: str, kind: str = "now", today: date | None = None, due: date | None = None,
        category: str = "", parse: bool = True) -> Todo:
    """due 를 주거나 parse=False 면 자연어 날짜 해석을 건너뛴다 (/todo 자연어처럼 이미 해석된 경우)."""
    today = today or today_kst()
    title, parsed = (text.strip(), None) if (due or not parse) else dateparse.parse(text, today)
    due = due or parsed
    category = category.strip() if kind in CATEGORIZED else ""
    t = Todo("", kind, title or text, due, today, False, kind=kind, category=category)
    target = "overdue" if due and due < today else kind
    t = replace(t, container=target)
    created = _insert(target, t, today)
    return replace(t, block_id=created["id"] if created else "")


def find(title: str, todos: list[Todo]) -> Todo | None:
    title = title.strip()
    for t in todos:
        if t.title == title:
            return t
    for t in todos:
        if title and title in t.title:
            return t
    return None


def complete(title: str, today: date | None = None) -> Todo | None:
    """체크 + 완료일 기록. 보관함 이동은 다음 날 아침 정리 때."""
    today = today or today_kst()
    t = find(title, active(today))
    if not t:
        return None
    return _write(replace(t, checked=True, done=today), t.container, today)


def recent_archive(days: int = 7, today: date | None = None) -> list[Todo]:
    today = today or today_kst()
    since = today - timedelta(days=days - 1)
    done = [t for t in load(("archive", "overdue", "now", "must", "wish"), today) if t.checked and t.done]
    return [t for t in done if since <= t.done <= today]


def edit(title: str, today: date | None = None, *, new_title: str | None = None,
         due: date | None | str = "keep", kind: str | None = None, category: str | None = None) -> Todo | None:
    """진행 중인 할 일 하나를 고친다. 안 준 값은 그대로. due=None 이면 마감 삭제.
    구역이나 카테고리가 바뀌면 새 위치에 만들고 원래 블록을 지운다."""
    today = today or today_kst()
    t = find(title, active(today))
    if not t:
        return None
    new = replace(t, title=(new_title or t.title).strip(),
                  due=t.due if due == "keep" else due,
                  kind=kind or t.kind)
    if new.kind not in CATEGORIZED:
        new = replace(new, category="")
    elif category is not None:
        new = replace(new, category=category.strip())
    elif kind and kind != t.kind:
        new = replace(new, category="")  # 다른 구역으로 가면 예전 카테고리는 의미 없음
    target = "overdue" if new.due and new.due < today else new.kind
    if target == t.container and new.category == t.category:
        return _write(new, target, today)  # 같은 자리 → 글자만 수정
    created = _insert(target, replace(new, container=target), today)
    notion.delete_block(t.block_id)
    return replace(new, container=target, block_id=created["id"] if created else t.block_id)

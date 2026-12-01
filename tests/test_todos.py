from datetime import date, timedelta

import todos

FRI = date(2026, 11, 27)
G = {"color": "gray"}


def t(s, gray=False):
    x = {"type": "text", "text": {"content": s}}
    if gray:
        x["annotations"] = G
    return x


def mention(d):
    return {"type": "mention", "mention": {"type": "date", "date": {"start": d}}, "annotations": G}


def test_add_puts_formatted_line_in_kind_container(fake):
    item = todos.add("내일까지 스페인어 암기", "must", FRI)
    assert item.title == "스페인어 암기" and item.due == date(2026, 11, 28)
    assert fake.lines("c-must") == ["스페인어 암기 · 📅 2026-11-28 · 등록 11/27"]


def test_add_wish(fake):
    todos.add("기술 블로그 만들기", "wish", FRI)
    assert fake.lines("c-wish") == ["기술 블로그 만들기 · 등록 11/27"]


def test_sync_normalizes_line_typed_directly_in_notion(fake):
    fake.make("c-must", [t("내일까지 k6 알아보기")], created="2026-11-26T15:30:00.000Z")  # = 11/27 00:30 KST
    todos.sync(FRI)
    assert fake.lines("c-must") == ["k6 알아보기 · 📅 2026-11-28 · 등록 11/27"]


def test_sync_is_idempotent_no_extra_api_calls(fake):
    todos.add("내일까지 스페인어 암기", "must", FRI)
    fake.calls.clear()
    todos.sync(FRI)
    todos.sync(FRI)
    assert fake.calls == []


def test_overdue_moves_to_top_section_and_back_when_rescheduled(fake):
    fake.make("c-wish", [t("k6 알아보기"), t(" · 📅 ", True), mention("2026-11-25"), t(" · 등록 11/20", True)])
    todos.sync(FRI)
    assert fake.lines("c-wish") == []
    assert fake.lines("c-overdue") == ["k6 알아보기 · 📅 2026-11-25 · 🚨 2일 지남 · 등록 11/20 · 하고싶은일"]

    # 다음 날엔 3일 지남으로 갱신
    todos.sync(FRI + timedelta(days=1))
    assert "🚨 3일 지남" in fake.lines("c-overdue")[0]

    # 사용자가 노션에서 마감일을 미루면 원래 구역(하고싶은일)으로 돌아감
    b = fake.children["c-overdue"][0]
    b["to_do"]["rich_text"][2]["mention"]["date"]["start"] = "2026-12-01"
    todos.sync(FRI + timedelta(days=1))
    assert fake.lines("c-overdue") == []
    assert fake.lines("c-wish") == ["k6 알아보기 · 📅 2026-12-01 · 등록 11/20"]


def test_checked_item_stays_until_next_morning_then_archived(fake):
    todos.add("오늘 과제 제출", "must", FRI)
    fake.children["c-must"][0]["to_do"]["checked"] = True  # 사용자가 노션에서 체크
    todos.sync(FRI)
    assert fake.lines("c-must") == ["과제 제출 · 📅 2026-11-27 · 등록 11/27 · 완료 11/27"]

    assert todos.archive_finished(FRI) == []          # 오늘 체크한 건 그대로
    moved = todos.archive_finished(FRI + timedelta(days=1))
    assert len(moved) == 1 and fake.lines("c-must") == []
    assert fake.lines("c-archive") == ["과제 제출 · 📅 2026-11-27 · 등록 11/27 · 해야할일 · 완료 11/27"]


def test_checked_overdue_item_is_not_bounced_around(fake):
    fake.make("c-overdue", [t("k6"), t(" · 📅 ", True), mention("2026-11-25"),
                            t(" · 🚨 2일 지남 · 등록 11/20 · 하고싶은일", True)], checked=True)
    todos.sync(FRI)
    assert fake.lines("c-overdue") == ["k6 · 📅 2026-11-25 · 등록 11/20 · 하고싶은일 · 완료 11/27"]


def test_unchecking_clears_done_date(fake):
    todos.add("스터디", "must", FRI)
    fake.children["c-must"][0]["to_do"]["checked"] = True
    todos.sync(FRI)
    fake.children["c-must"][0]["to_do"]["checked"] = False
    todos.sync(FRI)
    assert fake.lines("c-must") == ["스터디 · 등록 11/27"]


def test_complete_by_partial_title(fake):
    todos.add("내일까지 스페인어 암기", "must", FRI)
    done = todos.complete("스페인어", FRI)
    assert done and done.checked
    assert fake.lines("c-must")[0].endswith("· 완료 11/27")
    assert todos.complete("없는 일", FRI) is None


def test_recent_archive_for_weekly_review(fake):
    fake.make("c-archive", [t("옛날 일"), t(" · 등록 11/1 · 해야할일 · 완료 11/10", True)], checked=True)
    fake.make("c-archive", [t("이번 주 일"), t(" · 등록 11/20 · 해야할일 · 완료 11/25", True)], checked=True)
    assert [x.title for x in todos.recent_archive(7, FRI)] == ["이번 주 일"]


def test_gray_text_typed_after_meta_is_kept_in_title(fake):
    # 노션에서 줄 끝에 이어 쓰면 앞 글자(회색) 스타일을 이어받는다
    fake.make("c-must", [t("스페인어 암기"), t(" · 📅 ", True), mention("2026-11-28"),
                          t(" · 등록 11/27 단어 50개", True)])
    item = todos.load(today=FRI)[0]
    assert item.title == "스페인어 암기 단어 50개"
    assert item.registered == date(2026, 11, 27) and item.normalized

    todos.sync(FRI)
    assert fake.lines("c-must") == ["스페인어 암기 단어 50개 · 📅 2026-11-28 · 등록 11/27"]
    title_rt = fake.children["c-must"][0]["to_do"]["rich_text"][0]
    assert "annotations" not in title_rt  # 검정 글씨로 다시 써짐

    fake.calls.clear()
    todos.sync(FRI)
    assert fake.calls == []


def test_gray_text_without_space_after_meta_is_kept(fake):
    fake.make("c-wish", [t("블로그"), t(" · 등록 11/20 · 하고싶은일", True), t("글쓰기", True)])
    item = todos.load(today=FRI)[0]
    assert item.title == "블로그 글쓰기" and item.kind == "wish"


def test_resolve_md_year_boundary():
    assert todos.resolve_md(12, 30, date(2027, 1, 2)) == date(2026, 12, 30)
    assert todos.resolve_md(1, 2, date(2027, 1, 2)) == date(2027, 1, 2)


# ---------- 지금 할 일 / 해야 할 일 / 카테고리 ----------

def test_add_defaults_to_now_and_goes_under_category(fake):
    fake.heading("c-now", "사이 (ALOC 6기)")
    fake.make("c-now", [t("AI 서버 연결"), t(" · 등록 11/27", True)])
    fake.heading("c-now", "포트폴리오 준비")
    fake.make("c-now", [t("레쥬메 작성"), t(" · 등록 11/27", True)])

    todos.add("K6 붙이기", category="사이 (ALOC 6기)", today=FRI)
    todos.add("경력기술서 작성", category="포트폴리오 준비", today=FRI)
    todos.add("토익스피킹 따기", "must", FRI, category="어학")   # 새 카테고리 → 제목부터 만듦
    assert fake.layout("c-now") == [
        "## 사이 (ALOC 6기)", "AI 서버 연결 · 등록 11/27", "K6 붙이기 · 등록 11/27",
        "## 포트폴리오 준비", "레쥬메 작성 · 등록 11/27", "경력기술서 작성 · 등록 11/27"]
    assert fake.layout("c-must") == ["## 어학", "토익스피킹 따기 · 등록 11/27"]
    assert todos.categories("now") == ["사이 (ALOC 6기)", "포트폴리오 준비"]
    assert {x.title: x.category for x in todos.load(today=FRI)}["K6 붙이기"] == "사이 (ALOC 6기)"


def test_uncategorized_add_goes_to_etc_when_headings_exist(fake):
    fake.heading("c-now", "사이 (ALOC 6기)")
    todos.add("빨래", today=FRI)
    assert fake.layout("c-now") == ["## 사이 (ALOC 6기)", "## 기타", "빨래 · 등록 11/27"]


def test_overdue_remembers_category_and_returns_there(fake):
    fake.heading("c-now", "사이 (ALOC 6기)")
    fake.make("c-now", [t("k6"), t(" · 📅 ", True), mention("2026-11-25"), t(" · 등록 11/20", True)])
    fake.heading("c-now", "포트폴리오 준비")
    todos.sync(FRI)
    assert fake.lines("c-overdue") == ["k6 · 📅 2026-11-25 · 🚨 2일 지남 · 등록 11/20 · 지금할일 · 📂 사이 (ALOC 6기)"]

    # 마감을 미루면 원래 카테고리 아래로 돌아감
    rt = fake.children["c-overdue"][0]["to_do"]["rich_text"]
    for x in rt:
        if x["type"] == "mention":
            x["mention"]["date"]["start"] = x["plain_text"] = "2026-12-01"
    todos.sync(FRI)
    assert fake.layout("c-now") == ["## 사이 (ALOC 6기)", "k6 · 📅 2026-12-01 · 등록 11/20", "## 포트폴리오 준비"]


def test_must_not_nagged_in_morning():
    import reports
    must = todos.Todo("x", "must", "AI Practitioner", None, date(2026, 11, 1), False, kind="must")
    now = todos.Todo("y", "now", "레쥬메 작성", None, date(2026, 11, 20), False, kind="now")
    msg = reports.morning([must, now], FRI)["description"]
    assert "레쥬메 작성" in msg and "AI Practitioner" not in msg
    assert "📌 **해야 할 일 (1)**" in reports.weekly([must], [], date(2026, 11, 29))["description"]

"""/to 자연어 명령 테스트 — LLM 응답(계획)은 가짜로 넣고, 실행 결과를 노션 가짜로 확인."""
from datetime import date

import pytest

import interactions
import llm
import nlp
import todos

FRI = date(2026, 11, 27)


def t(s, gray=False):
    rt = {"type": "text", "text": {"content": s}}
    if gray:
        rt["annotations"] = {"color": "gray"}
    return rt


@pytest.fixture
def env(fake, fake_store, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "k")
    monkeypatch.setattr(todos, "today_kst", lambda: FRI)
    fake.heading("c-now", "사이 (ALOC 6기)")
    fake.make("c-now", [t("옵저버빌리티 붙이기"), t(" · 등록 11/27", True)])
    fake.make("c-now", [t("K6 붙이기"), t(" · 등록 11/27", True)])
    fake.heading("c-now", "포트폴리오 준비")
    fake.make("c-now", [t("레쥬메 작성"), t(" · 등록 11/27", True)])
    plans = []
    monkeypatch.setattr(llm, "ask_json", lambda prompt, **kw: plans.pop(0))
    return fake, plans


def press(components, label):
    for row in components:
        for b in row["components"]:
            if b["label"] == label:
                return interactions.on_button(b["custom_id"])[0]
    raise AssertionError(label)


def test_add_goes_to_inferred_category_right_away(env):
    fake, plans = env
    plans.append({"action": "add", "title": "경력기술서 첨삭", "due": "2026-11-28", "kind": "now",
                  "category": "포트폴리오 준비", "new_category": False})
    msg, comps = nlp.handle("내일까지 경력기술서 첨삭 받기", FRI)
    assert comps == [] and "🔥 지금 할 일 › 포트폴리오 준비" in msg
    assert fake.layout("c-now")[-1] == "경력기술서 첨삭 · 📅 2026-11-28 · 등록 11/27"


def test_add_wish_and_invented_category_is_dropped(env):
    fake, plans = env
    plans.append({"action": "add", "title": "기타 배우기", "due": None, "kind": "wish", "category": "취미"})
    nlp.handle("언젠가 기타 배우고 싶다", FRI)
    assert fake.lines("c-wish") == ["기타 배우기 · 등록 11/27"]
    plans.append({"action": "add", "title": "빨래", "due": None, "kind": "now", "category": "집안일",
                  "new_category": False})   # 사용자가 말 안 한 새 카테고리 → 버림 → 기타
    nlp.handle("빨래하기", FRI)
    assert fake.layout("c-now")[-2:] == ["## 기타", "빨래 · 등록 11/27"]


def test_edit_needs_confirmation_then_moves(env):
    fake, plans = env
    plans.append({"action": "edit", "target": "K6 붙이기", "title": None, "due": "2026-12-04",
                  "kind": "must", "category": None})
    msg, comps = nlp.handle("K6 해야 할 일로 옮기고 다음주 금요일로", FRI)
    assert "마감: 마감 없음 → 12/4(금)" in msg and "구역: 🔥 지금 할 일 → 📌 해야 할 일" in msg
    assert "K6 붙이기 · 등록 11/27" in fake.lines("c-now")          # 아직 안 바뀜
    assert "수정했어요" in press(comps, "적용")
    assert fake.lines("c-must") == ["K6 붙이기 · 📅 2026-12-04 · 등록 11/27"]
    assert "K6 붙이기 · 등록 11/27" not in fake.lines("c-now")
    assert "이미 처리한" in press(comps, "적용")                     # 두 번 눌러도 한 번만


def test_edit_category_within_same_section(env):
    fake, plans = env
    plans.append({"action": "edit", "target": "K6 붙이기", "category": "포트폴리오 준비"})
    _, comps = nlp.handle("K6 포트폴리오로 옮겨", FRI)
    press(comps, "적용")
    assert fake.layout("c-now") == ["## 사이 (ALOC 6기)", "옵저버빌리티 붙이기 · 등록 11/27",
                                    "## 포트폴리오 준비", "레쥬메 작성 · 등록 11/27", "K6 붙이기 · 등록 11/27"]


def test_done_confirm_and_cancel(env):
    fake, plans = env
    plans.append({"action": "done", "target": "레쥬메 작성"})
    _, comps = nlp.handle("레쥬메 끝났어", FRI)
    assert "취소했어요" in press(comps, "취소")
    assert not fake.children["c-now"][-1]["to_do"]["checked"]
    plans.append({"action": "done", "target": "레쥬메 작성"})
    _, comps = nlp.handle("레쥬메 끝났어", FRI)
    press(comps, "완료")
    assert fake.lines("c-now")[-1] == "레쥬메 작성 · 등록 11/27 · 완료 11/27"


def test_unknown_or_wrong_target_changes_nothing(env):
    fake, plans = env
    before = fake.layout("c-now")
    plans.append({"action": "edit", "target": "옵저버빌리티", "due": "2026-11-28"})   # 목록에 없는 이름
    msg, comps = nlp.handle("옵저버빌리티 금요일로", FRI)
    assert "못 찾았어요" in msg and comps == []
    plans.append(None)                                                             # LLM 실패
    assert "이해하지 못했어요" in nlp.handle("??", FRI)[0]
    assert fake.layout("c-now") == before


def test_list(env):
    _, plans = env
    plans.append({"action": "list"})
    msg = nlp.handle("뭐 남았어?", FRI)[0]["description"]
    assert "-# 사이 (ALOC 6기)" in msg and "K6 붙이기" in msg

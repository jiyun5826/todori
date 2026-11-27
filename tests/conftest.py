"""테스트 공통: src 를 import 경로에 넣고, 노션·디코·DynamoDB·LLM 을 메모리 가짜로 바꾼다."""
import itertools
import os
import sys
from datetime import datetime, timezone

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

IDS = {"NOTION_OVERDUE_ID": "c-overdue", "NOTION_NOW_ID": "c-now", "NOTION_WISH_ID": "c-wish",
       "NOTION_MUST_ID": "c-must", "NOTION_ARCHIVE_ID": "c-archive",
       "NOTION_TODO_PAGE_ID": "todo-page", "DISCORD_USER_ID": "me"}


class FakeNotion:
    """블록을 {container_id: [block, ...]} 로 들고 있는 가짜 노션."""

    def __init__(self):
        self.children = {v: [] for k, v in IDS.items() if k.startswith("NOTION_")}
        self.ids = itertools.count(1)
        self.calls = []

    def _plain(self, rt):
        out = []
        for x in rt:
            x = dict(x)
            if x["type"] == "text":
                x["plain_text"] = x["text"]["content"]
            else:
                x["plain_text"] = x["mention"]["date"]["start"]
            out.append(x)
        return out

    def make(self, container, rich_text, checked=False, created="2026-11-20T01:00:00.000Z", after=None):
        b = {"id": f"b{next(self.ids)}", "type": "to_do", "created_time": created,
             "to_do": {"rich_text": self._plain(rich_text), "checked": checked}}
        self._place(container, b, after)
        return b

    def heading(self, container, text, after=None):
        b = {"id": f"h{next(self.ids)}", "type": "paragraph", "created_time": "2026-11-20T01:00:00.000Z",
             "paragraph": {"rich_text": [{"type": "text", "text": {"content": text}, "plain_text": text,
                                          "annotations": {"bold": True}}]}}
        self._place(container, b, after)
        return b

    def _place(self, container, b, after):
        kids = self.children[container]
        if after is None:
            kids.append(b)
        else:
            i = next(i for i, x in enumerate(kids) if x["id"] == after)
            kids.insert(i + 1, b)

    # --- notion 모듈 인터페이스 ---
    def list_children(self, cid):
        return list(self.children.get(cid, []))

    def append_children(self, cid, blocks, after=None):
        self.calls.append(("append", cid))
        out = []
        for blk in blocks:
            if blk["type"] == "to_do":
                b = self.make(cid, blk["to_do"]["rich_text"], blk["to_do"]["checked"],
                              created="2026-11-27T00:00:00.000Z", after=after)
            else:
                b = self.heading(cid, blk["paragraph"]["rich_text"][0]["text"]["content"], after=after)
            out.append(b)
            after = b["id"]
        return out

    def update_block(self, bid, payload):
        self.calls.append(("update", bid))
        for blocks in self.children.values():
            for b in blocks:
                if b["id"] == bid:
                    b["to_do"]["rich_text"] = self._plain(payload["to_do"]["rich_text"])
                    b["to_do"]["checked"] = payload["to_do"]["checked"]
                    return b

    def delete_block(self, bid):
        self.calls.append(("delete", bid))
        for k in self.children:
            self.children[k] = [b for b in self.children[k] if b["id"] != bid]

    def lines(self, cid):
        return ["".join(x["plain_text"] for x in b["to_do"]["rich_text"])
                for b in self.children[cid] if b["type"] == "to_do"]

    def layout(self, cid):
        """제목은 '## 이름', 할 일은 줄 글자로 — 순서 확인용."""
        return [("## " + b["paragraph"]["rich_text"][0]["plain_text"]) if b["type"] == "paragraph"
                else "".join(x["plain_text"] for x in b["to_do"]["rich_text"]) for b in self.children[cid]]


@pytest.fixture
def fake(monkeypatch):
    for k, v in IDS.items():
        monkeypatch.setenv(k, v)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    import notion
    f = FakeNotion()
    for name in ("list_children", "append_children", "update_block", "delete_block"):
        monkeypatch.setattr(notion, name, getattr(f, name))
    return f


@pytest.fixture
def fake_store(monkeypatch):
    import store
    data = {}
    monkeypatch.setattr(store, "get", lambda pk: data.get(pk))
    monkeypatch.setattr(store, "put", lambda pk, ttl_days=None, **a: data.__setitem__(pk, {"pk": pk, **a}))
    return data


@pytest.fixture
def dms(monkeypatch):
    import discord_api
    sent = []
    monkeypatch.setattr(discord_api, "send_dm", lambda content, components=None: sent.append((content, components)))
    return sent


def utc(s):
    return datetime.fromisoformat(s).replace(tzinfo=timezone.utc)

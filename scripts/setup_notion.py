"""CS 페이지 맨 아래에 할 일 구역 5개를 만들고 블록 ID를 출력한다. (한 번만 실행)

사용법:
  NOTION_TOKEN=secret_xxx python scripts/setup_notion.py <CS 페이지 URL 또는 ID>

만든 뒤 노션에서 4개 구역을 원하는 위치로 드래그해서 옮겨도 된다 (ID는 그대로 유지).
기존 체크리스트 항목은 지금 할 일/해야 할 일/하고 싶은 일 콜아웃 안으로 드래그하면 다음 sync 때 자동 정리된다.
"""
import json
import os
import re
import sys
import urllib.request


def req(method, path, body=None):
    r = urllib.request.Request(
        "https://api.notion.com/v1" + path, method=method,
        data=json.dumps(body).encode() if body else None,
        headers={"Authorization": f"Bearer {os.environ['NOTION_TOKEN']}",
                 "Notion-Version": "2022-06-28", "Content-Type": "application/json"})
    with urllib.request.urlopen(r) as resp:
        return json.loads(resp.read())


def text(s):
    return [{"type": "text", "text": {"content": s}}]


def callout(emoji, title, color):
    return {"object": "block", "type": "callout",
            "callout": {"rich_text": text(title), "icon": {"type": "emoji", "emoji": emoji}, "color": color}}


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    m = re.search(r"([0-9a-f]{32})", sys.argv[1].replace("-", ""))
    if not m:
        sys.exit("페이지 ID를 찾지 못했어요. 노션 페이지 URL을 그대로 넣어주세요.")
    page_id = m[1]
    blocks = [
        {"object": "block", "type": "divider", "divider": {}},
        callout("🚨", "마감 지남", "red_background"),
        callout("🔥", "지금 할 일", "orange_background"),
        callout("📌", "해야 할 일", "blue_background"),
        callout("💭", "하고 싶은 일", "gray_background"),
        {"object": "block", "type": "toggle", "toggle": {"rich_text": text("✅ 완료 보관함")}},
    ]
    out = req("PATCH", f"/blocks/{page_id}/children", {"children": blocks})["results"]
    ids = {"NotionTodoPageId": page_id, "NotionOverdueId": out[1]["id"], "NotionNowId": out[2]["id"],
           "NotionMustId": out[3]["id"], "NotionWishId": out[4]["id"], "NotionArchiveId": out[5]["id"]}
    print("\n만들었어요! sam deploy --guided 할 때 아래 값을 넣으세요:\n")
    for k, v in ids.items():
        print(f"  {k} = {v}")


if __name__ == "__main__":
    main()

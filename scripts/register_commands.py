"""디스코드 슬래시 명령어 /todo /add /wish /list /done 등록 (명령어 정의를 바꿀 때마다 다시 실행).

사용법:
  DISCORD_APP_ID=... DISCORD_BOT_TOKEN=... python scripts/register_commands.py
"""
import json
import os
import urllib.request

# integration_types 0=서버 설치, 1=사용자 설치 / contexts 0=서버, 1=봇 DM, 2=다른 DM·그룹
WHERE = {"integration_types": [0, 1], "contexts": [0, 1, 2]}

COMMANDS = [
    {"name": "todo", "description": "자연어로 뭐든지 (예: 내일까지 K6 붙이기 / K6 금요일로 미뤄줘 / 레쥬메 끝났어)", **WHERE,
     "options": [{"type": 3, "name": "text", "description": "하고 싶은 말 그대로", "required": True}]},
    {"name": "add", "description": "할 일 등록 (예: 내일까지 스페인어 암기) — 기본은 🔥 지금 할 일", **WHERE,
     "options": [
         {"type": 3, "name": "text", "description": "할 일 내용 — 마감 표현을 같이 써도 돼요", "required": True},
         {"type": 3, "name": "type", "description": "구역 (기본: 🔥 지금 할 일)", "required": False,
          "choices": [{"name": "🔥 지금 할 일", "value": "now"}, {"name": "📌 해야 할 일", "value": "must"}]},
         {"type": 3, "name": "category", "description": "카테고리 (입력하면 기존 목록이 떠요, 새 이름도 가능)",
          "required": False, "autocomplete": True},
     ]},
    {"name": "wish", "description": "💭 하고 싶은 일 등록 (예: 기타 배우기) — 재촉하지 않아요", **WHERE,
     "options": [{"type": 3, "name": "text", "description": "하고 싶은 일 — 마감을 쓰면 그때만 알려줘요", "required": True}]},
    {"name": "list", "description": "진행 중인 할 일 보기", **WHERE},
    {"name": "done", "description": "할 일 완료 처리", **WHERE,
     "options": [{"type": 3, "name": "item", "description": "완료한 할 일 (입력하면 목록이 떠요)",
                  "required": True, "autocomplete": True}]},
]


def main():
    app_id, token = os.environ["DISCORD_APP_ID"], os.environ["DISCORD_BOT_TOKEN"]
    req = urllib.request.Request(
        f"https://discord.com/api/v10/applications/{app_id}/commands", method="PUT",
        data=json.dumps(COMMANDS).encode(),
        headers={"Authorization": f"Bot {token}", "Content-Type": "application/json",
                 "User-Agent": "DiscordBot (https://github.com/todori, 1.0)"})
    with urllib.request.urlopen(req) as r:
        names = [c["name"] for c in json.loads(r.read())]
    print("등록 완료:", ", ".join("/" + n for n in names))


if __name__ == "__main__":
    main()

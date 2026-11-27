"""환경 변수 모음. Lambda 환경 변수는 template.yaml 에서 주입된다."""
import os


def env(name: str, default: str = "") -> str:
    return os.environ.get(name, default)


# Notion
NOTION_TOKEN = lambda: env("NOTION_TOKEN")
NOTION_ALOC_TOKEN = lambda: env("NOTION_ALOC_TOKEN")  # 알록 워크스페이스 (읽기 전용, 자동 감지용·선택)
NOTION_VERSION = lambda: env("NOTION_VERSION", "2022-06-28")
TODO_PAGE_ID = lambda: env("NOTION_TODO_PAGE_ID")      # CS 페이지 (자동 감지에서 제외)
OVERDUE_ID = lambda: env("NOTION_OVERDUE_ID")          # 🚨 마감 지남 콜아웃
NOW_ID = lambda: env("NOTION_NOW_ID")                    # 🔥 지금 할 일 콜아웃
WISH_ID = lambda: env("NOTION_WISH_ID")                  # 💭 하고 싶은 일 콜아웃
MUST_ID = lambda: env("NOTION_MUST_ID")              # 📌 해야 할 일 콜아웃
ARCHIVE_ID = lambda: env("NOTION_ARCHIVE_ID")          # ✅ 완료 보관함 토글

# Discord
DISCORD_PUBLIC_KEY = lambda: env("DISCORD_PUBLIC_KEY")
DISCORD_BOT_TOKEN = lambda: env("DISCORD_BOT_TOKEN")
DISCORD_APP_ID = lambda: env("DISCORD_APP_ID")
DISCORD_USER_ID = lambda: env("DISCORD_USER_ID")       # 이 사람만 봇 사용 가능 + DM 수신자
DISCORD_CHANNEL_ID = lambda: env("DISCORD_CHANNEL_ID")  # 설정하면 알림을 DM 대신 이 서버 채널로

# LLM (없으면 날짜 LLM 보조·자동 완료 감지가 꺼진다)
ANTHROPIC_API_KEY = lambda: env("ANTHROPIC_API_KEY")
ANTHROPIC_MODEL = lambda: env("ANTHROPIC_MODEL", "claude-haiku-5-5")

# 동작 설정
STALE_DAYS = lambda: int(env("STALE_DAYS", "3"))              # 마감 없이 N일 지나면 아침 요약에 포함
OWNER_NAMES = lambda: env("OWNER_NAMES", "정지윤")             # 자동 감지 시 "내 담당" 판단용
MAX_PAGES_PER_SYNC = lambda: int(env("MAX_PAGES_PER_SYNC", "5"))  # 한 번에 LLM으로 읽을 최대 페이지 수
LLM_DAILY_CAP = lambda: int(env("LLM_DAILY_CAP", "30"))  # 자동 감지 LLM 호출 하루 상한
EDIT_SETTLE_MINUTES = lambda: int(env("EDIT_SETTLE_MINUTES", "30"))  # 수정이 멈춘 뒤 N분 지나야 분석
STATE_TABLE = lambda: env("STATE_TABLE", "todori-state")


def watch_workspaces() -> list[tuple[str, str]]:
    """자동 완료 감지가 읽을 워크스페이스 (이름, 토큰). 이름은 커서 키에 쓰인다."""
    out = [("main", NOTION_TOKEN())]
    if NOTION_ALOC_TOKEN():
        out.append(("aloc", NOTION_ALOC_TOKEN()))
    return out

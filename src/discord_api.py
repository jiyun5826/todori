"""Discord REST API — 알림 보내기(채널 또는 DM), 인터랙션 응답 수정."""
import json
import urllib.error
import urllib.request

import config

API = "https://discord.com/api/v10"
# Discord 는 User-Agent 가 없으면 Cloudflare 에서 막는다
UA = "DiscordBot (https://github.com/todori, 1.0)"
_dm_channel: str | None = None


def _req(method: str, path: str, body: dict | None = None, auth: bool = True):
    headers = {"Content-Type": "application/json", "User-Agent": UA}
    if auth:
        headers["Authorization"] = f"Bot {config.DISCORD_BOT_TOKEN()}"
    req = urllib.request.Request(API + path, method=method, headers=headers,
                                 data=json.dumps(body).encode() if body is not None else None)
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            raw = r.read()
            return json.loads(raw) if raw else {}
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"discord {method} {path} -> {e.code}: {e.read()[:300]!r}") from e


def _truncate(content: str) -> str:
    return content if len(content) <= 2000 else content[:1990] + "\n…"


def _target_channel() -> str:
    """DISCORD_CHANNEL_ID 가 있으면 그 서버 채널, 없으면 주인과의 DM 채널."""
    global _dm_channel
    if config.DISCORD_CHANNEL_ID():
        return config.DISCORD_CHANNEL_ID()
    if _dm_channel is None:
        ch = _req("POST", "/users/@me/channels", {"recipient_id": config.DISCORD_USER_ID()})
        _dm_channel = ch["id"]
    return _dm_channel


def send_dm(content: "str | dict | list", components: list | None = None) -> dict:
    """알림 보내기 (이름은 예전 그대로지만, 채널 ID 가 설정돼 있으면 그 채널로 간다).
    content 가 dict 면 Embed 로 보낸다."""
    body = {"allowed_mentions": {"parse": []}}
    if isinstance(content, (dict, list)):
        body["embeds"] = content if isinstance(content, list) else [content]
    else:
        body["content"] = _truncate(content)
    if components:
        body["components"] = components
    return _req("POST", f"/channels/{_target_channel()}/messages", body)


def edit_original(token: str, content: "str | dict | list", components: list | None = None) -> dict:
    """지연 응답(type 5/6) 이후 실제 결과로 원래 메시지를 바꾼다. content 가 dict 면 Embed."""
    if isinstance(content, (dict, list)):
        body = {"content": "", "embeds": content if isinstance(content, list) else [content]}
    else:
        body = {"content": _truncate(content), "embeds": []}
    if components is not None:
        body["components"] = components
    return _req("PATCH", f"/webhooks/{config.DISCORD_APP_ID()}/{token}/messages/@original",
                body, auth=False)


def buttons(*items: tuple[str, str, int]) -> list:
    """items: (label, custom_id, style)  style 3=초록, 2=회색"""
    return [{"type": 1, "components": [
        {"type": 2, "label": label, "custom_id": cid, "style": style} for label, cid, style in items
    ]}]

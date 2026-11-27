"""EventBridge Scheduler 가 부르는 Lambda.

  {"task": "sync"}     10분마다  — 노션 정리(새 항목 해석, 마감 지남 이동, 완료일 기록) + 자동 완료 감지
  {"task": "morning"}  매일 08:00 — 정리 + 어제 완료한 것 보관함으로 + 아침 요약 DM
  {"task": "evening"}  매일 21:00 — 정리 + 내일 마감 리마인드 (일요일은 주간 회고)
"""
import autodetect
import discord_api
import reports
import todos


def handler(event, context):
    task = (event or {}).get("task", "sync")
    today = todos.today_kst()
    current = todos.sync(today)

    if task == "sync":
        n = autodetect.run([t for t in current if not t.checked])
        return {"task": task, "items": len(current), "suggestions": n}

    if task == "morning":
        moved = todos.archive_finished(today)
        discord_api.send_dm(reports.morning(todos.load(today=today), today, len(moved)))
        return {"task": task, "archived": len(moved)}

    if task == "evening":
        if today.weekday() == 6:  # 일요일
            msg = reports.weekly(current, todos.recent_archive(7, today), today)
        else:
            msg = reports.evening(current, today)
        if msg:
            discord_api.send_dm(msg)
        return {"task": task, "sent": bool(msg)}

    raise ValueError(f"unknown task: {task}")

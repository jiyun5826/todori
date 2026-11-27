"""DynamoDB 상태 저장 (자동 감지 커서, 완료 제안 버튼 정보).

테이블: pk(String) 하나, ttl 속성으로 오래된 항목 자동 삭제.
"""
import time

import config

_table = None


def _t():
    global _table
    if _table is None:
        import boto3  # Lambda 런타임에 기본 포함
        _table = boto3.resource("dynamodb").Table(config.STATE_TABLE())
    return _table


def get(pk: str) -> dict | None:
    return _t().get_item(Key={"pk": pk}).get("Item")


def put(pk: str, ttl_days: int | None = None, **attrs) -> None:
    item = {"pk": pk, **attrs}
    if ttl_days:
        item["ttl"] = int(time.time()) + ttl_days * 86400
    _t().put_item(Item=item)

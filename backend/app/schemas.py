"""通用接口契约；模块字段由领域服务持有，不再为每个模块复制一份模型类。"""
from __future__ import annotations

from typing import Any, Generic, TypeVar

from pydantic import BaseModel, Field

T = TypeVar("T")


class PageResult(BaseModel, Generic[T]):
    items: list[T]
    total: int
    page: int = 1
    size: int = 20


class Receipt(BaseModel):
    """动作回执：一笔动作一张，跟着发起它的模块走，受理时间以受理方为准。"""

    receipt_id: str
    module: str
    entity: str
    entry_id: int
    action: str
    state: str  # pending=已送受理方等待回执 / accepted=受理方已受理
    submitted_at: str
    accepted_at: str | None = None
    message: str


class ActionResult(BaseModel):
    ok: bool
    message: str
    entry: dict[str, Any] | None = None
    receipt: Receipt | None = None


class EntryPayload(BaseModel):
    values: dict[str, Any] = Field(default_factory=dict)
    remark: str | None = None


class ActionPayload(BaseModel):
    action: str
    remark: str | None = None
    # 覆盖模块默认受理耗时（秒）；0 表示同步受理。不传则走模块 ASYNC_ACTIONS 配置。
    accept_delay_seconds: float | None = None

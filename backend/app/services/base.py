"""模块服务基类：共享查询、登记、动作和统计骨架，业务差异留在各模块文件。"""
from __future__ import annotations

from datetime import timedelta
from typing import Any

from app.store import store, utcnow


class BaseModuleService:
    MODULE = ""
    ENTITY = ""
    LIST_FIELDS: list[str] = []
    REQUIRED_FIELDS: list[str] = []
    STATUS_ORDER: list[str] = []
    ACTION_RULES: dict[str, str] = {}
    NEGATIVE_ACTIONS: list[str] = []
    REF_FIELDS: list[str] = []
    # 需要外部受理方（船台/船闸）确认的动作：动作名 → 默认受理耗时（秒）。
    # 这类动作先登记 pending 回执，受理方回执到达时才真正改状态。
    ASYNC_ACTIONS: dict[str, float] = {}

    def list_entries(
        self,
        *,
        filters: dict[str, str] | None = None,
        keyword: str | None = None,
        status: str | None = None,
        page: int = 1,
        size: int = 20,
    ) -> tuple[list[dict[str, Any]], int]:
        self.settle_due_receipts()
        rows = list(store.rows(self.MODULE))
        for field, expected in (filters or {}).items():
            if field in self.LIST_FIELDS:
                rows = [
                    row for row in rows
                    if expected.casefold() in str(row.get(field, "")).casefold()
                ]
        if keyword and self.LIST_FIELDS:
            field = self.LIST_FIELDS[0]
            rows = [row for row in rows if keyword.casefold() in str(row.get(field, "")).casefold()]
        if status:
            rows = [row for row in rows if row.get("status") == status]
        total = len(rows)
        start = (page - 1) * size
        return rows[start:start + size], total

    def get_entry(self, entry_id: int) -> dict[str, Any] | None:
        self.settle_due_receipts()
        return store.find(self.MODULE, entry_id)

    def create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        missing = [
            field for field in self.REQUIRED_FIELDS
            if not str(values.get(field) or "").strip()
        ]
        if missing:
            return None, missing
        rows = store.rows(self.MODULE)
        entry = {"id": max((int(row.get("id", 0)) for row in rows), default=0) + 1}
        entry.update({field: values.get(field) for field in self.LIST_FIELDS})
        # 跨模块引用字段也写入
        for field in self.REF_FIELDS:
            if field in values:
                val = values.get(field)
                if val is not None and val != "":
                    try:
                        entry[field] = int(val)
                    except (ValueError, TypeError):
                        entry[field] = val
        entry["status"] = self.STATUS_ORDER[0]
        entry["pending"] = True
        entry["abnormal"] = False
        rows.append(entry)
        return entry, []

    def run_action(
        self,
        entry_id: int,
        action: str,
        accept_delay_seconds: float | None = None,
    ) -> tuple[dict[str, Any] | None, str, dict[str, Any] | None]:
        """执行动作并登记回执。

        返回 (记录, 提示语, 回执)。同步动作回执直接是 accepted；
        ASYNC_ACTIONS 里的动作（或调用方指定了受理耗时）先挂 pending，
        受理时间到达后由 settle_due_receipts 补记 accepted 并改记录状态。
        """
        self.settle_due_receipts()
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档", None
        target = self.ACTION_RULES.get(action)
        if target is None:
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围", None
        if accept_delay_seconds is None:
            accept_delay_seconds = self.ASYNC_ACTIONS.get(action, 0.0)
        submitted_at = utcnow()
        if accept_delay_seconds > 0:
            # 已送受理方，等回执：记录状态暂不变化，回执为 pending。
            receipt = store.add_receipt(
                module=self.MODULE, entity=self.ENTITY, entry_id=entry_id, action=action,
                state="pending", submitted_at=submitted_at.isoformat(), accepted_at=None,
                accept_after=(submitted_at + timedelta(seconds=accept_delay_seconds)),
                target_status=target,
                message=f"{self.ENTITY}「{action}」已送受理方，等待受理回执",
            )
            return entry, receipt["message"], receipt
        self._apply_target(entry, action, target)
        receipt = store.add_receipt(
            module=self.MODULE, entity=self.ENTITY, entry_id=entry_id, action=action,
            state="accepted", submitted_at=submitted_at.isoformat(),
            accepted_at=submitted_at.isoformat(), accept_after=None, target_status=target,
            message=f"{self.ENTITY}已{action}",
        )
        return entry, receipt["message"], receipt

    def _apply_target(self, entry: dict[str, Any], action: str, target: str) -> None:
        entry["status"] = target
        entry["pending"] = target != self.STATUS_ORDER[-1]
        entry["abnormal"] = action in self.NEGATIVE_ACTIONS

    def settle_due_receipts(self) -> None:
        """把已到受理时间的 pending 回执补记为 accepted。

        accepted_at 记受理方实际受理的时刻（accept_after），而不是发现它的时刻——
        回复可能迟到，受理时间不能跟着迟到。
        """
        now = utcnow()
        for receipt in store.receipts_for(self.MODULE):
            if receipt["state"] != "pending":
                continue
            accept_after = receipt.get("accept_after")
            if accept_after is None or accept_after > now:
                continue
            receipt["state"] = "accepted"
            receipt["accepted_at"] = accept_after.isoformat()
            receipt["accept_after"] = None
            receipt["message"] = f"{self.ENTITY}已{receipt['action']}"
            entry = store.find(self.MODULE, receipt["entry_id"])
            if entry is not None:
                self._apply_target(entry, receipt["action"], receipt["target_status"])

    def get_receipt(self, receipt_id: str) -> dict[str, Any] | None:
        """按回执号查本模块的回执；别模块的同号记录在这里查不到。"""
        self.settle_due_receipts()
        receipt = store.find_receipt(receipt_id)
        if receipt is None or receipt["module"] != self.MODULE:
            return None
        return receipt

    def list_receipts(self, entry_id: int) -> list[dict[str, Any]]:
        self.settle_due_receipts()
        return store.receipts_for(self.MODULE, entry_id)

    def domain_snapshot(self) -> dict[str, Any]:
        """返回本模块的状态统计与业务对象，供其他模块读取。"""
        rows = store.rows(self.MODULE)
        by_status = {
            status: sum(1 for row in rows if row.get("status") == status)
            for status in self.STATUS_ORDER
        }
        return {
            "module": self.MODULE,
            "entity": self.ENTITY,
            "artifact": f"{self.ENTITY}状态记录",
            "count": len(rows),
            "by_status": by_status,
            "abnormal": sum(1 for row in rows if row.get("abnormal")),
        }

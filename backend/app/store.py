"""内存数据仓库：给每个业务模块准备一份可筛选、可流转的示例数据。

真实项目里这里会换成数据库访问层；当前实现只依赖标准库，保证克隆下来就能起。
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from app.seed import SEED_ROWS


def utcnow() -> datetime:
    """统一取当前时间（UTC），回执的提交/受理时间都走这里，方便测试替换。"""
    return datetime.now(timezone.utc)


class Store:
    def __init__(self) -> None:
        self._tables: dict[str, list[dict[str, Any]]] = {
            name: [dict(row) for row in rows] for name, rows in SEED_ROWS.items()
        }
        # 动作回执台账：同一值班窗口里航次#1 与过闸#1 的记录号相同，
        # 只能靠 (module, receipt_id) 区分，所以回执全局统一编号、按模块归口。
        self._receipts: list[dict[str, Any]] = []
        self._receipt_seq = 0

    def module_names(self) -> list[str]:
        return sorted(self._tables)

    def rows(self, module: str) -> list[dict[str, Any]]:
        return self._tables.setdefault(module, [])

    def find(self, module: str, entry_id: int) -> dict[str, Any] | None:
        for row in self.rows(module):
            if int(row.get("id", 0)) == entry_id:
                return row
        return None

    # ── 动作回执 ────────────────────────────────────────────────

    def add_receipt(self, **fields: Any) -> dict[str, Any]:
        """登记一笔动作回执并返回。回执号全局唯一，落台账后不再改写动作与模块。"""
        self._receipt_seq += 1
        receipt = {"receipt_id": f"RCPT-{self._receipt_seq:06d}", **fields}
        self._receipts.append(receipt)
        return receipt

    def find_receipt(self, receipt_id: str) -> dict[str, Any] | None:
        for receipt in self._receipts:
            if receipt["receipt_id"] == receipt_id:
                return receipt
        return None

    def receipts_for(self, module: str, entry_id: int | None = None) -> list[dict[str, Any]]:
        return [
            receipt for receipt in self._receipts
            if receipt["module"] == module
            and (entry_id is None or receipt["entry_id"] == entry_id)
        ]

    def overview(self) -> dict[str, object]:
        modules: list[dict[str, object]] = []
        for name in self.module_names():
            rows = self.rows(name)
            modules.append({
                "name": name,
                "created": len(rows),
                "pending": sum(1 for row in rows if row.get("pending")),
                "abnormal": sum(1 for row in rows if row.get("abnormal")),
            })
        cards = [
            {"label": "业务模块", "value": len(modules)},
            {"label": "今日新增", "value": sum(int(item["created"]) for item in modules)},
            {"label": "待处理", "value": sum(int(item["pending"]) for item in modules)},
            {"label": "异常量", "value": sum(int(item["abnormal"]) for item in modules)},
        ]
        return {"cards": cards, "modules": modules}


store = Store()

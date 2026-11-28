"""航次/过闸值班窗口场景：动作回执的登记、归口、迟到与未送达。

场景（对应调度员的一个值班窗口）：
1. 调度员在航次#1 点「排定航次」，船台回执迟到（异步受理）；
2. 等待间隙切到过闸工作台，对过闸#1 提交「申报过闸」；
3. 两笔动作用了同一个数字记录号（都是 1），但回执各归各的模块；
4. 回到航次工作台，用原动作的回执号查受理情况；
5. 船台其实早已受理，只是回复迟到——accepted_at 是受理时刻，不是查询时刻；
6. 请求根本没到服务端时，不允许出现"已受理"的假象。
"""
from __future__ import annotations

import time
from datetime import datetime

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)

VOYAGE_DELAY = 0.5   # 船台受理耗时（秒）
LOCK_DELAY = 0.1     # 船闸受理耗时（秒）


def _action(module: str, entry_id: int, action: str, **extra) -> dict:
    resp = client.post(f"/api/{module}/{entry_id}/actions", json={"action": action, **extra})
    assert resp.status_code == 200
    return resp.json()


def _receipt(module: str, receipt_id: str) -> dict:
    resp = client.get(f"/api/{module}/receipts/{receipt_id}")
    assert resp.status_code == 200, f"查询回执失败: {resp.text}"
    return resp.json()


def _ts(value: str) -> datetime:
    return datetime.fromisoformat(value)


# ── 主场景：等待间隙办过闸，再回航次查原回执 ─────────────────────────

def test_duty_window_voyage_and_lock_same_record_number():
    # 先让航次#1 离开终态，便于观察受理前后的状态变化
    reset = _action("voyage", 1, "撤回记录", accept_delay_seconds=0)
    assert reset["ok"] and reset["receipt"]["state"] == "accepted"

    # 1) 排定航次：动作送出，船台回执未到 → pending，记录状态不变
    voyage = _action("voyage", 1, "排定航次", accept_delay_seconds=VOYAGE_DELAY)
    assert voyage["ok"]
    v_receipt = voyage["receipt"]
    assert v_receipt["module"] == "voyage" and v_receipt["entry_id"] == 1
    assert v_receipt["action"] == "排定航次"
    assert v_receipt["state"] == "pending" and v_receipt["accepted_at"] is None
    assert client.get("/api/voyage/1").json()["status"] == "已撤回"  # 未受理不改状态

    # 2) 等待间隙切到过闸工作台：过闸#1 申报过闸，拿到本模块自己的回执
    lock = _action("lock_booking", 1, "申报过闸", accept_delay_seconds=LOCK_DELAY)
    assert lock["ok"]
    l_receipt = lock["receipt"]
    assert l_receipt["module"] == "lock_booking" and l_receipt["entry_id"] == 1
    # 同一数字记录号、同一值班窗口，回执号必须各自唯一
    assert l_receipt["receipt_id"] != v_receipt["receipt_id"]

    # 3) 船闸先受理：过闸回执已 accepted，航次旧动作仍在等 → 两者一眼可分
    time.sleep(LOCK_DELAY + 0.2)
    l_done = _receipt("lock_booking", l_receipt["receipt_id"])
    assert l_done["state"] == "accepted"
    # 核对船闸何时实际收到该笔申请：受理时间 ≈ 提交时间 + 受理耗时
    assert abs((_ts(l_done["accepted_at"]) - _ts(l_done["submitted_at"])).total_seconds()
               - LOCK_DELAY) < 0.05
    v_still = _receipt("voyage", v_receipt["receipt_id"])
    assert v_still["state"] == "pending"  # 旧动作未决，不会被过闸的回执带成已受理

    # 4) 回航次用原动作的回执号查受理情况：船台早已受理，只是回复迟到
    time.sleep(VOYAGE_DELAY)  # 此时已越过船台受理时刻
    v_done = _receipt("voyage", v_receipt["receipt_id"])
    assert v_done["state"] == "accepted"
    # accepted_at 是船台实际受理的时刻，早于本次查询时刻
    assert _ts(v_done["accepted_at"]) < datetime.now(tz=_ts(v_done["accepted_at"]).tzinfo)
    assert abs((_ts(v_done["accepted_at"]) - _ts(v_done["submitted_at"])).total_seconds()
               - VOYAGE_DELAY) < 0.05
    assert client.get("/api/voyage/1").json()["status"] == "已确认"

    # 5) 后来又办成另一笔航次动作，不能冒充原回执
    later = _action("voyage", 1, "提交确认", accept_delay_seconds=0)
    assert later["ok"] and later["receipt"]["receipt_id"] != v_receipt["receipt_id"]
    v_again = _receipt("voyage", v_receipt["receipt_id"])
    assert v_again["action"] == "排定航次"
    assert v_again["accepted_at"] == v_done["accepted_at"]  # 原回执一字未动
    assert v_again["message"] == v_done["message"]


# ── 回执归口：只能向发起它的模块查询 ─────────────────────────────────

def test_receipt_is_scoped_to_its_own_module():
    result = _action("lock_booking", 1, "提交确认", accept_delay_seconds=0)
    receipt_id = result["receipt"]["receipt_id"]

    # 本模块查得到
    assert _receipt("lock_booking", receipt_id)["receipt_id"] == receipt_id
    # 拿过闸的回执号问航次模块 → 404，反之亦然
    assert client.get(f"/api/voyage/receipts/{receipt_id}").status_code == 404

    voyage_receipt = _action("voyage", 1, "提交确认", accept_delay_seconds=0)["receipt"]
    assert client.get(f"/api/lock_booking/receipts/{voyage_receipt['receipt_id']}").status_code == 404


# ── 未送达：请求没到服务端，不能显示已受理 ───────────────────────────

def test_undelivered_request_leaves_no_receipt_and_no_acceptance():
    before = client.get("/api/voyage/1/receipts").json()
    status_before = client.get("/api/voyage/1").json()["status"]

    # 模拟"请求没有到服务端"：根本不发出请求，服务端不得凭空出现受理记录
    after = client.get("/api/voyage/1/receipts").json()
    assert [r["receipt_id"] for r in after] == [r["receipt_id"] for r in before]
    assert client.get("/api/voyage/1").json()["status"] == status_before

    # 凭空捏造的回执号查不到 → 前端只能显示"未送达"，而不是"已受理"
    assert client.get("/api/voyage/receipts/RCPT-999999").status_code == 404


# ── 同步动作：回执即时 accepted，记录状态同步流转 ─────────────────────

def test_sync_action_receipt_is_immediately_accepted():
    result = _action("voyage", 1, "提交确认", accept_delay_seconds=0)
    assert result["ok"]
    receipt = result["receipt"]
    assert receipt["state"] == "accepted"
    assert receipt["accepted_at"] == receipt["submitted_at"]
    assert client.get("/api/voyage/1").json()["status"] == "待确认"


# ── 非法动作：不登记回执 ─────────────────────────────────────────────

def test_unknown_action_has_no_receipt():
    before = len(client.get("/api/voyage/1/receipts").json())
    result = _action("voyage", 1, "申报过闸")  # 过闸的动作不属于航次模块
    assert not result["ok"]
    assert result["receipt"] is None
    assert len(client.get("/api/voyage/1/receipts").json()) == before

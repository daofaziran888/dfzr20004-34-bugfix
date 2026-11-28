/** 值班回执夹：同一个值班窗口里办过的动作回执，跨工作台切换不丢。
 *
 * 放在组件外的模块级状态里：调度员从航次切去过闸再切回来，
 * 航次那笔「排定航次」的回执还在，能继续用原回执号查受理情况。
 */
import { reactive } from 'vue'

import { fetchReceipt } from '@/api/backend-service'
import type { ActionResult } from '@/data/types'

export type DutyReceiptState = 'pending' | 'accepted' | 'undelivered'

export type DutyReceipt = {
  localId: number
  /** 服务端回执号；请求未送达时为 null（没有回执可查） */
  receiptId: string | null
  /** 发起动作的模块，登记后不再改变；查询受理情况只认这个模块 */
  moduleKey: string
  entryId: number
  action: string
  state: DutyReceiptState
  submittedAt: string
  acceptedAt: string | null
  message: string
}

export const dutyReceipts = reactive<DutyReceipt[]>([])

let localSeq = 0

/** 动作拿到服务端应答后登记回执（pending 或 accepted 以服务端为准）。 */
export function trackActionResult(
  moduleKey: string,
  entryId: number,
  action: string,
  result: ActionResult,
): DutyReceipt {
  const receipt = result.receipt ?? null
  const item: DutyReceipt = {
    localId: ++localSeq,
    receiptId: receipt?.receipt_id ?? null,
    moduleKey,
    entryId,
    action,
    state: receipt?.state === 'pending' ? 'pending' : 'accepted',
    submittedAt: receipt?.submitted_at ?? new Date().toISOString(),
    acceptedAt: receipt?.accepted_at ?? null,
    message: result.message,
  }
  dutyReceipts.unshift(item)
  return item
}

/** 请求没送到服务端：只准记「未送达」，绝不能显示成已受理。 */
export function trackUndelivered(
  moduleKey: string,
  entryId: number,
  action: string,
  detail: string,
): DutyReceipt {
  const item: DutyReceipt = {
    localId: ++localSeq,
    receiptId: null,
    moduleKey,
    entryId,
    action,
    state: 'undelivered',
    submittedAt: new Date().toISOString(),
    acceptedAt: null,
    message: `请求未送达${moduleKey}服务，未受理（${detail}）`,
  }
  dutyReceipts.unshift(item)
  return item
}

/** 用原动作的回执号查受理情况；查询目标模块取自回执本身。 */
export async function refreshDutyReceipt(item: DutyReceipt): Promise<void> {
  if (!item.receiptId) return // 未送达的没有服务端回执，保持未送达
  try {
    const receipt = await fetchReceipt(item.moduleKey, item.receiptId)
    item.state = receipt.state === 'pending' ? 'pending' : 'accepted'
    item.acceptedAt = receipt.accepted_at
    item.message = receipt.message
  } catch (error) {
    item.message = error instanceof Error ? error.message : '回执查询失败'
  }
}

/** 刷新回执夹里所有待受理的回执（回到工作台时自动补查一次）。 */
export async function refreshPendingReceipts(): Promise<void> {
  await Promise.all(
    dutyReceipts.filter((item) => item.state === 'pending').map(refreshDutyReceipt),
  )
}

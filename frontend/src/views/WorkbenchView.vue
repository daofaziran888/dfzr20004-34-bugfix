<template>
  <section class="page" :data-module="meta.key">
    <header class="page-head">
      <div>
        <h2>{{ meta.name }}</h2>
        <p class="page-desc">{{ meta.desc }}</p>
      </div>
      <div class="page-actions">
        <button class="btn primary" data-testid="open-create" type="button" @click="openCreate">
          登记{{ meta.entity }}
        </button>
        <button class="btn" data-testid="export" type="button" @click="exportRows">
          导出{{ meta.name }}清单
        </button>
      </div>
    </header>

    <div class="stat-row">
      <article v-for="item in stats" :key="item.label" class="stat-card">
        <span class="stat-label">{{ item.label }}</span>
        <strong class="stat-value">{{ item.value }}</strong>
      </article>
    </div>

    <p class="status-legend">
      <span v-for="item in statusSummary" :key="item.status" class="legend-item">
        {{ item.status }}：{{ item.count }}
      </span>
    </p>

    <form class="filter-bar" @submit.prevent="reload">
      <label v-for="field in filterFields" :key="field" class="filter-item">
        <span>{{ field }}</span>
        <input v-model="filters[field]" :data-testid="`filter-${field}`" :placeholder="`按${field}检索`" />
      </label>
      <button class="btn" data-testid="query" type="submit">查询</button>
      <button class="btn ghost" data-testid="reset" type="button" @click="resetFilters">重置条件</button>
    </form>

    <table class="data-table">
      <thead>
        <tr>
          <th v-for="column in meta.fields" :key="column">{{ column }}</th>
          <th>当前状态</th>
          <th>可执行动作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="row in rows" :key="String(row.id)" :data-testid="`row-${row.id}`" :data-status="String(row.status)">
          <td v-for="column in meta.fields" :key="column">{{ row[column] ?? '—' }}</td>
          <td>{{ row.status }}</td>
          <td class="row-actions">
            <button
              v-for="action in meta.actions"
              :key="action"
              class="link"
              type="button"
              :data-testid="`action-${row.id}-${action}`"
              @click="runAction(action, row)"
            >
              {{ action }}
            </button>
          </td>
        </tr>
        <tr v-if="!rows.length">
          <td :colspan="meta.fields.length + 2" class="empty-state">
            暂无{{ meta.name }}数据，可先登记{{ meta.entity }}
          </td>
        </tr>
      </tbody>
    </table>

    <section v-if="dutyReceipts.length" class="receipt-tray" data-testid="receipt-tray">
      <h3>值班回执</h3>
      <p class="receipt-hint">同一值班窗口的动作回执，跨工作台保留；受理情况按回执所属模块查询。</p>
      <ul class="receipt-list">
        <li
          v-for="item in dutyReceipts"
          :key="item.localId"
          class="receipt-item"
          :data-testid="`receipt-${item.localId}`"
          :data-state="item.state"
        >
          <span class="receipt-title">
            {{ moduleName(item.moduleKey) }} #{{ item.entryId }} · {{ item.action }}
          </span>
          <span class="receipt-id">回执号：{{ item.receiptId ?? '—（未送达，无回执）' }}</span>
          <span class="receipt-state" :data-state="item.state">{{ receiptStateLabels[item.state] }}</span>
          <span class="receipt-time">提交：{{ formatTime(item.submittedAt) }}</span>
          <span v-if="item.acceptedAt" class="receipt-time">受理：{{ formatTime(item.acceptedAt) }}</span>
          <span class="receipt-message">{{ item.message }}</span>
          <button
            v-if="item.state === 'pending'"
            class="link"
            type="button"
            :data-testid="`receipt-refresh-${item.localId}`"
            @click="refreshDutyReceipt(item)"
          >
            查询受理情况
          </button>
        </li>
      </ul>
    </section>

    <div v-if="showCreate" class="modal-backdrop" data-testid="create-modal">
      <form class="modal" @submit.prevent="submitCreate">
        <h3>登记{{ createMeta.entity }}</h3>
        <label v-for="field in createMeta.fields" :key="field" class="create-field">
          <span>{{ field }}</span>
          <input v-model="createValues[field]" :data-testid="`create-${field}`" required />
        </label>
        <!-- 跨模块引用字段输入 -->
        <label v-for="ref in createRefFields" :key="ref" class="create-field">
          <span>{{ ref }}</span>
          <input v-model="createValues[ref]" :data-testid="`create-${ref}`" :placeholder="`关联${ref}`" />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="showCreate = false">取消</button>
          <button class="btn primary" data-testid="submit-create" type="submit" :disabled="creating">
            {{ creating ? '提交中…' : '确认登记' }}
          </button>
        </div>
      </form>
    </div>

    <footer class="page-foot">
      <span>共 {{ total }} 条{{ meta.name }}记录</span>
      <span v-if="errorMessage" class="error-text">{{ errorMessage }}</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'

import {
  createEntry,
  downloadEntries,
  listEntries,
  moduleMeta,
  runAction as applyAction,
} from '@/api/backend-service'
import { fetchJson } from '@/api/client'
import {
  dutyReceipts,
  refreshDutyReceipt,
  refreshPendingReceipts,
  trackActionResult,
  trackUndelivered,
  type DutyReceiptState,
} from '@/data/receipts'
import type { EntryRow, ModuleMeta } from '@/data/types'

const props = defineProps<{ moduleKey: string }>()

// 工作台元数据跟着路由走：从航次切到过闸，列表、按钮、表单立即换成过闸的
const meta = computed<ModuleMeta>(() => moduleMeta(props.moduleKey))
const rows = ref<EntryRow[]>([])
const total = ref(0)
const errorMessage = ref('')
const filters = ref<Record<string, string>>({})
const filterFields = computed(() => meta.value.fields.slice(0, 3))
const showCreate = ref(false)
const creating = ref(false)
const createValues = ref<Record<string, string>>({})
// 登记表单只提交给打开它时的那个模块
const createModuleKey = ref('')

// 跨模块引用字段（从模块配置读取）
const refFieldMap: Record<string, string[]> = {
  vessel: [],
  crew: ['vessel_id'],
  route: [],
  voyage: ['vessel_id', 'route_id'],
  lock_booking: ['voyage_id'],
  cargo_manifest: ['voyage_id'],
  load_plan: ['voyage_id', 'cargo_manifest_id'],
  fuel_supply: ['vessel_id', 'voyage_id'],
  port_berth: ['vessel_id', 'voyage_id'],
  water_gauge: ['route_id'],
  weather_alert: ['route_id'],
  cargo_damage: ['voyage_id', 'cargo_manifest_id'],
  maintenance: ['vessel_id'],
  toll_fee: ['voyage_id', 'vessel_id'],
  ais_track: ['voyage_id', 'vessel_id'],
  incident_log: ['voyage_id', 'route_id'],
  discharge: ['voyage_id', 'cargo_manifest_id'],
  season_ban: ['route_id'],
}
const refFields = computed(() => refFieldMap[meta.value.key] ?? [])
const createMeta = computed<ModuleMeta>(() =>
  createModuleKey.value ? moduleMeta(createModuleKey.value) : meta.value,
)
const createRefFields = computed(() => refFieldMap[createMeta.value.key] ?? [])

// Pipeline 面板
const pipelineLabels: Record<string, { label: string; path: string }> = {
  voyage: { label: '航次全程跟踪', path: '/api/pipeline/voyage/' },
  vessel: { label: '船舶运营全景', path: '/api/pipeline/vessel/' },
  cargo_damage: { label: '货损追溯链', path: '/api/pipeline/damage/' },
  route: { label: '航线安全状态', path: '/api/pipeline/route/' },
  cargo_manifest: { label: '运单装卸核验', path: '/api/pipeline/manifest/' },
}

async function loadPipeline(moduleKey: string, row: EntryRow) {
  const info = pipelineLabels[moduleKey]
  if (!info) return
  try {
    await fetchJson(`${info.path}${row.id}/full-track`)
  } catch {
    // pipeline 数据加载失败不影响主流程
  }
}

function openCreate() {
  // 锁定发起模块：之后即使切走，这张表单也只提交给打开它的业务模块
  createModuleKey.value = meta.value.key
  createValues.value = Object.fromEntries(meta.value.fields.map((field) => [field, '']))
  errorMessage.value = ''
  showCreate.value = true
}

// 动作按钮只向渲染它的模块提交：点击瞬间锁定模块与记录号
async function runAction(action: string, row: EntryRow) {
  const moduleKey = meta.value.key
  const entryId = Number(row.id)
  errorMessage.value = ''
  try {
    const result = await applyAction(moduleKey, entryId, action)
    if (!result.ok) throw new Error(result.message) // 业务驳回只提示，不进回执夹
    // 回执登记进值班回执夹（全局状态，跨工作台不丢）
    trackActionResult(moduleKey, entryId, action, result)
    // 迟到的响应只在仍停留在发起模块时才刷新本页，不许覆盖别的模块
    if (props.moduleKey !== moduleKey) return
    if (pipelineLabels[moduleKey]) {
      await loadPipeline(moduleKey, row)
    }
    await reload()
  } catch (error) {
    const detail = error instanceof Error ? error.message : '操作失败'
    if (detail.startsWith('接口请求失败')) {
      // 请求没送到服务端：只准记未送达，不能显示已受理
      trackUndelivered(moduleKey, entryId, action, detail)
    }
    if (props.moduleKey === moduleKey) {
      errorMessage.value = detail
    }
  }
}

const stats = computed(() => [
  { label: meta.value.metrics[0], value: total.value },
  { label: meta.value.metrics[1], value: rows.value.filter((row) => row.status === meta.value.statuses[1]).length },
  {
    label: meta.value.metrics[2],
    value: rows.value.filter((row) => row.status === meta.value.statuses[meta.value.statuses.length - 1]).length,
  },
])
const statusSummary = computed(() =>
  meta.value.statuses.map((status) => ({
    status,
    count: rows.value.filter((row) => String(row.status) === status).length,
  })),
)

function resetFilters() {
  filters.value = {}
  void reload()
}

async function exportRows() {
  const moduleKey = meta.value.key
  errorMessage.value = ''
  try {
    await downloadEntries(moduleKey, filters.value)
  } catch (error) {
    if (props.moduleKey === moduleKey) {
      errorMessage.value = error instanceof Error ? error.message : '导出失败'
    }
  }
}

async function submitCreate() {
  // 提交给打开表单的那个模块，而不是当前地址栏碰巧停在哪
  const moduleKey = createModuleKey.value || meta.value.key
  creating.value = true
  errorMessage.value = ''
  try {
    const result = await createEntry(moduleKey, createValues.value)
    if (!result.ok) throw new Error(result.message)
    showCreate.value = false
    if (props.moduleKey === moduleKey) {
      await reload()
    }
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '登记失败'
  } finally {
    creating.value = false
  }
}

// 列表请求序号：只有最新一次、且仍属于当前模块的响应允许落库到页面
let listSeq = 0

async function reload() {
  const moduleKey = props.moduleKey
  const seq = ++listSeq
  errorMessage.value = ''
  try {
    const payload = await listEntries(moduleKey, filters.value)
    if (moduleKey !== props.moduleKey || seq !== listSeq) return // 迟到的响应直接丢弃
    rows.value = payload.items
    total.value = payload.total
  } catch (error) {
    if (moduleKey !== props.moduleKey || seq !== listSeq) return
    errorMessage.value = error instanceof Error ? error.message : '业务列表读取失败'
  }
}

// 切换模块：换掉列表与表单状态、重新取数，并补查上一窗口留下的待受理回执
watch(
  () => props.moduleKey,
  () => {
    filters.value = {}
    rows.value = []
    total.value = 0
    errorMessage.value = ''
    showCreate.value = false
    void reload()
    void refreshPendingReceipts()
  },
)

const receiptStateLabels: Record<DutyReceiptState, string> = {
  pending: '待受理',
  accepted: '已受理',
  undelivered: '未送达',
}

function moduleName(key: string): string {
  return moduleMeta(key).name
}

function formatTime(iso: string): string {
  const match = /T(\d{2}:\d{2}:\d{2})/.exec(iso)
  return match ? match[1] : iso
}

onMounted(() => {
  void reload()
  void refreshPendingReceipts()
})
</script>

<style scoped>
.receipt-tray {
  margin-top: 1rem;
  border: 1px solid #d7e0ea;
  border-radius: 8px;
  padding: 0.75rem 1rem;
  background: #f8fafc;
}
.receipt-tray h3 {
  margin: 0 0 0.25rem;
  font-size: 0.95rem;
}
.receipt-hint {
  margin: 0 0 0.5rem;
  color: #64748b;
  font-size: 0.8rem;
}
.receipt-list {
  list-style: none;
  margin: 0;
  padding: 0;
  display: flex;
  flex-direction: column;
  gap: 0.4rem;
}
.receipt-item {
  display: flex;
  flex-wrap: wrap;
  gap: 0.5rem 1rem;
  align-items: baseline;
  font-size: 0.85rem;
}
.receipt-state[data-state='accepted'] {
  color: #15803d;
  font-weight: 600;
}
.receipt-state[data-state='pending'] {
  color: #b45309;
  font-weight: 600;
}
.receipt-state[data-state='undelivered'] {
  color: #b91c1c;
  font-weight: 600;
}
.receipt-message {
  color: #475569;
}
</style>

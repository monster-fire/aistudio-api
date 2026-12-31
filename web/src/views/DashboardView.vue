<script setup lang="ts">
import { computed, onUnmounted, ref, watch } from 'vue'
import { useAccountsStore } from '@/stores/accounts.ts'
import { useSystemStore } from '@/stores/system.ts'
import { usePolling } from '@/composables/usePolling.ts'
import { usePageRefresh } from '@/composables/usePageRefresh.ts'
import StatCard from '@/components/ui/StatCard.vue'
import ModelStatsTable from '@/components/dashboard/ModelStatsTable.vue'
import QuickApiExamples from '@/components/dashboard/QuickApiExamples.vue'
import CallLogsTimeRangePicker from '@/components/logs/CallLogsTimeRangePicker.vue'
import { systemApi } from '@/api/system.ts'
import { resolveCallRecordTimeBounds, callRecordTimeRangeLabel, type CallRecordTimeFilter } from '@/components/logs/callRecordTimeRange.ts'
import type { CallRecordsResponse } from '@/types/system.ts'
import type { ModelStatItem } from '@/types/stats.ts'
import {
  UserCheck,
  Users,
  Activity,
  AlertTriangle,
  Brain,
  Database,
} from 'lucide-vue-next'

const accountsStore = useAccountsStore()
const systemStore = useSystemStore()
const timeFilter = ref<CallRecordTimeFilter>({ range: '24h' })
const callRecords = ref<CallRecordsResponse | null>(null)
const callRecordsLoading = ref(false)
const callRecordsError = ref<string | null>(null)
let callRecordsController: AbortController | undefined
let callRecordsRequestId = 0

const emptySummary = {
  total: 0,
  success: 0,
  rate_limited: 0,
  error: 0,
  prompt_tokens: 0,
  completion_tokens: 0,
  reasoning_tokens: 0,
  cached_tokens: 0,
  total_tokens: 0,
  avg_duration_ms: 0,
  avg_ttft_ms: null,
}

const selectedRangeLabel = computed(() => callRecordTimeRangeLabel(timeFilter.value))
const rangeSummary = computed(() => callRecords.value?.summary ?? emptySummary)

function normalizeModelName(name: string) {
  return name.replace(/^models\//i, '').toLowerCase()
}

const rangeModelStats = computed<Record<string, ModelStatItem>>(() => {
  const summaries = callRecords.value?.model_summaries ?? {}
  const runtimeModels = systemStore.stats?.models ?? {}
  const result: Record<string, ModelStatItem> = {}

  for (const [model, summary] of Object.entries(summaries)) {
    const runtimeEntry = Object.entries(runtimeModels).find(
      ([runtimeModel]) => normalizeModelName(runtimeModel) === normalizeModelName(model),
    )
    const runtimeStats = runtimeEntry?.[1]
    const displayKey = runtimeEntry?.[0] ?? model
    result[displayKey] = {
      ...summary,
      // Account quota details are live values from the runtime stats endpoint.
      // Request and token counters above always come from the selected range.
      account_breakdown: runtimeStats?.account_breakdown,
      finish_reasons: runtimeStats?.finish_reasons,
    }
  }

  return result
})

const activeAccountDisplay = computed(() => {
  const acc = accountsStore.activeAccount
  if (!acc) return '无激活账号'
  const sub = acc.auth_user != null && acc.auth_user !== '' ? ` (u/${acc.auth_user})` : ''
  return (acc.email || acc.name || acc.id) + sub
})

const activeAccountTierDisplay = computed(() => {
  const acc = accountsStore.activeAccount
  if (!acc) return undefined
  return `订阅: ${acc.tier || 'Free'}`
})

const totalAccountsCount = computed(() => accountsStore.accountRows.length)

const availableAccountsCount = computed(() => {
  const total = totalAccountsCount.value
  if (total === 0) return 0
  const available = accountsStore.accountRows.filter((a) => a.is_available !== false && a.enabled !== false).length
  return Math.min(available, total)
})

const reasoningTokensDisplay = computed(() => {
  const tokens = rangeSummary.value.reasoning_tokens || 0
  return tokens.toLocaleString()
})

const cachedTokensDisplay = computed(() => {
  const tokens = rangeSummary.value.cached_tokens || 0
  return tokens.toLocaleString()
})

async function loadRangeStats() {
  callRecordsController?.abort()
  const controller = new AbortController()
  callRecordsController = controller
  const requestId = ++callRecordsRequestId
  callRecordsLoading.value = true
  callRecordsError.value = null

  try {
    const bounds = resolveCallRecordTimeBounds(timeFilter.value)
    const response = await systemApi.getCallRecords(
      { limit: 1, ...bounds },
      { signal: controller.signal },
    )
    if (requestId === callRecordsRequestId) {
      callRecords.value = response
    }
  } catch (err: unknown) {
    if (controller.signal.aborted || requestId !== callRecordsRequestId) return
    callRecordsError.value = err instanceof Error ? err.message : '获取时间范围统计失败'
  } finally {
    if (requestId === callRecordsRequestId) {
      callRecordsLoading.value = false
    }
  }
}

async function loadData() {
  await Promise.all([
    accountsStore.fetchAll(),
    systemStore.fetchStats(),
    loadRangeStats(),
  ])
}

watch(timeFilter, () => {
  void loadRangeStats()
}, { deep: true })

usePageRefresh(loadData)
usePolling(loadData, 10000, { key: 'dashboard-data' })

onUnmounted(() => {
  callRecordsController?.abort()
})
</script>

<template>
  <div class="space-y-6">
    <div class="glass-panel flex flex-col gap-3 p-3 sm:flex-row sm:items-center sm:justify-between sm:p-4">
      <div class="min-w-0">
        <div class="flex items-center gap-2">
          <Activity class="size-4 shrink-0 text-cyan-300" />
          <h2 class="text-sm font-semibold text-gray-100">
            统计时间范围
          </h2>
          <span
            v-if="callRecordsLoading"
            class="text-[11px] text-cyan-200/70"
          >
            更新中…
          </span>
        </div>
        <p class="mt-1 text-[11px] text-gray-400">
          顶部指标和模型调用统计按所选范围计算，账号状态与展开的配额明细保持实时。
          <span
            v-if="callRecordsError"
            class="text-rose-300"
          >{{ callRecordsError }}</span>
        </p>
      </div>
      <div class="w-full shrink-0 sm:w-64">
        <CallLogsTimeRangePicker v-model="timeFilter" />
      </div>
    </div>

    <!-- Stat Cards Grid -->
    <div class="grid grid-cols-2 lg:grid-cols-3 gap-3 xl:gap-4">
      <StatCard
        class="col-span-2 sm:col-span-1"
        label="当前激活账号"
        :value="activeAccountDisplay"
        :sub-value="activeAccountTierDisplay"
        :color="accountsStore.activeAccount ? 'green' : 'default'"
      >
        <template #icon>
          <UserCheck class="w-4 h-4 text-emerald-600" />
        </template>
      </StatCard>

      <StatCard
        class="col-span-2 sm:col-span-1"
        accent="mint"
        label="可用账号"
        :value="`${availableAccountsCount} / ${totalAccountsCount}`"
        color="default"
      >
        <template #icon>
          <Users class="w-4 h-4 text-brand-600" />
        </template>
      </StatCard>

      <StatCard
        accent="violet"
        label="总请求数"
        :value="rangeSummary.total"
        :sub-value="`成功 ${rangeSummary.success}`"
        color="default"
      >
        <template #icon>
          <Activity class="w-4 h-4 text-blue-600" />
        </template>
      </StatCard>

      <StatCard
        accent="pink"
        label="429 配额耗尽"
        :value="rangeSummary.rate_limited"
        :color="rangeSummary.rate_limited > 0 ? 'amber' : 'default'"
      >
        <template #icon>
          <AlertTriangle class="w-4 h-4 text-amber-500" />
        </template>
      </StatCard>

      <StatCard
        label="思考 Tokens"
        :value="reasoningTokensDisplay"
        color="default"
      >
        <template #icon>
          <Brain class="w-4 h-4 text-purple-600" />
        </template>
      </StatCard>

      <StatCard
        accent="mint"
        label="缓存 Tokens"
        :value="cachedTokensDisplay"
        color="default"
      >
        <template #icon>
          <Database class="w-4 h-4 text-teal-600" />
        </template>
      </StatCard>
    </div>

    <!-- Model Statistics Table with Account Breakdown Accordion -->
    <ModelStatsTable
      :stats="rangeModelStats"
      :range-label="selectedRangeLabel"
    />

    <!-- Quick API Reference Snippets -->
    <QuickApiExamples />
  </div>
</template>

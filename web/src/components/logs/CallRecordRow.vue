<script setup lang="ts">
import { computed, useId } from 'vue'
import { AlertTriangle, ArrowDown, ArrowUp, Check, CheckCircle2, ChevronRight, Copy, XCircle } from 'lucide-vue-next'
import Badge from '@/components/ui/Badge.vue'
import { useClipboard } from '@/composables/useClipboard.ts'
import type { CallRecordItem } from '@/types/system.ts'
import {
  formatCooldown, formatDate, formatDurationMs, formatPreciseDuration,
  formatRateLimitTag, maskEmail, waitTone,
} from '@/utils/format.ts'
import CallRecordMetrics from './CallRecordMetrics.vue'
import CallRequestDetails from './CallRequestDetails.vue'
import { summaryLabel } from './callRecordPresentation.ts'

const props = defineProps<{
  record: CallRecordItem
  expanded: boolean
  maskEmails: boolean
}>()

const emit = defineEmits<{ toggle: [] }>()
const detailsId = useId()
const { copy, copied } = useClipboard()

// 同一份显示数据供正文、悬浮提示与复制操作使用，原始记录不变。
const row = computed(() => {
  const rec = props.record
  if (!props.maskEmails) return rec
  return {
    ...rec,
    account_name: maskEmail(rec.account_name || ''),
    account_id: maskEmail(rec.account_id || ''),
    auth_user: maskEmail(rec.auth_user || ''),
    tier: maskEmail(rec.tier || ''),
    model: maskEmail(rec.model),
    endpoint: maskEmail(rec.endpoint),
    error_message: maskEmail(rec.error_message || ''),
    finish_reason: rec.finish_reason && maskEmail(rec.finish_reason),
    request_id: rec.request_id && maskEmail(rec.request_id),
    attempt_details: rec.attempt_details?.map(attempt => ({
      ...attempt,
      reason: attempt.reason && maskEmail(attempt.reason),
    })),
  }
})

const succeeded = computed(() => row.value.status === 'success')
const limited = computed(() => row.value.status === 'rate_limited' || row.value.http_status === 429)
const statusLabel = computed(() => succeeded.value ? '成功' : limited.value ? '限流' : '错误')
const summaryColor = computed(() => {
  if (limited.value) return 'text-amber-300'
  if (!succeeded.value) return 'text-rose-300'
  if (row.value.finish_reason && row.value.finish_reason !== 'STOP') return 'text-amber-300'
  return 'text-emerald-300'
})
const startedAt = computed(() => {
  const end = Date.parse(row.value.timestamp)
  if (!Number.isFinite(end) || row.value.duration_ms <= 0) return null
  return new Date(end - row.value.duration_ms)
})
</script>

<template>
  <tr
    class="cursor-pointer font-sans tabular-nums transition-colors hover:bg-cyan-400/5"
    :class="{ 'bg-cyan-400/5': expanded }"
    @click="emit('toggle')"
  >
    <td class="px-1 py-2.5 text-center md:pl-2">
      <button
        type="button"
        :aria-expanded="expanded"
        :aria-controls="expanded ? detailsId : undefined"
        :aria-label="expanded ? '收起调用详情' : '展开调用详情'"
        class="inline-flex size-6 cursor-pointer items-center justify-center rounded-md hover:bg-cyan-400/10"
        :class="expanded ? 'text-cyan-300' : 'text-gray-500'"
      >
        <ChevronRight
          class="size-3.5 transition-transform"
          :class="{ 'rotate-90': expanded }"
        />
      </button>
    </td>
    <td class="hidden px-3 py-2.5 text-gray-500 md:table-cell">
      <time
        class="block max-w-18 font-mono leading-5"
        :datetime="row.timestamp"
        :title="row.timestamp"
      >{{ formatDate(row.timestamp, { withSeconds: true }) }}</time>
    </td>
    <td class="px-1 py-2.5 whitespace-nowrap max-md:w-px md:px-3">
      <Badge
        :variant="succeeded ? 'green' : limited ? 'amber' : 'red'"
        size="sm"
      >
        <component
          :is="succeeded ? CheckCircle2 : limited ? AlertTriangle : XCircle"
          class="mr-1 hidden size-3 sm:block"
        />
        {{ statusLabel }} {{ row.http_status }}
      </Badge>
      <div
        v-if="row.cooldown_seconds"
        class="mt-1 text-[11px] text-amber-300"
      >
        {{ formatRateLimitTag(row.dimension, row.limit_unit) }} {{ formatCooldown(row.cooldown_seconds) }}
      </div>
    </td>
    <td class="px-1 py-2.5 md:max-w-0 md:min-w-36 md:px-3">
      <div
        class="font-mono font-semibold text-gray-900 max-md:[overflow-wrap:anywhere] md:truncate"
        :title="row.model"
      >
        {{ row.model || '—' }}
      </div>
      <div class="mt-0.5 text-[11px] text-gray-500">
        <span
          class="hidden truncate md:block"
          :title="row.endpoint"
        >{{ row.endpoint }}{{ row.stream ? ' · SSE' : '' }}</span>
        <span class="md:hidden">{{ formatDate(row.timestamp, { withSeconds: true }) }}</span>
      </div>
    </td>
    <td class="hidden min-w-28 max-w-0 px-3 py-2.5 md:table-cell">
      <div
        class="truncate text-gray-800"
        :title="row.account_name || row.account_id"
      >
        {{ row.account_name || row.account_id || '—' }}
      </div>
      <div class="mt-0.5 flex items-center gap-2 text-[11px] text-gray-500">
        <span v-if="row.auth_user">u/{{ row.auth_user }}</span>
        <span
          v-if="row.tier"
          class="truncate text-violet-300"
        >{{ row.tier }}</span>
      </div>
    </td>
    <td class="hidden px-3 py-2.5 text-right font-mono leading-5 whitespace-nowrap md:table-cell">
      <template v-if="row.total_tokens || row.prompt_tokens || row.completion_tokens">
        <div title="输入 Token">
          <ArrowUp class="inline size-3 text-cyan-300" />
          <span class="sr-only">输入</span> {{ row.prompt_tokens.toLocaleString() }}
        </div>
        <div title="输出 Token（含思考）">
          <ArrowDown class="inline size-3 text-emerald-300" />
          <span class="sr-only">输出</span> {{ row.completion_tokens.toLocaleString() }}
        </div>
      </template>
      <span
        v-else
        class="text-gray-500"
      >—</span>
    </td>
    <td class="px-2 py-2.5 text-right leading-4.5 whitespace-nowrap max-md:w-px md:px-3">
      <div
        class="font-semibold text-gray-900"
        :title="formatPreciseDuration(row.duration_ms)"
      >
        {{ formatDurationMs(row.duration_ms) }}
      </div>
      <div
        v-if="row.ttft_ms != null || row.wait_ms != null"
        :class="waitTone(row.ttft_ms ?? row.wait_ms)"
        :title="formatPreciseDuration(row.ttft_ms ?? row.wait_ms)"
      >
        {{ row.ttft_ms != null ? '首包' : '等待' }} {{ formatDurationMs(row.ttft_ms ?? row.wait_ms) }}
      </div>
      <div
        v-if="row.output_ms != null"
        class="text-gray-500"
        :title="formatPreciseDuration(row.output_ms)"
      >
        输出 {{ formatDurationMs(row.output_ms) }}
      </div>
    </td>
    <td class="hidden min-w-28 max-w-0 px-3 py-2.5 md:table-cell">
      <div
        class="truncate font-medium"
        :class="summaryColor"
        :title="row.finish_reason || undefined"
      >
        {{ summaryLabel(row) }}
      </div>
      <div
        v-if="row.error_message"
        class="mt-0.5 truncate text-[11px] text-gray-500"
      >
        {{ row.error_message }}
      </div>
    </td>
  </tr>

  <tr
    v-if="expanded"
    class="bg-slate-950/30 font-sans"
  >
    <td
      :id="detailsId"
      colspan="8"
      class="px-3 py-4 md:px-6"
    >
      <CallRequestDetails
        :details="row"
        :request-id="row.request_id || row.id"
      >
        <dl class="grid grid-cols-2 gap-x-5 gap-y-2 sm:grid-cols-4 [&_dd]:mt-1 [&_dd]:break-all [&_dd]:text-gray-900 [&_dt]:text-gray-500">
          <div>
            <dt>记录 ID</dt>
            <dd class="font-mono">
              {{ row.id }}
            </dd>
          </div>
          <div>
            <dt>账号 ID</dt>
            <dd class="font-mono">
              {{ row.account_id || '—' }}
            </dd>
          </div>
          <div>
            <dt title="按本条记录的结束时间和总耗时推算">
              开始时间
            </dt>
            <dd>{{ formatDate(startedAt, { withSeconds: true }) }}</dd>
          </div>
          <div>
            <dt>结束时间</dt>
            <dd>{{ formatDate(row.timestamp, { withSeconds: true }) }}</dd>
          </div>
        </dl>
        <div class="flex flex-wrap gap-x-4 gap-y-1 break-all">
          <span>{{ row.account_name || '—' }} {{ row.tier }}</span>
          <span>{{ row.endpoint }}{{ row.stream ? ' · SSE' : '' }}</span>
          <span
            v-if="!succeeded"
            :class="summaryColor"
          >{{ summaryLabel(row) }} · HTTP {{ row.http_status }}</span>
          <span
            v-if="limited"
            class="text-amber-300"
          >
            {{ formatRateLimitTag(row.dimension, row.limit_unit) }}
            <template v-if="row.limit_value != null">上限 {{ row.limit_value }}</template>
            <template v-if="row.cooldown_seconds"> · 冷却 {{ formatCooldown(row.cooldown_seconds) }} ({{ row.cooldown_seconds }}s)</template>
          </span>
        </div>
        <div
          v-if="row.error_message"
          class="rounded-lg border border-rose-400/20 bg-rose-400/5 p-3"
        >
          <div class="mb-1.5 flex items-center justify-between text-rose-300">
            <h4 class="font-semibold">
              错误详情
            </h4>
            <button
              type="button"
              class="inline-flex cursor-pointer items-center gap-1 rounded px-1.5 py-1 hover:bg-rose-400/10"
              @click="copy(row.error_message, 'error', '已复制错误信息')"
            >
              <component
                :is="copied ? Check : Copy"
                class="size-3.5"
              />{{ copied ? '已复制' : '复制错误' }}
            </button>
          </div>
          <pre class="font-mono leading-relaxed break-all whitespace-pre-wrap text-gray-800">{{ row.error_message }}</pre>
        </div>
        <CallRecordMetrics :record="row" />
      </CallRequestDetails>
    </td>
  </tr>
</template>

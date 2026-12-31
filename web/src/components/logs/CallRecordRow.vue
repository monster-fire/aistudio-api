<script setup lang="ts">
import { computed } from 'vue'
import type { CallRecordItem } from '@/types/system.ts'
import Badge from '@/components/ui/Badge.vue'
import CallRequestDetails from './CallRequestDetails.vue'
import {
  formatCooldown,
  formatDate,
  formatDurationMs,
  formatRateLimitTag,
} from '@/utils/format.ts'
import {
  AlertTriangle,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  XCircle,
} from 'lucide-vue-next'

const props = defineProps<{
  record: CallRecordItem
  expanded: boolean
}>()

// completion 已包含思考，缓存与工具用量单列，均不重复计入构成条。
const tokenSegments = computed(() => {
  const { prompt_tokens, completion_tokens, reasoning_tokens } = props.record
  const reasoning = reasoning_tokens || 0
  const segments = [
    { label: '输入', count: prompt_tokens, color: 'bg-blue-500' },
    { label: '正文', count: Math.max(0, completion_tokens - reasoning), color: 'bg-emerald-500' },
    { label: '思考', count: reasoning, color: 'bg-violet-500' },
  ].filter(segment => segment.count > 0)
  const total = segments.reduce((sum, segment) => sum + segment.count, 0)
  return segments.map(segment => ({ ...segment, percent: (100 * segment.count / total).toFixed(1) }))
})

const emit = defineEmits<{
  toggle: []
}>()

function statusLabel(rec: CallRecordItem): string {
  if (rec.status === 'success') return `成功 ${rec.http_status}`
  if (rec.status === 'rate_limited') {
    const dimTag = formatRateLimitTag(rec.dimension, rec.limit_unit)
    const dimPrefix = dimTag ? `429 ${dimTag}` : '429'
    return rec.cooldown_seconds
      ? `${dimPrefix} (${formatCooldown(rec.cooldown_seconds)})`
      : `${dimPrefix} 限流`
  }
  return `错误 ${rec.http_status}`
}
</script>

<template>
  <tr
    class="hover:bg-gray-50/80 transition-colors cursor-pointer"
    :class="{
      'bg-rose-50/30': record.status === 'rate_limited' || record.status === 'error',
    }"
    @click="emit('toggle')"
  >
    <td class="py-3 px-1 md:px-3 text-center text-gray-400">
      <button
        type="button"
        :aria-expanded="expanded"
        :aria-label="expanded ? '收起调用详情' : '展开调用详情'"
        class="cursor-pointer"
      >
        <ChevronDown
          v-if="expanded"
          class="w-3.5 h-3.5 inline"
        />
        <ChevronRight
          v-else
          class="w-3.5 h-3.5 inline"
        />
      </button>
    </td>
    <td class="hidden md:table-cell py-3 px-3 text-gray-600 whitespace-nowrap">
      {{ formatDate(record.timestamp, { withSeconds: true }) }}
    </td>
    <td class="py-3 px-1 md:px-3 md:whitespace-nowrap">
      <Badge
        :variant="record.status === 'success' ? 'green' : record.status === 'rate_limited' ? 'amber' : 'red'"
        size="sm"
      >
        <span class="inline-flex items-center gap-1">
          <CheckCircle2
            v-if="record.status === 'success'"
            class="w-3 h-3"
          />
          <AlertTriangle
            v-else-if="record.status === 'rate_limited'"
            class="w-3 h-3"
          />
          <XCircle
            v-else
            class="w-3 h-3"
          />
          <span>{{ statusLabel(record) }}</span>
        </span>
      </Badge>
    </td>
    <td class="py-3 px-1 md:px-3 max-md:break-all">
      <div class="md:hidden text-[10px] text-gray-500">
        {{ formatDate(record.timestamp, { withSeconds: true }) }}
      </div>
      <div class="font-semibold text-gray-900">
        {{ record.model || '-' }}
      </div>
      <div class="text-[10px] text-gray-400">
        {{ record.endpoint }}{{ record.stream ? ' · SSE' : '' }}
      </div>
    </td>
    <td class="hidden md:table-cell py-3 px-3">
      <div
        v-if="record.account_name || record.account_id"
        class="text-gray-800 font-sans font-medium truncate max-w-[180px]"
        :title="record.account_id"
      >
        {{ record.account_name || record.account_id }}
      </div>
      <div
        v-if="record.account_id"
        class="text-[10px] text-gray-400 flex items-center gap-1.5"
      >
        <span v-if="record.auth_user">u/{{ record.auth_user }}</span>
        <span
          v-if="record.tier"
          class="px-1 rounded bg-gray-100 text-gray-600"
        >{{ record.tier }}</span>
      </div>
      <span
        v-else
        class="text-gray-400"
      >-</span>
    </td>
    <td class="hidden md:table-cell py-3 px-3 text-right whitespace-nowrap text-gray-700">
      <span v-if="record.total_tokens > 0">
        {{ record.prompt_tokens.toLocaleString() }} / {{ record.completion_tokens.toLocaleString() }}
      </span>
      <span
        v-else
        class="text-gray-400"
      >-</span>
    </td>
    <td class="py-3 px-2 md:px-3 text-right whitespace-nowrap text-gray-600">
      <div>{{ formatDurationMs(record.duration_ms) }}</div>
      <div
        v-if="record.ttft_ms"
        class="text-[10px] text-gray-400"
      >
        TTFT {{ formatDurationMs(record.ttft_ms) }}
      </div>
    </td>
    <td class="hidden md:table-cell py-3 px-4 max-w-[260px]">
      <div
        v-if="record.error_message"
        class="text-rose-700 truncate font-sans"
        :title="record.error_message"
      >
        {{ record.error_message }}
      </div>
      <div
        v-else-if="record.finish_reason"
        class="text-gray-500"
      >
        {{ record.finish_reason }}
      </div>
      <span
        v-else
        class="text-gray-400"
      >-</span>
    </td>
  </tr>

  <!-- Expanded Detail Row -->
  <tr
    v-if="expanded"
    class="bg-gray-50/70"
  >
    <td
      colspan="8"
      class="px-2 md:px-6 py-3"
    >
      <div class="bg-white rounded-xl border border-gray-200 p-3.5 text-xs space-y-2">
        <div class="grid grid-cols-2 sm:grid-cols-4 gap-3 font-mono text-[11px] break-all">
          <div>
            <span class="text-gray-400 block">记录 ID</span>
            <span class="text-gray-800">{{ record.id }}</span>
          </div>
          <div>
            <span class="text-gray-400 block">账号 ID</span>
            <span class="text-gray-800">{{ record.account_id || '-' }}</span>
            <span class="md:hidden block text-gray-500">{{ record.account_name }}</span>
          </div>
          <div>
            <span class="text-gray-400 block">Tokens（输入 / 输出）</span>
            <span class="text-gray-800">{{ record.prompt_tokens.toLocaleString() }} / {{ record.completion_tokens.toLocaleString() }}</span>
            <span
              v-if="record.generation_tokens_per_second != null"
              class="block text-gray-600"
            >生成速率 {{ record.generation_tokens_per_second.toFixed(1) }} tok/s</span>
          </div>
          <div>
            <span class="text-gray-400 block">限流策略 / 冷却</span>
            <span class="text-gray-800">
              <template v-if="record.cooldown_seconds">
                禁用 {{ formatCooldown(record.cooldown_seconds) }} ({{ record.cooldown_seconds }}s)
                <span v-if="record.limit_unit"> · {{ record.limit_unit }}</span>
                <span v-if="record.limit_value !== null && record.limit_value !== undefined"> (limit={{ record.limit_value }})</span>
              </template>
              <template v-else>
                -
              </template>
            </span>
          </div>
        </div>

        <div
          v-if="tokenSegments.length"
          class="space-y-1.5 py-1"
        >
          <div
            class="flex h-1.5 gap-px overflow-hidden rounded-full"
            aria-hidden="true"
          >
            <span
              v-for="segment in tokenSegments"
              :key="segment.label"
              :class="segment.color"
              :style="{ flexGrow: segment.count }"
            />
          </div>
          <div class="flex flex-wrap items-center gap-x-4 gap-y-1 text-gray-600 font-sans tabular-nums">
            <span
              v-for="segment in tokenSegments"
              :key="segment.label"
              class="inline-flex items-center gap-1.5"
            >
              <span
                class="h-2 w-2 rounded-sm"
                :class="segment.color"
              />
              {{ segment.label }} {{ segment.count.toLocaleString() }} ({{ segment.percent }}%)
            </span>
            <span v-if="record.cached_tokens">缓存命中 {{ record.cached_tokens.toLocaleString() }}</span>
          </div>
        </div>
        <CallRequestDetails
          :details="record"
          :request-id="record.request_id"
        />

        <div
          v-if="record.error_message"
          class="pt-2 border-t border-gray-100"
        >
          <span class="text-[11px] font-semibold text-rose-700 block mb-1">错误摘要</span>
          <pre class="text-[11px] text-rose-800 bg-rose-50/60 border border-rose-200/70 rounded-lg p-2.5 whitespace-pre-wrap break-all font-mono">{{ record.error_message }}</pre>
        </div>
      </div>
    </td>
  </tr>
</template>

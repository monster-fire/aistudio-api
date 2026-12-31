<script setup lang="ts">
import { ref } from 'vue'
import { Clock3, Eye, EyeOff, RefreshCw, Search, Trash2 } from 'lucide-vue-next'
import Button from '@/components/ui/Button.vue'
import type { CallRecordsAccountOption } from '@/types/system.ts'
import { maskEmail } from '@/utils/format.ts'
import type { CallRecordStatusFilter, CallRecordTimeRange } from './useCallRecords.ts'

const props = defineProps<{
  statusFilter: CallRecordStatusFilter
  timeRange: CallRecordTimeRange
  maskEmails: boolean
  modelFilter: string
  accountFilter: string
  searchQuery: string
  autoRefresh: boolean
  loading: boolean
  clearing: boolean
  total: number
  models: string[]
  accounts: CallRecordsAccountOption[]
}>()

const emit = defineEmits<{
  'update:statusFilter': [val: CallRecordStatusFilter]
  'update:timeRange': [val: CallRecordTimeRange]
  'update:maskEmails': [val: boolean]
  'update:modelFilter': [val: string]
  'update:accountFilter': [val: string]
  'update:searchQuery': [val: string]
  'update:autoRefresh': [val: boolean]
  refresh: []
  clear: []
}>()

const statusOptions: Array<{ key: CallRecordStatusFilter; label: string }> = [
  { key: 'all', label: '全部' },
  { key: 'success', label: '成功' },
  { key: 'rate_limited', label: '429 限流' },
  { key: 'error', label: '错误' },
  { key: 'timeout', label: '超时' },
  { key: 'retried', label: '发生重试' },
]

const timeOptions: Array<{ key: CallRecordTimeRange; label: string }> = [
  { key: 'all', label: '全部时间' },
  { key: '15m', label: '最近 15 分钟' },
  { key: '1h', label: '最近 1 小时' },
  { key: 'today', label: '今天' },
  { key: '24h', label: '最近 24 小时' },
]
const editingSearch = ref(false)

function accountLabel(account: CallRecordsAccountOption) {
  const label = account.auth_user ? `${account.name} (u/${account.auth_user})` : account.name
  return props.maskEmails ? maskEmail(label) : label
}
</script>

<template>
  <div class="space-y-3 border-b border-gray-200/80 p-3 sm:p-4">
    <div class="flex flex-wrap items-center justify-between gap-3">
      <div
        role="group"
        aria-label="快捷筛选"
        class="grid w-full grid-cols-3 gap-1 rounded-xl border border-gray-200/70 bg-slate-950/30 p-1 sm:flex sm:w-auto"
      >
        <button
          v-for="opt in statusOptions"
          :key="opt.key"
          type="button"
          :aria-pressed="statusFilter === opt.key"
          class="min-h-8 cursor-pointer rounded-lg text-xs font-medium whitespace-nowrap transition-colors sm:px-2 xl:px-2.5"
          :class="statusFilter === opt.key
            ? 'bg-cyan-400/15 text-cyan-200 ring-1 ring-cyan-300/35 shadow-[inset_0_0_15px_#22d3ee15]'
            : 'text-gray-600 hover:bg-gray-100 hover:text-gray-900'"
          @click="emit('update:statusFilter', opt.key)"
        >
          {{ opt.label }}
        </button>
      </div>

      <div class="flex flex-1 items-center justify-between gap-1.5 sm:justify-end sm:gap-2">
        <label class="inline-flex min-h-8 cursor-pointer items-center gap-1.5 text-xs whitespace-nowrap text-gray-700 select-none sm:mr-1">
          <input
            :checked="autoRefresh"
            type="checkbox"
            class="size-3.5 cursor-pointer rounded accent-cyan-300"
            @change="emit('update:autoRefresh', ($event.target as HTMLInputElement).checked)"
          >
          <span>自动刷新</span>
        </label>

        <button
          type="button"
          :aria-pressed="maskEmails"
          :title="maskEmails ? '显示完整邮箱' : '隐藏调用记录中的邮箱'"
          class="inline-flex min-h-8 cursor-pointer items-center gap-1 rounded-lg border px-1.5 text-xs whitespace-nowrap transition-colors sm:px-2.5"
          :class="maskEmails ? 'border-violet-400/40 bg-violet-500/15 text-violet-200' : 'border-gray-200 text-gray-700 hover:bg-gray-100'"
          @click="emit('update:maskEmails', !maskEmails)"
        >
          <component
            :is="maskEmails ? EyeOff : Eye"
            class="size-3.5"
          />
          邮箱脱敏
        </button>
        <Button
          variant="secondary"
          size="sm"
          title="刷新调用记录和进度"
          aria-label="刷新"
          :loading="loading"
          @click="emit('refresh')"
        >
          <RefreshCw
            v-if="!loading"
            class="size-3.5"
          />
          <span class="hidden sm:inline">刷新</span>
        </Button>

        <Button
          variant="danger"
          size="sm"
          title="清空所有调用记录"
          aria-label="清空记录"
          :loading="clearing"
          :disabled="total === 0"
          @click="emit('clear')"
        >
          <Trash2
            v-if="!clearing"
            class="size-3.5"
          />
          <span class="hidden sm:inline">清空记录</span>
        </Button>
      </div>
    </div>

    <div class="grid grid-cols-2 gap-2 md:grid-cols-[9rem_1fr_1fr_1.5fr] md:gap-3">
      <div class="relative min-w-0">
        <Clock3 class="pointer-events-none absolute top-1/2 left-2.5 size-3.5 -translate-y-1/2 text-cyan-300" />
        <select
          aria-label="时间范围"
          :value="timeRange"
          class="filter-field pl-7"
          @change="emit('update:timeRange', ($event.target as HTMLSelectElement).value as CallRecordTimeRange)"
        >
          <option
            v-for="opt in timeOptions"
            :key="opt.key"
            :value="opt.key"
          >
            {{ opt.label }}
          </option>
        </select>
      </div>
      <select
        aria-label="模型"
        :value="modelFilter"
        class="filter-field pl-2.5"
        @change="emit('update:modelFilter', ($event.target as HTMLSelectElement).value)"
      >
        <option value="">
          全部模型
        </option>
        <option
          v-for="m in models"
          :key="m"
          :value="m"
        >
          {{ maskEmails ? maskEmail(m) : m }}
        </option>
      </select>

      <select
        aria-label="账号"
        :value="accountFilter"
        class="filter-field pl-2.5"
        @change="emit('update:accountFilter', ($event.target as HTMLSelectElement).value)"
      >
        <option value="">
          全部账号
        </option>
        <option
          v-for="acc in accounts"
          :key="acc.id"
          :value="acc.id"
        >
          {{ accountLabel(acc) }}
        </option>
      </select>

      <div class="relative min-w-0">
        <Search class="w-3.5 h-3.5 text-gray-400 absolute left-3 top-1/2 -translate-y-1/2 pointer-events-none" />
        <input
          :value="maskEmails && !editingSearch ? maskEmail(searchQuery) : searchQuery"
          type="search"
          aria-label="搜索请求 ID、模型、账号或错误"
          placeholder="搜索请求 ID、模型、账号或错误"
          class="filter-field pl-8"
          @focus="editingSearch = true"
          @blur="editingSearch = false"
          @input="emit('update:searchQuery', ($event.target as HTMLInputElement).value)"
        >
      </div>
    </div>
  </div>
</template>

<style scoped>
@reference "../../assets/main.css";

.filter-field {
  @apply h-9 w-full min-w-0 rounded-lg border border-gray-200 bg-slate-950/30 pr-2 text-xs text-gray-800 transition-colors focus:border-cyan-400/70 focus:ring-2 focus:ring-cyan-400/15 focus:outline-none;
}
</style>

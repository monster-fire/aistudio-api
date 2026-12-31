<script setup lang="ts">
import { Archive, ChevronDown, Trash2 } from 'lucide-vue-next'
import Button from '@/components/ui/Button.vue'
import type { ReplayStatus, ReplayUpdate } from '@/types/system.ts'
import { formatCooldown } from '@/utils/format.ts'

const props = defineProps<{ replay: ReplayStatus; busy: boolean }>()
const emit = defineEmits<{ update: [update: ReplayUpdate]; clear: [] }>()

const switches = [
  { key: 'enabled', label: '断线回放' },
  { key: 'keep_receiving', label: '断线续收' },
] as const

function formatBytes(bytes: number) {
  if (bytes < 1024) return `${bytes} B`
  const mib = bytes >= 1024 * 1024
  const size = bytes / (mib ? 1024 * 1024 : 1024)
  return `${Number(size.toFixed(1))} ${mib ? 'MiB' : 'KiB'}`
}

function changeLimit(event: Event) {
  const select = event.target as HTMLSelectElement
  const value = Number(select.value)
  // 等接口返回后再展示新值，保存失败时保留原值。
  select.value = String(props.replay.max_detached)
  emit('update', { max_detached: value })
}
</script>

<template>
  <details class="group border-t border-gray-100 text-xs text-gray-600">
    <summary class="flex flex-wrap items-center gap-x-3 gap-y-1 px-4 py-3 cursor-pointer list-none">
      <span class="inline-flex items-center gap-2 font-semibold text-gray-800">
        <Archive class="h-4 w-4 text-brand-600" />
        回放管理
      </span>
      <span
        v-if="!replay.available"
        class="text-amber-700"
      >未配置 API Key</span>
      <span v-else-if="!replay.enabled">已关闭</span>
      <template v-else>
        <span>{{ replay.keep_receiving ? `续收中 ${replay.detached} / ${replay.max_detached}` : '续收已关闭' }}</span>
        <span>待回放 {{ replay.pending }}</span>
        <span class="tabular-nums">{{ formatBytes(replay.bytes) }} / {{ formatBytes(replay.total_bytes) }}</span>
      </template>
      <ChevronDown class="ml-auto h-3.5 w-3.5 group-open:rotate-180" />
    </summary>
    <div class="px-4 pb-4 space-y-3">
      <div class="rounded-xl bg-gray-50 px-3 py-2 flex flex-wrap items-center gap-x-5 gap-y-1.5 tabular-nums">
        <span>缓存 {{ replay.entries }} / {{ replay.max_entries }} 条</span>
        <span>占用 {{ formatBytes(replay.bytes) }} / {{ formatBytes(replay.total_bytes) }}</span>
        <span>单条上限 {{ formatBytes(replay.entry_bytes) }}</span>
        <span>断线后 {{ formatCooldown(replay.ttl_seconds) }} 过期</span>
      </div>
      <div class="flex flex-wrap items-center gap-x-5 gap-y-3">
        <button
          v-for="{ key, label } in switches"
          :key="key"
          type="button"
          role="switch"
          :aria-checked="replay[key]"
          :disabled="busy || (!replay.available && !replay[key]) || (key === 'keep_receiving' && !replay.enabled)"
          class="inline-flex items-center gap-2 cursor-pointer disabled:opacity-50 disabled:cursor-not-allowed"
          @click="emit('update', { [key]: !replay[key] })"
        >
          <span
            class="inline-flex h-5 w-9 rounded-full border-2 border-transparent transition-colors"
            :class="replay[key] ? 'bg-emerald-500' : 'bg-gray-300'"
          >
            <span
              class="h-4 w-4 rounded-full bg-white shadow-sm transition-transform"
              :class="{ 'translate-x-4': replay[key] }"
            />
          </span>
          {{ label }}
        </button>
        <label class="inline-flex items-center gap-2">
          续收并发上限
          <select
            :value="replay.max_detached"
            :disabled="busy || !replay.available || !replay.enabled || !replay.keep_receiving"
            class="rounded-lg border border-gray-200 bg-white py-1 px-2 disabled:opacity-50"
            @change="changeLimit"
          >
            <option
              v-for="n in 16"
              :key="n"
              :value="n"
            >{{ n }}</option>
          </select>
        </label>
        <Button
          size="sm"
          variant="danger"
          class="sm:ml-auto"
          :disabled="busy || !replay.entries"
          @click="emit('clear')"
        >
          <Trash2 class="h-3.5 w-3.5" />
          清理缓存
        </Button>
      </div>
      <p class="text-gray-500 leading-relaxed">
        <span v-if="!replay.available">请先配置 API Key。</span>
        仅相同请求重连时可回放。调低并发上限只影响新的续收任务。设置和缓存仅在当前进程生效，重启后恢复配置并清空缓存。
      </p>
    </div>
  </details>
</template>

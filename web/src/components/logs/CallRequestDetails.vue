<script setup lang="ts">
import type { RequestDetails } from '@/types/system.ts'
import { formatDurationMs } from '@/utils/format.ts'

defineProps<{ details: RequestDetails; requestId?: string }>()
</script>

<template>
  <div
    v-if="requestId || details.attempt_details?.length || details.finish_reason || details.has_image || details.tool_count || details.source_count || details.tool_tokens != null"
    class="flex flex-wrap items-center gap-x-3 gap-y-2 text-gray-600 font-sans"
  >
    <span
      v-if="requestId"
      class="break-all"
    >请求 ID <code class="select-all text-gray-800">{{ requestId }}</code></span>
    <slot />
    <span
      v-if="details.finish_reason"
      class="break-all"
    >结束原因 {{ details.finish_reason }}</span>
    <span
      v-if="details.has_image"
      class="rounded bg-blue-50 text-blue-700 px-1.5 py-0.5"
    >含图片</span>
    <span
      v-if="details.tool_count"
      class="rounded bg-violet-50 text-violet-700 px-1.5 py-0.5"
    >工具调用 {{ details.tool_count }} 次</span>
    <span
      v-if="details.source_count"
      class="rounded bg-emerald-50 text-emerald-700 px-1.5 py-0.5"
    >搜索来源 {{ details.source_count }} 个</span>
    <span v-if="details.tool_tokens != null">工具用量 {{ details.tool_tokens.toLocaleString() }} tokens</span>
    <ol
      v-if="details.attempt_details?.length"
      class="basis-full space-y-1 tabular-nums"
    >
      <li
        v-for="attempt in details.attempt_details"
        :key="attempt.attempt"
        class="flex flex-wrap gap-x-3 gap-y-1"
      >
        <span>第 {{ attempt.attempt }} 次尝试</span>
        <span>{{ attempt.duration_ms < 1 ? '&lt;1ms' : formatDurationMs(attempt.duration_ms) }}</span>
        <span
          v-if="attempt.reason"
          class="break-all text-amber-700"
        >{{ attempt.reason }}</span>
      </li>
    </ol>
  </div>
</template>

<script setup lang="ts">
import { Check, Copy } from 'lucide-vue-next'
import type { RequestDetails } from '@/types/system.ts'
import { useClipboard } from '@/composables/useClipboard.ts'
import { formatDurationMs, formatPreciseDuration } from '@/utils/format.ts'
import { finishLabel } from './callRecordPresentation.ts'

defineProps<{ details: RequestDetails; requestId?: string }>()
const { copy, copied } = useClipboard()
</script>

<template>
  <div class="space-y-3 font-sans text-gray-600">
    <div class="flex flex-wrap items-center gap-x-3 gap-y-1.5">
      <span
        v-if="requestId"
        class="inline-flex max-w-full items-center gap-2"
      >
        <span class="shrink-0">请求 ID</span>
        <code class="break-all text-gray-900 select-all">{{ requestId }}</code>
        <button
          type="button"
          aria-label="复制请求 ID"
          title="复制请求 ID"
          class="inline-flex shrink-0 cursor-pointer rounded-md p-1 text-cyan-300 hover:bg-cyan-400/15"
          @click="copy(requestId, 'id', '已复制请求 ID')"
        >
          <component
            :is="copied ? Check : Copy"
            class="size-3.5"
          />
        </button>
      </span>
      <span
        v-if="details.finish_reason"
        :title="details.finish_reason"
        class="break-all"
      >结束原因 {{ finishLabel(details.finish_reason) }}</span>
      <span
        v-if="details.has_image"
        class="rounded bg-blue-400/10 px-1.5 py-0.5 text-blue-300"
      >含图片</span>
      <span
        v-if="details.tool_count"
        class="rounded bg-violet-400/10 px-1.5 py-0.5 text-violet-300"
      >工具调用 {{ details.tool_count }} 次</span>
      <span
        v-if="details.source_count"
        class="rounded bg-emerald-400/10 px-1.5 py-0.5 text-emerald-300"
      >搜索来源 {{ details.source_count }} 个</span>
      <span v-if="!$slots.default && details.tool_tokens != null">
        工具用量 {{ details.tool_tokens.toLocaleString() }} tokens
      </span>
    </div>

    <slot />

    <div
      v-if="details.attempt_details?.length"
      class="flex flex-wrap items-start gap-x-5 gap-y-2 border-t border-gray-200 pt-3"
    >
      <h4 class="font-medium text-gray-800">
        {{ details.attempt_details.length > 1 ? '重试记录' : '请求尝试' }}
      </h4>
      <ol class="min-w-0 grow space-y-1.5 tabular-nums">
        <li
          v-for="attempt in details.attempt_details"
          :key="attempt.attempt"
          class="relative flex flex-wrap items-baseline gap-x-4 gap-y-1 pl-4 before:absolute before:top-1.5 before:left-0 before:size-1.5 before:rounded-full"
          :class="attempt.reason ? 'before:bg-amber-400' : 'before:bg-cyan-400'"
        >
          <span>第 {{ attempt.attempt }} 次尝试</span>
          <span
            class="text-gray-900"
            :title="formatPreciseDuration(attempt.duration_ms)"
          >{{ formatDurationMs(attempt.duration_ms) }}</span>
          <span
            v-if="attempt.reason"
            class="font-mono break-all text-amber-300"
          >{{ attempt.reason }}</span>
          <span
            v-else-if="details.finish_reason"
            class="text-emerald-300"
          >完成</span>
        </li>
      </ol>
    </div>
  </div>
</template>

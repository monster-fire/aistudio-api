<script setup lang="ts">
import { computed } from 'vue'
import { Activity, Layers3 } from 'lucide-vue-next'
import type { CallRecordItem } from '@/types/system.ts'
import { formatDurationMs, formatPreciseDuration, waitTone } from '@/utils/format.ts'
import { percentage, timingSegments } from './callRecordPresentation.ts'

const props = defineProps<{ record: CallRecordItem }>()
const stages = computed(() => timingSegments(props.record))
const averageRate = computed(() => {
  const { duration_ms, completion_tokens } = props.record
  return duration_ms > 0 && completion_tokens > 0 ? completion_tokens * 1000 / duration_ms : null
})

// 输出数已含思考；缓存命中和工具用量在构成条之外单列。
const tokens = computed(() => {
  const { prompt_tokens, completion_tokens, reasoning_tokens } = props.record
  return [
    { label: '输入', count: prompt_tokens, color: 'bg-cyan-400' },
    { label: '正文', count: Math.max(0, completion_tokens - reasoning_tokens), color: 'bg-emerald-400' },
    { label: '思考', count: reasoning_tokens, color: 'bg-violet-400' },
  ]
})
const tokenSum = computed(() => tokens.value.reduce((sum, item) => sum + item.count, 0))
</script>

<template>
  <div class="grid gap-x-8 gap-y-4 border-t border-gray-200 pt-3 tabular-nums md:grid-cols-2">
    <section class="space-y-2">
      <h4 class="flex items-center gap-2 font-semibold text-gray-900">
        <Activity class="size-4 text-cyan-300" />
        性能分析
        <span
          class="ml-auto font-mono"
          :title="formatPreciseDuration(record.duration_ms)"
        >{{ formatDurationMs(record.duration_ms) }}</span>
      </h4>
      <template v-if="stages.length">
        <div
          class="flex h-1.5 overflow-hidden rounded-full bg-slate-400/10"
          aria-hidden="true"
        >
          <span
            v-for="stage in stages"
            :key="stage.label"
            :class="stage.color"
            :style="{ width: 100 * stage.ms / record.duration_ms + '%' }"
          />
        </div>
        <div
          v-for="stage in stages"
          :key="stage.label"
          class="flex items-center gap-2"
        >
          <span
            class="size-2 rounded-sm"
            :class="stage.color"
          />
          {{ stage.label }}
          <span
            :title="formatPreciseDuration(stage.ms)"
            :class="stage.label.startsWith('等待') || stage.label === '首包前' ? waitTone(stage.ms) : 'text-gray-800'"
            class="ml-auto"
          >{{ formatDurationMs(stage.ms) }}</span>
          <span class="w-14 text-right text-gray-500">{{ percentage(stage.ms, record.duration_ms) }}</span>
        </div>
      </template>
      <p v-else>
        暂无分段耗时
      </p>
      <div
        v-if="averageRate != null || record.generation_tokens_per_second != null"
        class="flex flex-wrap gap-x-4 gap-y-1"
      >
        <span
          v-if="averageRate != null"
          title="输出 Token 数除以本条记录的总耗时，含等待和思考"
        >均速 {{ averageRate.toFixed(1) }} tok/s</span>
        <span
          v-if="record.generation_tokens_per_second != null"
          title="根据上游累计输出 Token 的增量与采样间隔计算"
          class="text-emerald-300"
        >实测生成 {{ record.generation_tokens_per_second.toFixed(1) }} tok/s</span>
      </div>
    </section>

    <section class="space-y-2">
      <h4 class="flex items-center gap-2 font-semibold text-gray-900">
        <Layers3 class="size-4 text-violet-300" />
        Token 用量
        <span
          v-if="record.total_tokens || tokenSum"
          class="ml-auto font-mono"
        >合计 {{ (record.total_tokens || tokenSum).toLocaleString() }}</span>
      </h4>
      <template v-if="tokenSum">
        <div
          class="flex h-1.5 overflow-hidden rounded-full"
          aria-hidden="true"
        >
          <span
            v-for="item in tokens"
            :key="item.label"
            :class="item.color"
            :style="{ flexGrow: item.count }"
          />
        </div>
        <div
          v-for="item in tokens"
          :key="item.label"
          class="flex items-center gap-2"
        >
          <span
            class="size-2 rounded-sm"
            :class="item.color"
          />
          {{ item.label }}
          <span class="ml-auto font-mono text-gray-800">{{ item.count.toLocaleString() }}</span>
          <span class="w-14 text-right text-gray-500">{{ percentage(item.count, tokenSum) }}</span>
        </div>
      </template>
      <p v-else>
        暂无用量明细
      </p>
      <div
        v-if="tokenSum || record.tool_tokens != null || record.cached_tokens"
        class="flex flex-wrap gap-x-4 gap-y-1"
      >
        <span>缓存命中 {{ record.cached_tokens.toLocaleString() }}</span>
        <span>工具用量 {{ record.tool_tokens?.toLocaleString() ?? '—' }}</span>
      </div>
    </section>
  </div>
</template>

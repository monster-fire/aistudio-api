<script setup lang="ts">
import { computed } from 'vue'
import type { CallRecordsSummary } from '@/types/system.ts'
import StatCard from '@/components/ui/StatCard.vue'
import { formatDurationMs, formatPreciseDuration, formatTokenCount } from '@/utils/format.ts'
import { ScrollText, CircleCheck, Timer, Cpu } from 'lucide-vue-next'

const props = defineProps<{
  summary: CallRecordsSummary
}>()

const successRateDisplay = computed(() => {
  const total = props.summary.total
  if (!total) return '—'
  return `${((props.summary.success / total) * 100).toFixed(1)}%`
})

const durationTitle = computed(() => {
  const { avg_duration_ms: duration, avg_ttft_ms: ttft } = props.summary
  if (!duration) return undefined
  const total = `平均耗时 ${formatPreciseDuration(duration)}`
  return ttft ? `${total} · 平均首包 ${formatPreciseDuration(ttft)}` : total
})
</script>

<template>
  <div class="grid grid-cols-2 gap-2.5 md:grid-cols-4 md:gap-3 xl:gap-4">
    <StatCard
      label="筛选记录数"
      :value="summary.total.toLocaleString()"
      :sub-value="`成功率 ${successRateDisplay}`"
      accent="cyan"
    >
      <template #icon>
        <ScrollText class="size-4" />
      </template>
    </StatCard>

    <StatCard
      label="成功 / 429 限流"
      :value="`${summary.success} / ${summary.rate_limited}`"
      :sub-value="`错误 ${summary.error} 次`"
      accent="mint"
      :color="summary.rate_limited > 0 ? 'amber' : 'green'"
    >
      <template #icon>
        <CircleCheck class="size-4" />
      </template>
    </StatCard>

    <StatCard
      label="平均耗时"
      :value="summary.avg_duration_ms ? formatDurationMs(summary.avg_duration_ms) : '—'"
      :sub-value="`平均首包 ${summary.avg_ttft_ms ? formatDurationMs(summary.avg_ttft_ms) : '—'}`"
      :title="durationTitle"
      accent="violet"
    >
      <template #icon>
        <Timer class="size-4" />
      </template>
    </StatCard>

    <StatCard
      label="累计 Tokens"
      :value="formatTokenCount(summary.total_tokens)"
      :sub-value="`平均 ${summary.total ? formatTokenCount(Math.round(summary.total_tokens / summary.total)) : '—'} / 次`"
      :title="`${summary.total_tokens.toLocaleString()} tokens`"
      accent="pink"
    >
      <template #icon>
        <Cpu class="size-4" />
      </template>
    </StatCard>
  </div>
</template>

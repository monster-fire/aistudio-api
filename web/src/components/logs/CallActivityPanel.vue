<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Activity, ChevronDown } from 'lucide-vue-next'
import Badge from '@/components/ui/Badge.vue'
import CallRequestDetails from './CallRequestDetails.vue'
import type { CallActivity, CallActivitySnapshot } from '@/types/system.ts'
import { formatCooldown, formatDate, formatDurationMs, formatPreciseDuration, waitTone } from '@/utils/format.ts'

const props = defineProps<{
  snapshot?: CallActivitySnapshot
  failed: boolean
  paused: boolean
}>()

const emit = defineEmits<{ cancel: [id: string] }>()

const expanded = ref(false)
const activeItems = computed(() => props.snapshot?.items.filter(item => item.status === 'active') ?? [])
watch(() => activeItems.value.length, count => {
  if (count <= 1) expanded.value = false
})

const phases = {
  preparing: '准备中',
  waiting: '等待上游',
  thinking: '思考中',
  generating: '输出中',
  finished: '收尾中',
}
const deliveryLabels = {
  sending: '发送中',
  receiving: '断线续收',
  pending: '待回放',
  replaying: '回放中',
  replayed: '已回放',
  delivered: '已发送',
  expired: '回放已过期',
  cancelled: '已取消交付',
  failed: '交付失败',
  cleared: '缓存已清理',
}

// 有实际观测才显示时长。色带表示各阶段占用的时间，不预估剩余时间。
function stages(item: CallActivity) {
  const end = item.elapsed_ms
  const sent = item.upstream_ms
  const first = sent != null && item.first_token_ms != null && item.first_token_ms >= sent
    ? item.first_token_ms : null
  const thinking = item.first_token_kind === 'thinking'
  const body = thinking ? item.first_body_ms : first
  const wait = sent == null ? null : (first ?? end) - sent
  return [
    { key: 'preparing', label: item.attempts > 1 ? '准备及重试' : '准备', ms: sent ?? end, tone: 'text-sky-300' },
    { key: 'waiting', label: item.stream ? '等待首包' : '等待响应', ms: wait, tone: waitTone(wait) },
    ...(item.stream ? [
      { key: 'thinking', label: '思考', ms: thinking && first != null ? (body ?? end) - first : null, tone: 'text-violet-400' },
      { key: 'generating', label: '输出', ms: first != null && body != null ? end - body : null, tone: 'text-cyan-300' },
    ] : []),
  ]
}

const rows = computed(() => {
  const items = expanded.value ? activeItems.value : activeItems.value.slice(0, 1)
  return items.map(item => ({ item, segments: stages(item) }))
})
</script>

<template>
  <section class="text-xs">
    <header class="flex flex-wrap items-center gap-2 px-4 py-3">
      <Activity class="w-4 h-4 text-brand-600" />
      <h2 class="text-sm font-semibold text-gray-900">
        生成进度
      </h2>
      <span
        v-if="failed"
        class="text-amber-700"
      >进度刷新失败{{ snapshot ? '，显示上次结果' : '' }}</span>
      <span
        v-else-if="snapshot"
        class="text-gray-500"
      >{{ activeItems.length }} 个进行中{{ paused ? ' · 已暂停刷新' : '' }}</span>
      <span
        v-else
        class="text-gray-500"
      >{{ paused ? '已暂停刷新' : '正在加载…' }}</span>
      <button
        v-if="activeItems.length > 1"
        type="button"
        :aria-expanded="expanded"
        class="ml-auto inline-flex items-center gap-1 text-brand-700 hover:text-brand-900 cursor-pointer"
        @click="expanded = !expanded"
      >
        {{ expanded ? '收起' : `查看进行中（${activeItems.length}）` }}
        <ChevronDown
          class="h-3.5 w-3.5"
          :class="{ 'rotate-180': expanded }"
        />
      </button>
    </header>
    <div class="max-h-80 overflow-y-auto">
      <article
        v-for="{ item, segments } in rows"
        :key="item.id"
        class="space-y-3 border-t border-gray-100 bg-slate-950/15 px-4 py-3.5 tabular-nums"
      >
        <div class="flex items-center flex-wrap gap-x-3 gap-y-1 text-gray-500">
          <Badge
            variant="blue"
            size="sm"
          >
            <span
              class="mr-1.5 size-1.5 rounded-full bg-current shadow-[0_0_7px_currentColor]"
              :class="{ 'animate-pulse': !paused && !failed }"
            />
            {{ phases[item.phase] }}
          </Badge>
          <strong class="break-all font-mono text-[13px] text-gray-900">{{ item.model }}</strong>
          <span>{{ item.stream ? '流式' : '非流式' }}</span>
          <span
            v-if="item.delivery_status || item.detached"
            :title="item.delivery_status === 'delivered' || item.delivery_status === 'replayed'
              ? '服务端已完成发送，无法确认客户端是否已读取'
              : undefined"
            :class="{
              'text-amber-700': item.detached || item.delivery_status === 'pending',
              'text-rose-700': item.delivery_status === 'failed',
            }"
          >
            {{ item.delivery_status ? deliveryLabels[item.delivery_status] : '断线续收' }}
            <template v-if="item.expires_in_seconds != null">
              · {{ formatCooldown(item.expires_in_seconds) }} 后过期
            </template>
          </span>
          <button
            v-if="item.detached && (!item.delivery_status || item.delivery_status === 'receiving')"
            type="button"
            class="rounded-md px-2 py-1 text-red-700 bg-red-50 hover:bg-red-100 cursor-pointer"
            @click="emit('cancel', item.id)"
          >
            停止续收
          </button>
          <span v-if="item.attempts > 1">重试 {{ item.attempts - 1 }} 次</span>
          <time :datetime="item.started_at">{{ formatDate(item.started_at, { withSeconds: true }) }}</time>
          <strong
            class="ml-auto font-mono text-base text-gray-900"
            :title="formatPreciseDuration(item.elapsed_ms)"
          >{{ formatDurationMs(item.elapsed_ms) }}</strong>
        </div>
        <div
          class="flex h-1.5 gap-px overflow-hidden rounded-full bg-gray-100"
          aria-hidden="true"
          title="已用时间分布"
        >
          <span
            v-for="stage in segments.filter(stage => stage.ms != null && stage.ms > 0)"
            :key="stage.key"
            class="min-w-0.5 bg-current"
            :class="stage.tone"
            :style="{ flexGrow: stage.ms ?? 0 }"
          />
        </div>
        <div class="flex flex-wrap items-center gap-x-5 gap-y-2 text-gray-500">
          <span
            v-for="stage in segments"
            :key="stage.key"
            class="inline-flex items-center gap-1.5"
            :aria-current="stage.key === item.phase ? 'step' : undefined"
            :class="{ 'font-semibold text-gray-900': stage.key === item.phase }"
            :title="stage.ms == null ? '尚无计时' : formatPreciseDuration(stage.ms)"
          >
            <span
              class="size-2 rounded-full border border-current"
              :class="[
                stage.ms != null ? [stage.tone, 'bg-current'] : 'text-gray-300',
                stage.key === item.phase && !paused && !failed && 'stage-glow',
              ]"
            />
            {{ stage.label }}
            <span
              v-if="stage.ms != null"
              class="font-mono"
              :class="stage.tone"
            >{{ formatDurationMs(stage.ms) }}</span>
          </span>
          <span
            v-if="item.first_token_kind === 'thinking' && item.first_token_ms != null"
            :title="formatPreciseDuration(item.first_token_ms)"
          >思考首包 {{ formatDurationMs(item.first_token_ms) }}</span>
          <span
            v-if="item.stream && item.first_body_ms != null"
            :title="formatPreciseDuration(item.first_body_ms)"
          >正文首字 {{ formatDurationMs(item.first_body_ms) }}</span>
          <span v-if="item.output_tokens != null">
            {{ item.output_tokens.toLocaleString() }} tokens
          </span>
          <span
            v-if="item.tokens_per_second != null"
            title="从本次发往上游到生成完成的平均速率，含等待和思考"
          >均速 {{ item.tokens_per_second.toFixed(1) }} tok/s</span>
          <span
            v-if="item.generation_tokens_per_second != null"
            title="根据上游多次返回的累计 Token 数和采样间隔实测"
          >生成速率 {{ item.generation_tokens_per_second.toFixed(1) }} tok/s</span>
        </div>
        <details class="group">
          <summary class="inline-flex items-center gap-1 text-brand-700 hover:text-brand-900 cursor-pointer list-none">
            请求详情
            <ChevronDown class="h-3.5 w-3.5 group-open:rotate-180" />
          </summary>
          <div class="mt-2 rounded-lg bg-gray-50 p-3 space-y-2">
            <CallRequestDetails
              :details="item"
              :request-id="item.request_id || item.id"
            />
            <div
              v-if="item.delivery_reason || item.replay_count"
              class="flex flex-wrap gap-x-3 gap-y-1 text-gray-600"
            >
              <span v-if="item.replay_count">回放 {{ item.replay_count }} 次</span>
              <span
                v-if="item.delivery_reason"
                class="break-all"
              >{{ item.delivery_reason }}</span>
            </div>
          </div>
        </details>
      </article>
    </div>
  </section>
</template>

<style scoped>
.stage-glow { animation: stage-pulse 1.8s ease-in-out infinite; }
@keyframes stage-pulse {
  0%, 100% { box-shadow: 0 0 0 2px color-mix(in srgb, currentColor 12%, transparent); }
  50% { box-shadow: 0 0 12px currentColor, 0 0 0 4px color-mix(in srgb, currentColor 22%, transparent); }
}
</style>

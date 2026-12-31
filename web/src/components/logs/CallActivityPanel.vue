<script setup lang="ts">
import { computed, ref } from 'vue'
import { Activity, ChevronDown } from 'lucide-vue-next'
import Badge from '@/components/ui/Badge.vue'
import CallRequestDetails from './CallRequestDetails.vue'
import type { CallActivity, CallActivitySnapshot } from '@/types/system.ts'
import { formatCooldown, formatDate, formatDurationMs } from '@/utils/format.ts'

const props = defineProps<{
  snapshot?: CallActivitySnapshot
  failed: boolean
  paused: boolean
}>()

const emit = defineEmits<{ cancel: [id: string]; find: [id: string] }>()

const expanded = ref(false)
const phases = {
  preparing: '准备中',
  waiting: '等待上游',
  thinking: '思考中',
  generating: '输出中',
  finished: '收尾中',
}
const outcomes = { success: '已完成', error: '失败', aborted: '已中止' }
const colors = { active: 'blue', success: 'green', error: 'red', aborted: 'gray' } as const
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

function duration(ms: number) {
  return ms < 1 ? '<1ms' : formatDurationMs(ms)
}

// 各阶段的实际耗时占比，尚未到达的阶段不预估用时。
function stages(item: CallActivity) {
  const end = item.elapsed_ms
  const sent = item.upstream_ms ?? end
  const first = item.first_token_ms ?? end
  const thinking = item.first_token_kind === 'thinking'
  const body = thinking ? item.first_body_ms ?? end : first
  return [
    { label: item.attempts > 1 ? '准备及重试' : '准备', ms: sent, color: 'bg-slate-400' },
    { label: item.stream ? '等待首包' : '等待响应', ms: first - sent, color: 'bg-blue-500' },
    { label: '思考', ms: body - first, color: 'bg-violet-500' },
    { label: '输出', ms: end - body, color: 'bg-emerald-500' },
  ].filter(stage => stage.ms > 0)
}

const rows = computed(() => {
  const items = props.snapshot?.items ?? []
  return (expanded.value ? items : items.slice(0, 1)).map(item => ({ item, segments: stages(item) }))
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
      >{{ snapshot.active }} 个进行中{{ paused ? ' · 已暂停刷新' : '' }}</span>
      <span
        v-else
        class="text-gray-500"
      >{{ paused ? '已暂停刷新' : '正在加载…' }}</span>
      <button
        v-if="snapshot && snapshot.items.length > 1"
        type="button"
        :aria-expanded="expanded"
        class="ml-auto inline-flex items-center gap-1 text-brand-700 hover:text-brand-900 cursor-pointer"
        @click="expanded = !expanded"
      >
        {{ expanded ? '收起' : `查看全部 ${snapshot.items.length} 条` }}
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
        class="space-y-2 border-t border-gray-100 px-4 py-3 tabular-nums"
      >
        <div class="flex items-center flex-wrap gap-x-3 gap-y-1 text-gray-500">
          <Badge
            :variant="colors[item.status]"
            size="sm"
          >
            {{ item.status === 'active' ? phases[item.phase] : outcomes[item.status] }}
          </Badge>
          <strong class="break-all text-gray-900">{{ item.model }}</strong>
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
            v-if="item.status === 'active' && item.detached && (!item.delivery_status || item.delivery_status === 'receiving')"
            type="button"
            class="rounded-md px-2 py-1 text-red-700 bg-red-50 hover:bg-red-100 cursor-pointer"
            @click="emit('cancel', item.id)"
          >
            停止续收
          </button>
          <span v-if="item.attempts > 1">重试 {{ item.attempts - 1 }} 次</span>
          <time :datetime="item.started_at">{{ formatDate(item.started_at, { withSeconds: true }) }}</time>
          <strong class="ml-auto text-gray-800">{{ duration(item.elapsed_ms) }}</strong>
        </div>
        <div
          v-if="segments.length"
          class="flex h-1.5 gap-px overflow-hidden rounded-full"
          aria-hidden="true"
        >
          <span
            v-for="stage in segments"
            :key="stage.label"
            :class="stage.color"
            :style="{ flexGrow: stage.ms }"
          />
        </div>
        <div class="flex flex-wrap items-center gap-x-4 gap-y-1 text-gray-600">
          <span
            v-for="stage in segments"
            :key="stage.label"
            class="inline-flex items-center gap-1.5"
          >
            <span
              class="h-2 w-2 rounded-sm"
              :class="stage.color"
            />
            {{ stage.label }} {{ duration(stage.ms) }}
          </span>
          <span v-if="item.first_token_kind === 'thinking' && item.first_token_ms !== null">
            思考首包 {{ duration(item.first_token_ms) }}
          </span>
          <span v-if="item.stream && item.first_body_ms !== null">
            正文首字 {{ duration(item.first_body_ms) }}
          </span>
          <span v-if="item.output_tokens !== null">
            {{ item.output_tokens.toLocaleString() }} tokens
          </span>
          <span
            v-if="item.tokens_per_second !== null"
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
            >
              <button
                v-if="item.request_id && item.status !== 'active'"
                type="button"
                class="text-brand-700 hover:text-brand-900 cursor-pointer"
                @click="emit('find', item.request_id)"
              >
                查看历史
              </button>
            </CallRequestDetails>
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

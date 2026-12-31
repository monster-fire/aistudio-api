<script setup lang="ts">
import { ref, watch } from 'vue'
import {
  AlertTriangle, ArrowDownToLine, Check, Copy, Pause, Play, RefreshCw, Search, SquareTerminal,
} from 'lucide-vue-next'
import Button from '@/components/ui/Button.vue'
import { useRuntimeLogs } from '@/components/logs/useRuntimeLogs.ts'
import { useToastStore } from '@/stores/toast.ts'

const {
  entries, capacity, serverLevel, autoRefresh, loading, error, lastUpdated,
  level, levels, search, filtered, copied, copyFiltered, refresh,
} = useRuntimeLogs()

const levelColors: Record<string, string> = {
  DEBUG: 'bg-slate-700 text-slate-300',
  INFO: 'bg-cyan-400/10 text-cyan-300',
  SUCCESS: 'bg-emerald-400/15 text-emerald-300',
  WARNING: 'bg-amber-400/15 text-amber-300',
  ERROR: 'bg-rose-400/15 text-rose-300',
  CRITICAL: 'bg-rose-600 text-white',
}
const reader = ref<HTMLElement>()
const follow = ref(true)
const toast = useToastStore()

function copyResults() {
  if (navigator.clipboard?.writeText || !reader.value) return copyFiltered()
  // 通过局域网 HTTP 访问时，浏览器可能不提供 Clipboard API。
  const selection = window.getSelection()
  if (!selection) return
  selection.selectAllChildren(reader.value)
  toast.info('已选中筛选结果，请手动复制')
}

function onScroll() {
  const el = reader.value
  if (el && el.scrollHeight - el.clientHeight - el.scrollTop > 16) follow.value = false
}

function scrollToLatest() {
  const el = reader.value
  if (follow.value && el) el.scrollTop = el.scrollHeight
}

watch([filtered, follow], scrollToLatest, { flush: 'post' })
watch(reader, (el, _, onCleanup) => {
  if (!el) return
  const observer = new ResizeObserver(scrollToLatest)
  observer.observe(el)
  onCleanup(() => observer.disconnect())
})
</script>

<template>
  <section class="flex h-[calc(100dvh-5.5rem)] min-h-[30rem] flex-col rounded-2xl border border-gray-200/80 bg-white shadow-xs sm:h-[calc(100dvh-6.5rem)] xl:h-[calc(100dvh-7.5rem)]">
    <header class="space-y-3 p-4">
      <div class="flex flex-wrap items-center justify-between gap-2">
        <h2 class="flex items-center gap-2 text-sm font-semibold text-gray-900">
          <SquareTerminal class="h-4 w-4 text-cyan-300" />
          服务日志
          <span
            v-if="serverLevel"
            class="rounded-md bg-gray-100 px-2 py-0.5 text-[11px] font-medium text-gray-600"
          >记录级别 {{ serverLevel }}</span>
        </h2>
        <div class="flex items-center gap-1.5 text-xs text-gray-500">
          <span
            class="h-2 w-2 rounded-full"
            :class="error ? 'bg-rose-500' : autoRefresh ? 'bg-emerald-500' : 'bg-gray-400'"
          />
          {{ error ? '刷新失败' : autoRefresh ? '每 2 秒刷新' : '已暂停刷新' }}
        </div>
      </div>
      <div class="flex flex-col gap-2 sm:flex-row sm:flex-wrap">
        <div class="flex min-w-0 flex-1 gap-2 sm:min-w-72">
          <select
            v-model="level"
            class="rounded-xl border border-gray-200 bg-gray-50/60 px-2 py-2 text-xs text-gray-700 focus:border-brand-400 focus:ring-2 focus:ring-brand-500/20 focus:outline-none"
            aria-label="筛选日志级别"
          >
            <option value="">
              全部级别
            </option>
            <option
              v-for="name in levels"
              :key="name"
              :value="name"
            >
              {{ name }}
            </option>
          </select>
          <div class="relative min-w-0 flex-1">
            <Search class="pointer-events-none absolute top-1/2 left-3 h-3.5 w-3.5 -translate-y-1/2 text-gray-400" />
            <input
              v-model="search"
              type="search"
              aria-label="搜索模块或日志内容"
              placeholder="搜索模块或日志内容"
              class="h-full w-full rounded-xl border border-gray-200 bg-gray-50/60 py-2 pr-3 pl-8 text-xs text-gray-700 focus:border-brand-400 focus:ring-2 focus:ring-brand-500/20 focus:outline-none"
            >
          </div>
        </div>
        <div class="flex flex-wrap items-center gap-2">
          <Button
            size="sm"
            :title="autoRefresh ? '暂停自动刷新' : '恢复自动刷新'"
            @click="autoRefresh = !autoRefresh"
          >
            <component
              :is="autoRefresh ? Pause : Play"
              class="h-3.5 w-3.5"
            />
            {{ autoRefresh ? '暂停' : '继续' }}
          </Button>
          <Button
            size="sm"
            :disabled="loading"
            @click="refresh"
          >
            <RefreshCw
              class="h-3.5 w-3.5"
              :class="{ 'animate-spin': loading }"
            />
            刷新
          </Button>
          <Button
            size="sm"
            :disabled="!filtered.length"
            @click="copyResults"
          >
            <component
              :is="copied ? Check : Copy"
              class="h-3.5 w-3.5"
            />
            {{ copied ? '已复制' : '复制结果' }}
          </Button>
        </div>
      </div>
      <div
        v-if="error"
        role="alert"
        class="flex items-start gap-2 rounded-lg bg-rose-50 p-2.5 text-xs text-rose-700"
      >
        <AlertTriangle class="h-4 w-4 shrink-0" />
        <span class="break-all">读取日志失败，{{ lastUpdated ? '已保留上次结果。' : '请稍后重试。' }}{{ error }}</span>
      </div>
    </header>

    <div class="mx-3 flex min-h-0 flex-1 flex-col overflow-hidden rounded-xl border border-gray-200/70 bg-[#050c1f]/75 text-xs sm:mx-4">
      <div class="flex flex-wrap items-center justify-between gap-2 border-b border-slate-700/70 bg-slate-900/70 px-3 py-2 text-slate-300 sm:px-4">
        <div class="flex flex-wrap items-center gap-x-3 gap-y-1 tabular-nums">
          <span v-if="level || search.trim()">匹配 {{ filtered.length }} / {{ entries.length }} 条</span>
          <span v-else>共 {{ entries.length }} 条</span>
          <span
            v-if="lastUpdated"
            class="text-slate-400"
          >{{ lastUpdated }} 更新</span>
        </div>
        <button
          type="button"
          :aria-pressed="follow"
          class="inline-flex cursor-pointer items-center gap-1.5 rounded-lg px-2 py-1 transition-colors"
          :class="follow ? 'bg-emerald-400/10 text-emerald-300' : 'text-slate-200 hover:bg-slate-700'"
          @click="follow = !follow"
        >
          <ArrowDownToLine class="h-3.5 w-3.5" />
          {{ follow ? '跟随最新' : '回到最新' }}
        </button>
      </div>
      <div
        ref="reader"
        tabindex="0"
        role="region"
        aria-label="运行日志内容，按时间从早到晚排列"
        class="min-h-0 flex-1 overflow-y-auto overscroll-contain py-1 font-mono leading-5 text-slate-200 [color-scheme:dark] focus-visible:outline-brand-500"
        @scroll="onScroll"
      >
        <div
          v-for="entry in filtered"
          :key="entry.id"
          v-memo="[entry]"
          class="grid grid-cols-[auto_auto_minmax(0,1fr)] items-start gap-x-2 gap-y-1 border-b border-slate-800/60 px-3 py-2 hover:bg-slate-900 sm:px-4 md:grid-cols-[6rem_4.5rem_minmax(7rem,16%)_minmax(0,1fr)] md:gap-x-3 md:py-1.5"
        >
          <time
            :datetime="entry.timestamp"
            :title="entry.timestamp"
            class="text-slate-400 tabular-nums"
          >{{ entry.time }}</time>
          <span
            :class="levelColors[entry.level] || 'bg-slate-700 text-slate-200'"
            class="rounded-md px-1.5 text-center text-[11px] font-semibold"
          >{{ entry.level }}</span>
          <span class="text-slate-400 [overflow-wrap:anywhere]">{{ entry.logger }}</span>
          <span class="col-span-full whitespace-pre-wrap [overflow-wrap:anywhere] md:col-span-1">{{ entry.message }}</span>
        </div>
        <p
          v-if="!filtered.length && !error"
          class="px-4 py-14 text-center font-sans text-slate-400"
        >
          {{ !lastUpdated && loading ? '正在读取运行日志…' : entries.length ? '暂无匹配的日志，请调整筛选条件' : '暂时没有运行日志' }}
        </p>
      </div>
    </div>
    <footer class="px-4 py-3 text-xs leading-relaxed text-gray-500">
      仅保留当前进程最近 {{ capacity }} 条日志，重启后清空。容器历史日志可通过 <code>docker logs</code> 查看。
    </footer>
  </section>
</template>

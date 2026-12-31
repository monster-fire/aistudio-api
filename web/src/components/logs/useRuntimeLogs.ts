import { computed, onUnmounted, ref, shallowRef, watch } from 'vue'
import { systemApi } from '@/api/system.ts'
import { useClipboard } from '@/composables/useClipboard.ts'
import { usePageRefresh } from '@/composables/usePageRefresh.ts'
import { usePolling } from '@/composables/usePolling.ts'
import type { RuntimeLogEntry } from '@/types/system.ts'

function present(entry: RuntimeLogEntry) {
  const date = new Date(entry.timestamp)
  const time = date.toTimeString().slice(0, 8)
  const ms = String(date.getMilliseconds()).padStart(3, '0')
  return { ...entry, time: `${time}.${ms}`, level: entry.level.toUpperCase() }
}

export function useRuntimeLogs() {
  const entries = shallowRef<ReturnType<typeof present>[]>([])
  const capacity = ref(1000)
  const serverLevel = ref('')
  const autoRefresh = ref(true)
  const loading = ref(false)
  const error = ref('')
  const lastUpdated = ref('')
  const level = ref('')
  const search = ref('')
  const { copy, copied } = useClipboard()

  const levels = computed(() => {
    const names = new Set(['DEBUG', 'INFO', 'WARNING', 'ERROR', 'CRITICAL'])
    for (const entry of entries.value) names.add(entry.level)
    if (level.value) names.add(level.value)
    return [...names]
  })
  const filtered = computed(() => {
    const needle = search.value.trim().toLowerCase()
    return entries.value.filter(entry =>
      (!level.value || entry.level === level.value)
      && (!needle || entry.logger.toLowerCase().includes(needle) || entry.message.toLowerCase().includes(needle)),
    )
  })

  function copyFiltered() {
    const lines = filtered.value.map(entry =>
      `${entry.timestamp} [${entry.level}] ${entry.logger} ${entry.message}`,
    )
    return copy(lines.join('\n'), 'logs', `已复制 ${lines.length} 条运行日志`)
  }

  let cursor = 0
  let streamId: string | undefined
  let controller: AbortController | undefined
  let pending: Promise<void> | undefined

  async function load(signal: AbortSignal) {
    try {
      const result = await systemApi.getRuntimeLogs(cursor, streamId, signal)
      if (signal.aborted) return
      const replace = result.reset || streamId !== result.stream_id
      if (replace || result.items.length || entries.value.length > result.capacity) {
        const next = result.items.map(present)
        entries.value = (replace ? next : entries.value.concat(next)).slice(-result.capacity)
      }
      streamId = result.stream_id
      cursor = result.cursor
      capacity.value = result.capacity
      serverLevel.value = result.level
      lastUpdated.value = new Date().toTimeString().slice(0, 8)
      error.value = ''
    } catch (err) {
      if (signal.aborted) return
      error.value = err instanceof Error ? err.message : '请求失败'
      throw err // 保留当前内容和游标，由 usePolling 退避重试。
    }
  }

  // 顶栏、页面刷新和定时轮询共用一次进行中的查询。
  function fetchLogs() {
    if (pending) return pending
    controller = new AbortController()
    loading.value = true
    pending = load(controller.signal).finally(() => {
      pending = undefined
      controller = undefined
      loading.value = false
    })
    return pending
  }

  const poll = usePolling(fetchLogs, 2000)
  function refresh() {
    return fetchLogs().catch(() => { /* 错误在日志上方显示 */ })
  }
  usePageRefresh(refresh)
  watch(autoRefresh, enabled => {
    if (enabled) {
      poll.resume()
      poll.run()
    } else {
      poll.pause()
      controller?.abort()
    }
  })
  onUnmounted(() => controller?.abort())

  return {
    entries, capacity, serverLevel, autoRefresh, loading, error, lastUpdated,
    level, levels, search, filtered, copied, copyFiltered, refresh,
  }
}

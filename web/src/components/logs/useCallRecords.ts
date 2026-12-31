import { ref, shallowRef, computed, watch, onUnmounted } from 'vue'
import { systemApi } from '@/api/system.ts'
import type { CallActivitySnapshot, CallRecordsResponse, ReplayUpdate } from '@/types/system.ts'
import { useConfirm } from '@/composables/useConfirm.ts'
import { usePageRefresh } from '@/composables/usePageRefresh.ts'
import { usePolling } from '@/composables/usePolling.ts'
import { useToastStore } from '@/stores/toast.ts'

export type CallRecordStatusFilter = 'all' | 'success' | 'rate_limited' | 'error' | 'timeout' | 'retried'
export type CallRecordTimeRange = 'all' | '15m' | '1h' | 'today' | '24h'

const maskStorageKey = 'aistudio_call_logs_mask_emails'
const rangeMinutes = { '15m': 15, '1h': 60, '24h': 1440 }

// 在每次请求时重算滚动区间。「今天」取本地零点，跨夏令时也不依赖固定时差。
function rangeStart(range: CallRecordTimeRange) {
  if (range === 'all') return undefined
  const start = new Date()
  if (range === 'today') start.setHours(0, 0, 0, 0)
  else start.setTime(start.getTime() - rangeMinutes[range] * 60_000)
  return start.toISOString()
}

export function useCallRecords(pageSize = 50) {
  const toast = useToastStore()
  const { confirm } = useConfirm()

  const loading = ref(false)
  const clearing = ref(false)
  const autoRefresh = ref(true)
  const statusFilter = ref<CallRecordStatusFilter>('all')
  const timeRange = ref<CallRecordTimeRange>('all')
  const maskEmails = ref(false)
  try {
    maskEmails.value = localStorage.getItem(maskStorageKey) === 'true'
  } catch { /* 隐私模式下使用页面内设置 */ }
  watch(maskEmails, enabled => {
    try {
      localStorage.setItem(maskStorageKey, String(enabled))
    } catch { /* 存储不可用时仍允许切换 */ }
  })
  const modelFilter = ref('')
  const accountFilter = ref('')
  const searchQuery = ref('')
  const currentPage = ref(1)
  const expandedIds = ref<Record<string, boolean>>({})

  const data = ref<CallRecordsResponse>({
    total: 0,
    limit: pageSize,
    offset: 0,
    items: [],
    summary: {
      total: 0,
      success: 0,
      rate_limited: 0,
      error: 0,
      total_tokens: 0,
      avg_duration_ms: 0,
      avg_ttft_ms: null,
    },
    models: [],
    accounts: [],
  })

  const totalPages = computed(() => Math.max(1, Math.ceil((data.value.total || 0) / pageSize)))

  function toggleExpand(id: string) {
    expandedIds.value[id] = !expandedIds.value[id]
  }

  let fetchSeq = 0
  let fetchController: AbortController | null = null

  async function fetchRecords(resetPage = false) {
    if (resetPage) {
      currentPage.value = 1
    }
    const seq = ++fetchSeq
    if (fetchController) {
      fetchController.abort()
    }
    const controller = new AbortController()
    fetchController = controller
    loading.value = true
    try {
      const offset = (currentPage.value - 1) * pageSize
      const res = await systemApi.getCallRecords(
        {
          limit: pageSize,
          offset,
          status: statusFilter.value,
          since: rangeStart(timeRange.value),
          model: modelFilter.value || undefined,
          account_id: accountFilter.value || undefined,
          search: searchQuery.value.trim() || undefined,
        },
        { signal: controller.signal },
      )
      if (seq !== fetchSeq) return
      // 滚动时间窗口内的记录可能在翻页后过期。
      if (offset > 0 && offset >= res.total) {
        currentPage.value = Math.max(1, Math.ceil(res.total / pageSize))
        await fetchRecords()
        return
      }
      data.value = res
    } catch (err: unknown) {
      if (seq !== fetchSeq) return
      if (err instanceof DOMException && err.name === 'AbortError') return
      const msg = err instanceof Error ? err.message : '加载调用记录失败'
      toast.error(msg)
    } finally {
      if (seq === fetchSeq) {
        loading.value = false
      }
    }
  }

  async function handleClear() {
    if (
      !(await confirm({
        title: '清空调用记录',
        message: '将删除所有已保存的 API 调用记录，包括当前筛选范围以外的记录。此操作不可恢复。',
        confirmText: '清空记录',
        variant: 'danger',
      }))
    ) {
      return
    }
    clearing.value = true
    try {
      const res = await systemApi.clearCallRecords()
      toast.success(`已清空 ${res.cleared} 条调用记录`)
      expandedIds.value = {}
      await refreshAll(true)
    } catch (err: unknown) {
      const msg = err instanceof Error ? err.message : '清空失败'
      toast.error(msg)
    } finally {
      clearing.value = false
    }
  }

  function prevPage() {
    if (currentPage.value > 1) {
      currentPage.value -= 1
      fetchRecords()
    }
  }

  function nextPage() {
    if (currentPage.value < totalPages.value) {
      currentPage.value += 1
      fetchRecords()
    }
  }

  let searchDebounceTimer: ReturnType<typeof setTimeout> | null = null
  watch([searchQuery, statusFilter, timeRange, modelFilter, accountFilter], ([query], [previous]) => {
    if (searchDebounceTimer) clearTimeout(searchDebounceTimer)
    if (query !== previous) {
      searchDebounceTimer = setTimeout(() => fetchRecords(true), 250)
    } else {
      void fetchRecords(true)
    }
  })

  // 进度单独轮询，避免频繁重新查询和渲染整页历史记录。
  const activity = shallowRef<CallActivitySnapshot>()
  const activityFailed = ref(false)
  let activityController: AbortController | undefined
  let disposed = false
  async function fetchActivity() {
    if (disposed) return
    activityController?.abort()
    const controller = new AbortController()
    activityController = controller
    try {
      const snapshot = await systemApi.getCallActivity(controller.signal)
      if (!controller.signal.aborted) {
        activity.value = snapshot
        activityFailed.value = false
      }
    } catch (err) {
      if (controller.signal.aborted) return
      activityFailed.value = true
      throw err // 交给 usePolling 退避重试
    } finally {
      if (activityController === controller) activityController = undefined
    }
  }
  const activityPoll = usePolling(fetchActivity, 2000)
  const historyPoll = usePolling(() => fetchRecords(), 10000)

  // 操作后即使暂停轮询也刷新一次，避免较早发出的查询覆盖新状态。
  function refreshActivity() {
    void fetchActivity().catch(() => { /* 进度面板已展示刷新失败 */ })
  }

  const replayBusy = ref(false)
  async function updateReplay(update: ReplayUpdate) {
    if (replayBusy.value) return
    if (update.enabled === false || update.keep_receiving === false) {
      const disable = update.enabled === false
      if (!(await confirm({
        title: disable ? '关闭断线回放' : '关闭断线续收',
        message: disable
          ? '将清理回放缓存并停止后台续收，在线请求继续正常输出。'
          : '将停止后台续收，在线请求继续正常输出。',
        confirmText: '确认关闭',
        variant: 'danger',
      }))) return
    }
    replayBusy.value = true
    try {
      const replay = await systemApi.updateReplay(update)
      if (activity.value) activity.value = { ...activity.value, replay }
      refreshActivity()
      toast.success('已更新当前进程的回放设置')
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '更新回放设置失败')
    } finally {
      replayBusy.value = false
    }
  }

  async function clearReplay() {
    if (replayBusy.value || !(await confirm({
      title: '清理回放缓存',
      message: '将删除当前进程的回放缓存并停止后台续收，在线请求继续正常输出。调用记录会保留。',
      confirmText: '确认清理',
      variant: 'danger',
    }))) return
    replayBusy.value = true
    try {
      const { cleared } = await systemApi.clearReplay()
      toast.success(`已清理 ${cleared} 条回放缓存`)
      refreshActivity()
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '清理回放缓存失败')
    } finally {
      replayBusy.value = false
    }
  }

  async function cancelDetached(id: string) {
    if (!(await confirm({
      title: '停止断线续收',
      message: '停止后会丢弃这次生成的回放缓存。若客户端已经重连，将继续正常输出。',
      confirmText: '确认停止',
      variant: 'danger',
    }))) return
    try {
      const { cancelled } = await systemApi.cancelDetached(id)
      if (cancelled) toast.success('已停止断线续收')
      else toast.info('请求已结束或客户端已重连')
      refreshActivity()
    } catch (err) {
      toast.error(err instanceof Error ? err.message : '停止续收失败')
    }
  }

  function refreshAll(resetPage = false) {
    activityPoll.run()
    return fetchRecords(resetPage)
  }
  usePageRefresh(() => refreshAll())

  watch(autoRefresh, enabled => {
    if (enabled) {
      activityPoll.resume()
      historyPoll.resume()
      void refreshAll()
    } else {
      activityPoll.pause()
      historyPoll.pause()
      activityController?.abort()
    }
  })

  onUnmounted(() => {
    disposed = true
    activityController?.abort()
    if (searchDebounceTimer) {
      clearTimeout(searchDebounceTimer)
      searchDebounceTimer = null
    }
    if (fetchController) {
      fetchController.abort()
      fetchController = null
    }
  })

  return {
    loading,
    clearing,
    autoRefresh,
    statusFilter,
    timeRange,
    maskEmails,
    modelFilter,
    accountFilter,
    searchQuery,
    currentPage,
    totalPages,
    expandedIds,
    data,
    activity,
    activityFailed,
    replayBusy,
    updateReplay,
    clearReplay,
    cancelDetached,
    toggleExpand,
    refreshAll,
    handleClear,
    prevPage,
    nextPage,
  }
}

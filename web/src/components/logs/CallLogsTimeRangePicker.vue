<script setup lang="ts">
import { computed, nextTick, ref, watch } from 'vue'
import { CalendarDays, ChevronDown, Clock3 } from 'lucide-vue-next'
import {
  callRecordTimeOptions,
  callRecordTimeRangeLabel,
  earliestCallRecordDate,
  localDateInputValue,
  resolveCallRecordTimeBounds,
  type CallRecordTimeFilter,
} from './callRecordTimeRange.ts'

const props = defineProps<{
  modelValue: CallRecordTimeFilter
}>()

const emit = defineEmits<{
  'update:modelValue': [value: CallRecordTimeFilter]
}>()

const trigger = ref<HTMLButtonElement>()
const popup = ref<HTMLDivElement>()
const open = ref(false)
const pendingRange = ref<CallRecordTimeFilter>({ range: '24h' })
const startDate = ref('')
const endDate = ref('')
const position = ref({ left: '12px', top: '12px', width: '352px' })

const label = computed(() => callRecordTimeRangeLabel(props.modelValue))
const timezone = Intl.DateTimeFormat().resolvedOptions().timeZone || '浏览器本地'
const earliestDate = earliestCallRecordDate()
const latestDate = localDateInputValue(new Date())
const rangeIsValid = computed(() => {
  if (pendingRange.value.range !== 'custom') return true
  return Boolean(
    startDate.value
      && endDate.value
      && startDate.value <= endDate.value
      && startDate.value >= earliestDate
      && endDate.value <= latestDate,
  )
})

function syncDateInputs(filter: CallRecordTimeFilter) {
  const now = new Date()
  const bounds = resolveCallRecordTimeBounds(filter, now)
  const start = bounds?.since ? new Date(bounds.since) : new Date(now.getFullYear(), now.getMonth(), now.getDate() - 1)
  const end = bounds?.until ? new Date(new Date(bounds.until).getTime() - 1) : now
  startDate.value = localDateInputValue(start)
  endDate.value = localDateInputValue(end)
}

function updatePosition() {
  const anchor = trigger.value?.getBoundingClientRect()
  if (!anchor || !open.value) return
  const viewportPadding = 12
  const width = Math.min(352, window.innerWidth - viewportPadding * 2)
  const left = Math.max(
    viewportPadding,
    Math.min(anchor.left, window.innerWidth - width - viewportPadding),
  )
  const popupHeight = popup.value?.getBoundingClientRect().height ?? Math.min(500, window.innerHeight * 0.8)
  const below = anchor.bottom + 8
  const top = below + popupHeight <= window.innerHeight - viewportPadding
    ? below
    : Math.max(viewportPadding, anchor.top - popupHeight - 8)
  position.value = { left: `${left}px`, top: `${top}px`, width: `${width}px` }
}

function setOpen(value: boolean) {
  open.value = value
}

async function openPicker() {
  if (open.value) return
  pendingRange.value = { ...props.modelValue }
  syncDateInputs(props.modelValue)
  setOpen(true)
  await nextTick()
  updatePosition()
}

function selectPreset(range: CallRecordTimeFilter['range']) {
  pendingRange.value = { range }
  if (range === 'custom') return
  syncDateInputs(pendingRange.value)
}

function changeDate(which: 'startDate' | 'endDate', value: string) {
  if (which === 'startDate') startDate.value = value
  else endDate.value = value
  pendingRange.value = { range: 'custom', startDate: startDate.value, endDate: endDate.value }
}

function applyRange() {
  if (!rangeIsValid.value) return
  const value = pendingRange.value.range === 'custom'
    ? { range: 'custom' as const, startDate: startDate.value, endDate: endDate.value }
    : { range: pendingRange.value.range }
  emit('update:modelValue', value)
  setOpen(false)
}

watch(open, (isOpen, _, onCleanup) => {
  if (!isOpen) return
  const onPointerDown = (event: PointerEvent) => {
    const target = event.target
    if (target instanceof Node && !trigger.value?.contains(target) && !popup.value?.contains(target)) {
      setOpen(false)
    }
  }
  const onKeydown = (event: KeyboardEvent) => {
    if (event.key === 'Escape') {
      setOpen(false)
      trigger.value?.focus()
    }
  }
  document.addEventListener('pointerdown', onPointerDown, true)
  document.addEventListener('keydown', onKeydown)
  window.addEventListener('resize', updatePosition)
  window.addEventListener('scroll', updatePosition, true)
  onCleanup(() => {
    document.removeEventListener('pointerdown', onPointerDown, true)
    document.removeEventListener('keydown', onKeydown)
    window.removeEventListener('resize', updatePosition)
    window.removeEventListener('scroll', updatePosition, true)
  })
})
</script>

<template>
  <button
    ref="trigger"
    type="button"
    aria-label="时间范围"
    :aria-expanded="open"
    aria-haspopup="dialog"
    class="filter-field inline-flex cursor-pointer items-center gap-2 px-2.5 text-left"
    @click="openPicker"
  >
    <CalendarDays class="size-3.5 shrink-0 text-cyan-300" />
    <span class="min-w-0 flex-1 truncate">{{ label }}</span>
    <ChevronDown
      class="size-3.5 shrink-0 transition-transform"
      :class="{ 'rotate-180': open }"
    />
  </button>

  <Teleport to="body">
    <div
      v-if="open"
      ref="popup"
      role="dialog"
      aria-label="时间范围筛选"
      :style="position"
      class="fixed z-[70] max-h-[min(80dvh,34rem)] overflow-y-auto rounded-2xl border border-slate-600/80 bg-[#111a32] p-3.5 text-gray-800 shadow-[0_18px_55px_#0009] ring-1 ring-cyan-300/10"
    >
      <div class="mb-2 flex items-center gap-2 text-xs font-semibold text-gray-900">
        <Clock3 class="size-3.5 text-cyan-300" />
        时间范围
      </div>

      <div
        role="group"
        aria-label="时间快捷范围"
        class="grid grid-cols-2 gap-1.5 sm:grid-cols-3"
      >
        <button
          v-for="option in callRecordTimeOptions"
          :key="option.key"
          type="button"
          :aria-pressed="pendingRange.range === option.key"
          class="min-h-8 rounded-lg border border-transparent px-2 text-xs transition-colors hover:border-cyan-300/20 hover:bg-cyan-400/10"
          :class="pendingRange.range === option.key
            ? 'border-cyan-300/30 bg-cyan-400/15 text-cyan-200'
            : 'text-gray-600'"
          @click="selectPreset(option.key)"
        >
          {{ option.label }}
        </button>
      </div>

      <div class="mt-3 border-t border-gray-200/70 pt-2.5">
        <div class="mb-2 text-[11px] text-gray-500">
          时区：{{ timezone }} · 最多保留近6个月 · 含结束日
        </div>
        <div class="grid grid-cols-[minmax(0,1fr)_auto_minmax(0,1fr)] items-end gap-2">
          <label class="min-w-0 space-y-1 text-[11px] text-gray-500">
            <span class="block">开始日期</span>
            <input
              aria-label="开始日期"
              :value="startDate"
              type="date"
              :min="earliestDate"
              :max="endDate || latestDate"
              class="h-9 w-full min-w-0 rounded-lg border border-gray-200 bg-slate-950/50 px-2 text-xs text-gray-800"
              @change="changeDate('startDate', ($event.target as HTMLInputElement).value)"
            >
          </label>
          <span class="pb-2 text-gray-500">→</span>
          <label class="min-w-0 space-y-1 text-[11px] text-gray-500">
            <span class="block">结束日期</span>
            <input
              aria-label="结束日期"
              :value="endDate"
              type="date"
              :min="startDate || earliestDate"
              :max="latestDate"
              class="h-9 w-full min-w-0 rounded-lg border border-gray-200 bg-slate-950/50 px-2 text-xs text-gray-800"
              @change="changeDate('endDate', ($event.target as HTMLInputElement).value)"
            >
          </label>
        </div>
        <p
          v-if="pendingRange.range === 'custom' && !rangeIsValid"
          role="alert"
          class="mt-2 text-[11px] text-rose-300"
        >
          请选择有效日期，并确保开始日期不晚于结束日期。
        </p>
        <div class="mt-3 flex justify-end">
          <button
            type="button"
            :disabled="!rangeIsValid"
            class="rounded-lg bg-cyan-400 px-3.5 py-1.5 text-xs font-semibold text-slate-950 transition-colors hover:bg-cyan-300 disabled:cursor-not-allowed disabled:opacity-45"
            @click="applyRange"
          >
            应用
          </button>
        </div>
      </div>
    </div>
  </Teleport>
</template>

<style scoped>
@reference "../../assets/main.css";

.filter-field {
  @apply h-9 w-full min-w-0 rounded-lg border border-gray-200 bg-slate-950/30 text-xs text-gray-800 transition-colors focus:border-cyan-400/70 focus:ring-2 focus:ring-cyan-400/15 focus:outline-none;
}
</style>

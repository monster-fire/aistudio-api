export type CallRecordTimeRange =
  | 'all'
  | 'today'
  | 'yesterday'
  | '15m'
  | '1h'
  | '24h'
  | '7d'
  | '14d'
  | '30d'
  | 'month'
  | 'last_month'
  | 'custom'

export interface CallRecordTimeFilter {
  range: CallRecordTimeRange
  startDate?: string
  endDate?: string
}

export interface CallRecordTimeBounds {
  since?: string
  until?: string
}

export const callRecordTimeOptions: Array<{ key: CallRecordTimeRange; label: string }> = [
  { key: 'all', label: '全部时间' },
  { key: 'today', label: '今天' },
  { key: 'yesterday', label: '昨天' },
  { key: '24h', label: '近24小时' },
  { key: '7d', label: '近7天' },
  { key: '14d', label: '近14天' },
  { key: '30d', label: '近30天' },
  { key: 'month', label: '本月' },
  { key: 'last_month', label: '上月' },
  { key: '15m', label: '近15分钟' },
  { key: '1h', label: '近1小时' },
]

export function localDateInputValue(date: Date) {
  const year = date.getFullYear()
  const month = String(date.getMonth() + 1).padStart(2, '0')
  const day = String(date.getDate()).padStart(2, '0')
  return `${year}-${month}-${day}`
}

export function earliestCallRecordDate(now = new Date()) {
  const firstOfTargetMonth = new Date(now.getFullYear(), now.getMonth() - 6, 1)
  const lastDayOfTargetMonth = new Date(
    firstOfTargetMonth.getFullYear(),
    firstOfTargetMonth.getMonth() + 1,
    0,
  ).getDate()
  firstOfTargetMonth.setDate(Math.min(now.getDate(), lastDayOfTargetMonth))
  return localDateInputValue(firstOfTargetMonth)
}

function localStartOfDate(value: string) {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value)
  if (!match) return null
  const [, year, month, day] = match
  const result = new Date(Number(year), Number(month) - 1, Number(day))
  return localDateInputValue(result) === value ? result : null
}

export function resolveCallRecordTimeBounds(
  filter: CallRecordTimeFilter,
  now = new Date(),
): CallRecordTimeBounds | null {
  const end = new Date(now)
  let start: Date

  switch (filter.range) {
    case 'all':
      return {}
    case '15m':
      start = new Date(end.getTime() - 15 * 60_000)
      break
    case '1h':
      start = new Date(end.getTime() - 60 * 60_000)
      break
    case '24h':
      start = new Date(end.getTime() - 24 * 60 * 60_000)
      break
    case '7d':
    case '14d':
    case '30d':
      start = new Date(end.getTime() - Number(filter.range.slice(0, -1)) * 24 * 60 * 60_000)
      break
    case 'today':
      start = new Date(end.getFullYear(), end.getMonth(), end.getDate())
      break
    case 'yesterday':
      start = new Date(end.getFullYear(), end.getMonth(), end.getDate() - 1)
      end.setHours(0, 0, 0, 0)
      break
    case 'month':
      start = new Date(end.getFullYear(), end.getMonth(), 1)
      break
    case 'last_month':
      start = new Date(end.getFullYear(), end.getMonth() - 1, 1)
      end.setFullYear(end.getFullYear(), end.getMonth(), 1)
      end.setHours(0, 0, 0, 0)
      break
    case 'custom': {
      const customStart = localStartOfDate(filter.startDate ?? '')
      const customEnd = localStartOfDate(filter.endDate ?? '')
      if (!customStart || !customEnd || customStart > customEnd) return null
      start = customStart
      end.setTime(customEnd.getTime())
      end.setDate(end.getDate() + 1)
      break
    }
  }

  return { since: start.toISOString(), until: end.toISOString() }
}

export function callRecordTimeRangeLabel(filter: CallRecordTimeFilter) {
  const preset = callRecordTimeOptions.find(option => option.key === filter.range)
  if (preset) return preset.label
  if (filter.startDate && filter.endDate) {
    return `${filter.startDate} 至 ${filter.endDate}`
  }
  return '自定义范围'
}

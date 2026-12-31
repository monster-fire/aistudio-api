import type { CallRecordItem } from '@/types/system.ts'

const finishReasons: Record<string, string> = {
  STOP: '正常结束',
  MAX_TOKENS: '达到输出上限',
  SAFETY: '安全限制',
  RECITATION: '引用限制',
  LANGUAGE: '语言限制',
  BLOCKLIST: '命中屏蔽词',
  PROHIBITED_CONTENT: '内容受限',
  SPII: '敏感个人信息',
  MALFORMED_FUNCTION_CALL: '函数调用格式错误',
  IMAGE_SAFETY: '图片安全限制',
  UNEXPECTED_TOOL_CALL: '意外的工具调用',
  TOO_MANY_TOOL_CALLS: '工具调用次数超限',
  IMAGE_PROHIBITED_CONTENT: '图片内容受限',
  NO_IMAGE: '未生成图片',
  IMAGE_RECITATION: '图片引用限制',
  MISSING_THOUGHT_SIGNATURE: '缺少思考签名',
  FINISH_REASON_UNSPECIFIED: '未指定原因',
  IMAGE_OTHER: '图片生成异常',
  OTHER: '其他原因',
}

const httpReasons: Record<number, string> = {
  400: '请求参数错误',
  401: '认证失败',
  403: '权限不足',
  404: '资源不存在',
  408: '请求超时',
  429: '请求限流',
  500: '服务异常',
  502: '上游异常',
  503: '服务不可用',
  504: '请求超时',
}

export function finishLabel(reason: string) {
  return finishReasons[reason] ?? reason
}

export function summaryLabel(record: CallRecordItem) {
  if (record.status === 'success') {
    return record.finish_reason ? finishLabel(record.finish_reason) : '请求成功'
  }
  return httpReasons[record.http_status] ?? '请求失败'
}

export function percentage(amount: number, total: number) {
  const value = 100 * amount / total
  return value > 0 && value < 0.1 ? '<0.1%' : `${value.toFixed(1)}%`
}

export function timingSegments(record: CallRecordItem) {
  const { duration_ms: total, ttft_ms: first } = record
  if (total <= 0) return []
  const includesRetry = record.stream && record.status === 'success' && (record.attempt_details?.length ?? 0) > 1
  const stages = [
    { label: includesRetry ? '准备及重试' : '准备', ms: record.preparation_ms, color: 'bg-slate-400' },
    { label: record.stream ? '等待首包' : '等待响应', ms: record.wait_ms, color: 'bg-cyan-400' },
    { label: '思考', ms: record.thinking_ms, color: 'bg-violet-400' },
    { label: '输出', ms: record.output_ms, color: 'bg-emerald-400' },
  ].flatMap(stage => stage.ms != null && stage.ms >= 0 ? [{ ...stage, ms: stage.ms }] : [])

  // 旧记录仅能区分首包前后，首包后的时间也可能包含思考。
  if (!stages.length && first != null && first >= 0 && first <= total) {
    return [
      { label: '首包前', ms: first, color: 'bg-cyan-400' },
      { label: '首包后', ms: total - first, color: 'bg-blue-400' },
    ]
  }
  return stages
}

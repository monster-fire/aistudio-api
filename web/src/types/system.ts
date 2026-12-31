export interface SystemConfig {
  port: number
  signer_mode?: string
  signer_ready?: boolean
  signer_running?: boolean
  proxy_configured: boolean
  auth_enabled: boolean
  yaml_content: string
  log_level?: string
  dump_requests?: boolean
  debug_env_active?: boolean
  dump_to_file?: boolean
  dump_dir?: string
}
export interface UpdateLoggingConfigRequest {
  level?: string
  dump_requests?: boolean
  dump_to_file?: boolean
  dump_dir?: string
}
export interface UpdateLoggingConfigResponse {
  ok: boolean
  log_level: string
  dump_requests: boolean
  debug_env_active: boolean
  dump_to_file: boolean
  dump_dir: string
}

export interface HealthCheckResponse {
  status: string
}

export interface RuntimeLogEntry {
  id: number
  timestamp: string
  level: string
  logger: string
  message: string
}

export interface RuntimeLogsResponse {
  items: RuntimeLogEntry[]
  stream_id: string
  cursor: number
  capacity: number
  level: string
  reset: boolean
}

export interface ApiKeyItem {
  name: string
  key: string
  created_at?: string | null
}

export interface CreateApiKeyRequest {
  name?: string
  key?: string
}

export interface UpdateApiKeyRequest {
  name: string
}

export interface ReplayStatus {
  enabled: boolean
  keep_receiving: boolean
  max_detached: number
  entries: number
  max_entries: number
  bytes: number
  total_bytes: number
  entry_bytes: number
  detached: number
  pending: number
  ttl_seconds: number
  available: boolean
}

export type ReplayUpdate = Partial<Pick<ReplayStatus, 'enabled' | 'keep_receiving' | 'max_detached'>>

// 旧的调用记录没有请求级指标。
export interface RequestDetails {
  request_id?: string
  generation_tokens_per_second?: number | null
  tool_count?: number
  source_count?: number
  has_image?: boolean
  tool_tokens?: number | null
  finish_reason?: string | null
  attempt_details?: {
    attempt: number
    duration_ms: number
    reason: string | null
  }[]
}

export interface CallActivity extends RequestDetails {
  id: string
  model: string
  stream: boolean
  status: 'active' | 'success' | 'error' | 'aborted'
  phase: 'preparing' | 'waiting' | 'thinking' | 'generating' | 'finished'
  started_at: string
  elapsed_ms: number
  attempts: number
  upstream_ms: number | null
  first_token_ms: number | null
  first_token_kind: 'thinking' | 'body' | 'other' | 'complete' | null
  first_body_ms: number | null
  output_tokens: number | null
  tokens_per_second: number | null
  detached: boolean
  delivery_status?: 'sending' | 'receiving' | 'pending' | 'replaying' | 'replayed' | 'delivered'
    | 'expired' | 'cancelled' | 'failed' | 'cleared' | null
  delivery_reason?: string | null
  expires_in_seconds?: number | null
  replay_count?: number
}

export interface CallActivitySnapshot {
  active: number
  items: CallActivity[]
  replay?: ReplayStatus
}

export interface CallRecordItem extends RequestDetails {
  id: string
  timestamp: string
  endpoint: string
  model: string
  account_id: string
  account_name: string
  auth_user: string
  tier: string
  status: 'success' | 'rate_limited' | 'error' | string
  http_status: number
  stream: boolean
  duration_ms: number
  ttft_ms?: number | null
  preparation_ms?: number | null
  wait_ms?: number | null
  thinking_ms?: number | null
  output_ms?: number | null
  prompt_tokens: number
  completion_tokens: number
  reasoning_tokens: number
  cached_tokens: number
  total_tokens: number
  error_message: string
  cooldown_seconds?: number | null
  limit_unit: string
  limit_value?: number | null
  dimension?: string
}

export interface CallRecordsSummary {
  total: number
  success: number
  rate_limited: number
  error: number
  prompt_tokens: number
  completion_tokens: number
  reasoning_tokens: number
  cached_tokens: number
  total_tokens: number
  avg_duration_ms: number
  avg_ttft_ms?: number | null
}

export interface CallRecordsAccountOption {
  id: string
  name: string
  auth_user: string
}

export interface CallRecordModelSummary {
  requests: number
  success: number
  rate_limited: number
  errors: number
  prompt_tokens: number
  completion_tokens: number
  reasoning_tokens: number
  cached_tokens: number
  total_tokens: number
  last_used: string | null
}

export interface CallRecordsResponse {
  total: number
  limit: number
  offset: number
  items: CallRecordItem[]
  summary: CallRecordsSummary
  models: string[]
  model_summaries?: Record<string, CallRecordModelSummary>
  accounts: CallRecordsAccountOption[]
}

export interface CallRecordsQuery {
  since?: string
  until?: string
  limit?: number
  offset?: number
  status?: string
  model?: string
  account_id?: string
  search?: string
}

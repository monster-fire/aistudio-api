import { request } from './client.ts'
import type {
  StatsResponse,
  RotationStatusResponse,
  ClearCooldownRequest,
  SystemConfig,
  ApiKeyItem,
  CreateApiKeyRequest,
  UpdateApiKeyRequest,
  UpdateLoggingConfigRequest,
  UpdateLoggingConfigResponse,
  HealthCheckResponse,
  RuntimeLogsResponse,
  CallActivitySnapshot,
  ReplayStatus,
  ReplayUpdate,
  CallRecordsResponse,
  CallRecordsQuery,
} from '@/types'
import type { SystemConfigDefaults } from '@/components/config/types.ts'


export const systemApi = {
  health(): Promise<HealthCheckResponse> {
    return request<HealthCheckResponse>('/health')
  },

  getStats(): Promise<StatsResponse> {
    return request<StatsResponse>('/stats')
  },

  getRotation(): Promise<RotationStatusResponse> {
    return request<RotationStatusResponse>('/rotation')
  },

  clearCooldown(req: ClearCooldownRequest = {}): Promise<{ ok: boolean; accounts: Record<string, unknown> }> {
    return request('/rotation/clear-cooldown', {
      method: 'POST',
      body: JSON.stringify(req),
    })
  },
  cleanupGhosts(): Promise<{ ok: boolean; cleaned_count: number; cleaned_ids: string[]; accounts: Record<string, unknown> }> {
    return request('/rotation/cleanup-ghosts', {
      method: 'POST',
    })
  },


  forceNextAccount(): Promise<{ ok: boolean; account: { id: string; name: string; email: string | null } }> {
    return request('/rotation/next', {
      method: 'POST',
    })
  },

  getConfig(): Promise<SystemConfig> {
    return request<SystemConfig>('/config')
  },

  getConfigDefaults(): Promise<SystemConfigDefaults> {
    return request<SystemConfigDefaults>('/config/defaults')
  },

  updateConfigYaml(yamlContent: string): Promise<{ ok: boolean; message: string }> {
    return request('/config/yaml', {
      method: 'PUT',
      body: JSON.stringify({ yaml_content: yamlContent }),
    })
  },

  updateLoggingConfig(req: UpdateLoggingConfigRequest): Promise<UpdateLoggingConfigResponse> {
    return request<UpdateLoggingConfigResponse>('/config/logging', {
      method: 'PUT',
      body: JSON.stringify(req),
    })
  },

  listApiKeys(): Promise<ApiKeyItem[]> {
    return request<ApiKeyItem[]>('/api-keys')
  },

  createApiKey(req: CreateApiKeyRequest): Promise<ApiKeyItem> {
    return request<ApiKeyItem>('/api-keys', {
      method: 'POST',
      body: JSON.stringify(req),
    })
  },

  deleteApiKey(keyValue: string): Promise<{ ok: boolean }> {
    return request<{ ok: boolean }>(`/api-keys/${encodeURIComponent(keyValue)}`, {
      method: 'DELETE',
    })
  },

  updateApiKeyName(keyValue: string, req: UpdateApiKeyRequest): Promise<ApiKeyItem> {
    return request<ApiKeyItem>(`/api-keys/${encodeURIComponent(keyValue)}`, {
      method: 'PUT',
      body: JSON.stringify(req),
    })
  },

  getCallActivity(signal: AbortSignal): Promise<CallActivitySnapshot> {
    return request('/api/call-activity', { signal, cache: 'no-store' })
  },

  getRuntimeLogs(after: number, streamId: string | undefined, signal: AbortSignal): Promise<RuntimeLogsResponse> {
    const query = new URLSearchParams({ after: String(after) })
    if (streamId) query.set('stream_id', streamId)
    return request(`/api/runtime-logs?${query}`, { signal, cache: 'no-store' })
  },

  cancelDetached(id: string): Promise<{ cancelled: boolean }> {
    return request(`/api/call-activity/${encodeURIComponent(id)}`, { method: 'DELETE' })
  },

  updateReplay(update: ReplayUpdate): Promise<ReplayStatus> {
    return request('/api/replay', { method: 'PATCH', body: JSON.stringify(update) })
  },

  clearReplay(): Promise<{ cleared: number }> {
    return request('/api/replay', { method: 'DELETE' })
  },

  getCallRecords(params: CallRecordsQuery = {}, options: { signal?: AbortSignal } = {}): Promise<CallRecordsResponse> {
    const query = new URLSearchParams()
    if (params.limit !== undefined) query.set('limit', String(params.limit))
    if (params.offset !== undefined) query.set('offset', String(params.offset))
    if (params.status && params.status !== 'all') query.set('status', params.status)
    if (params.since) query.set('since', params.since)
    if (params.until) query.set('until', params.until)
    if (params.model) query.set('model', params.model)
    if (params.account_id) query.set('account_id', params.account_id)
    if (params.search) query.set('search', params.search)
    const qs = query.toString()
    return request<CallRecordsResponse>(`/api/call-records${qs ? `?${qs}` : ''}`, {
      signal: options.signal,
    })
  },

  clearCallRecords(): Promise<{ ok: boolean; cleared: number }> {
    return request<{ ok: boolean; cleared: number }>('/api/call-records', {
      method: 'DELETE',
    })
  },
}

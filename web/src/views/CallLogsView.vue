<script setup lang="ts">
import { ref, watch } from 'vue'
import { ListFilter } from 'lucide-vue-next'
import CallRecordRow from '@/components/logs/CallRecordRow.vue'
import CallLogsSummaryCards from '@/components/logs/CallLogsSummaryCards.vue'
import CallLogsToolbar from '@/components/logs/CallLogsToolbar.vue'
import CallLogsPagination from '@/components/logs/CallLogsPagination.vue'
import CallActivityPanel from '@/components/logs/CallActivityPanel.vue'
import CallReplayPanel from '@/components/logs/CallReplayPanel.vue'
import { useCallRecords } from '@/components/logs/useCallRecords.ts'

const {
  loading,
  clearing,
  autoRefresh,
  statusFilter,
  timeFilter,
  maskEmails,
  modelFilter,
  accountFilter,
  searchQuery,
  currentPage,
  totalPages,
  expandedIds,
  data,
  toggleExpand,
  activity,
  activityFailed,
  replayBusy,
  updateReplay,
  clearReplay,
  cancelDetached,
  refreshAll,
  handleClear,
  prevPage,
  nextPage,
} = useCallRecords()

const recordsPane = ref<HTMLElement>()
watch([currentPage, statusFilter, timeFilter, modelFilter, accountFilter, searchQuery], () => {
  recordsPane.value?.scrollTo(0, 0)
})
</script>

<template>
  <div class="min-w-0 space-y-4">
    <CallLogsSummaryCards :summary="data.summary" />

    <div class="glass-panel">
      <CallActivityPanel
        :snapshot="activity"
        :failed="activityFailed"
        :paused="!autoRefresh"
        @cancel="cancelDetached"
      />
      <CallReplayPanel
        v-if="activity?.replay"
        :replay="activity.replay"
        :busy="replayBusy"
        @update="updateReplay"
        @clear="clearReplay"
      />
    </div>

    <div class="glass-panel overflow-hidden">
      <CallLogsToolbar
        v-model:status-filter="statusFilter"
        v-model:time-filter="timeFilter"
        v-model:mask-emails="maskEmails"
        v-model:model-filter="modelFilter"
        v-model:account-filter="accountFilter"
        v-model:search-query="searchQuery"
        v-model:auto-refresh="autoRefresh"
        :loading="loading"
        :clearing="clearing"
        :total="data.total"
        :models="data.models"
        :accounts="data.accounts"
        @refresh="refreshAll()"
        @clear="handleClear"
      />
      <div
        ref="recordsPane"
        tabindex="0"
        role="region"
        aria-label="调用记录列表"
        :aria-busy="loading"
        class="max-h-[68dvh] overflow-auto focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-cyan-300/60"
      >
        <table class="w-full table-auto border-collapse text-left text-sm md:min-w-[900px]">
          <thead class="sticky top-0 z-10 bg-[#11182d]/95 shadow-[0_1px_0_#98baff2a] backdrop-blur-md">
            <tr class="text-xs font-medium tracking-wide whitespace-nowrap text-gray-600">
              <th
                class="w-6 px-1 py-3 md:w-8 md:px-3"
                aria-label="详情"
              />
              <th class="hidden md:table-cell py-3 px-3">
                时间
              </th>
              <th class="px-1 py-3 md:px-3">
                状态
              </th>
              <th class="px-1 py-3 md:px-3">
                模型 / 接口
              </th>
              <th class="hidden md:table-cell py-3 px-3">
                账号
              </th>
              <th class="hidden md:table-cell py-3 px-3 text-right">
                Tokens
              </th>
              <th class="py-3 pr-3 pl-1 text-right md:pl-3">
                耗时
              </th>
              <th class="hidden md:table-cell py-3 px-4">
                摘要 / 错误原因
              </th>
            </tr>
          </thead>
          <tbody class="divide-y divide-gray-100 text-xs font-mono">
            <CallRecordRow
              v-for="rec in data.items"
              :key="rec.id"
              :record="rec"
              :mask-emails="maskEmails"
              :expanded="Boolean(expandedIds[rec.id])"
              @toggle="toggleExpand(rec.id)"
            />

            <tr v-if="!data.items.length">
              <td
                colspan="8"
                class="py-14 text-center text-gray-400 text-xs font-sans"
              >
                <ListFilter class="mx-auto mb-3 size-5 text-cyan-300/70" />
                {{ loading ? '正在加载调用记录…' : '暂无符合条件的调用记录' }}
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <CallLogsPagination
        :total="data.total"
        :current-page="currentPage"
        :total-pages="totalPages"
        @prev="prevPage"
        @next="nextPage"
      />
    </div>
  </div>
</template>

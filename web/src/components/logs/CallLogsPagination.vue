<script setup lang="ts">
import Button from '@/components/ui/Button.vue'
import { ChevronLeft, ChevronRight } from 'lucide-vue-next'

defineProps<{
  total: number
  currentPage: number
  totalPages: number
}>()

const emit = defineEmits<{
  prev: []
  next: []
}>()
</script>

<template>
  <div
    v-if="total > 0"
    class="flex items-center justify-between gap-1 border-t border-gray-100 px-3 py-3 text-xs text-gray-600 tabular-nums sm:px-4"
  >
    <span>
      共 {{ total }} 条 · 第 {{ currentPage }} / {{ totalPages }} 页
    </span>
    <div class="flex items-center gap-1.5">
      <Button
        variant="secondary"
        size="sm"
        aria-label="上一页"
        :disabled="currentPage <= 1"
        @click="emit('prev')"
      >
        <ChevronLeft class="w-3.5 h-3.5" />
        <span class="hidden sm:inline">上一页</span>
      </Button>
      <Button
        variant="secondary"
        size="sm"
        aria-label="下一页"
        :disabled="currentPage >= totalPages"
        @click="emit('next')"
      >
        <span class="hidden sm:inline">下一页</span>
        <ChevronRight class="w-3.5 h-3.5" />
      </Button>
    </div>
  </div>
</template>

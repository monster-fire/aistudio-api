<script setup lang="ts">
interface Props {
  accent?: 'cyan' | 'mint' | 'pink' | 'violet'
  label: string
  value: string | number
  subValue?: string
  color?: 'default' | 'green' | 'amber' | 'red' | 'blue'
}

withDefaults(defineProps<Props>(), {
  subValue: '',
  accent: 'cyan',
  color: 'default',
})
</script>

<template>
  <div
    class="stat glass-panel relative isolate min-w-0 overflow-hidden px-3.5 py-3 sm:px-4 sm:py-4 xl:px-5"
    :data-accent="accent"
  >
    <svg
      class="absolute -right-2 -bottom-px -z-10 h-[75%] w-[52%] opacity-25"
      viewBox="0 0 160 100"
      preserveAspectRatio="none"
      aria-hidden="true"
      fill="none"
    >
      <path
        v-for="i in 16"
        :key="i"
        :d="`M ${i * 7 - 25} 108 Q ${56 + i * 6} ${104 - i * 4}, ${99 + i * 3} ${65 - i * 1.8} T 176 ${4 + i * 5}`"
        stroke="var(--accent)"
        stroke-width=".85"
      />
    </svg>
    <div class="flex items-center justify-between gap-1 text-xs font-medium tracking-wide text-gray-600 sm:text-[13px]">
      <span>{{ label }}</span>
      <span class="stat-icon rounded-lg p-1.5">
        <slot name="icon" />
      </span>
    </div>
    <div
      class="stat-value my-1 truncate font-semibold tabular-nums tracking-tight"
      :class="{
        'text-emerald-600': color === 'green',
        'text-amber-600': color === 'amber',
        'text-rose-600': color === 'red',
        'text-blue-600': color === 'blue',
        'stat-value-long': String(value).length > 12,
      }"
      :title="String(value)"
    >
      {{ value }}
    </div>
    <div
      v-if="subValue"
      class="truncate text-[11px] tabular-nums text-gray-400 sm:text-xs"
      :title="subValue"
    >
      {{ subValue }}
    </div>
  </div>
</template>

<style scoped>
.stat {
  --accent: #45e7ff;
  background: radial-gradient(ellipse at 96% 11%, color-mix(in srgb, var(--accent) 11%, transparent), transparent 80%), var(--glass-base);
}
.stat[data-accent="mint"] { --accent: #54f3c7; }
.stat[data-accent="pink"] { --accent: #f58bfb; }
.stat[data-accent="violet"] { --accent: #ac97ff; }
.stat::before {
  content: "";
  position: absolute;
  inset: 0 12% auto;
  height: 1px;
  background: linear-gradient(90deg, transparent, var(--accent), transparent);
  opacity: .55;
}
.stat-icon {
  color: var(--accent);
  background: color-mix(in srgb, var(--accent) 10%, transparent);
  box-shadow: inset 0 0 0 1px color-mix(in srgb, var(--accent) 17%, transparent);
}
.stat-icon :deep(svg) { color: inherit; }
.stat-value { font-size: clamp(1.15rem, 2.05vw, 1.875rem); line-height: 1.35; }
.stat-value-long { font-size: 1.08rem; line-height: 2.2; }
</style>

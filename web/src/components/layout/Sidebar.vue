<script setup lang="ts">
import { LayoutDashboard, Users, ScrollText, SquareTerminal, Sliders, Key, LogOut, ChevronRight, Radio } from 'lucide-vue-next'
import { useAuthStore } from '@/stores/auth.ts'
import { useRouter, useRoute } from 'vue-router'
import { useSystemHealth } from '@/composables/useSystemHealth.ts'

defineProps<{
  open: boolean
}>()

const emit = defineEmits<{
  'update:open': [val: boolean]
  openTokenModal: []
}>()

const authStore = useAuthStore()
const router = useRouter()
const route = useRoute()
const { state: healthState } = useSystemHealth(15000)

const navItems = [
  {
    name: '控制面板',
    path: '/',
    icon: LayoutDashboard,
  },
  {
    name: '账号管理',
    path: '/accounts',
    icon: Users,
  },
  {
    name: '调用记录',
    path: '/logs',
    icon: ScrollText,
  },
  {
    name: '运行日志',
    path: '/runtime-logs',
    icon: SquareTerminal,
  },
  {
    name: '系统与模型配置',
    path: '/settings',
    icon: Sliders,
  },
]

function handleNav(path: string) {
  router.push(path)
  emit('update:open', false)
}

function handleLogout() {
  authStore.logout()
  router.push('/login')
}
</script>

<template>
  <!-- Mobile Backdrop -->
  <div
    v-if="open"
    class="fixed inset-0 z-40 bg-slate-950/70 backdrop-blur-xs lg:hidden transition-opacity"
    @click="emit('update:open', false)"
  />

  <!-- Sidebar -->
  <aside
    :class="[
      'sidebar fixed inset-y-0 left-0 z-40 w-60 flex flex-col transition-transform duration-200 ease-in-out lg:translate-x-0',
      open ? 'translate-x-0 shadow-2xl lg:shadow-none' : 'max-lg:invisible -translate-x-full',
    ]"
  >
    <!-- Logo Header -->
    <div class="flex h-20 shrink-0 items-center gap-3 px-5">
      <img
        src="@/assets/mark.svg"
        alt=""
        class="w-10 drop-shadow-[0_0_12px_#2bd5ff55]"
      >
      <div class="flex flex-col">
        <span class="text-[17px] font-bold tracking-tight">AI Studio <span class="text-brand-600">Proxy</span></span>
        <span class="mt-0.5 font-mono text-[10px] tracking-[.18em] text-gray-400">GEMINI GATEWAY</span>
      </div>
    </div>

    <!-- Nav Items -->
    <nav
      class="min-h-0 shrink-0 space-y-2 overflow-y-auto px-3.5 pb-3 pt-5"
      aria-label="主导航"
    >
      <div class="mb-4 flex items-center gap-3 px-3 font-mono text-[10px] tracking-[.22em] text-gray-400">
        WORKSPACE
        <span class="h-px flex-1 bg-gradient-to-r from-slate-600/60 to-transparent" />
      </div>
      <button
        v-for="item in navItems"
        :key="item.path"
        type="button"
        :aria-current="route.path === item.path ? 'page' : undefined"
        class="nav-item relative flex w-full items-center gap-3.5 rounded-lg border border-transparent px-3.5 py-3 text-left text-sm font-medium text-gray-600 transition-colors hover:bg-gray-100/60 hover:text-gray-900"
        @click="handleNav(item.path)"
      >
        <component
          :is="item.icon"
          class="size-[18px] shrink-0"
          :class="route.path === item.path ? 'text-brand-600' : 'text-gray-400'"
        />
        <span>{{ item.name }}</span>
        <ChevronRight
          v-if="route.path === item.path"
          class="ml-auto size-4"
        />
      </button>
    </nav>
    <div
      aria-hidden="true"
      class="skyline min-h-0 flex-1"
    />

    <!-- Footer Status / Action -->
    <div class="flex shrink-0 flex-col gap-2 px-4 pb-5 pt-2">
      <button
        v-if="authStore.authEnabled"
        type="button"
        class="w-full flex items-center justify-between px-3 py-2 rounded-xl text-xs font-medium text-gray-600 hover:bg-gray-100 transition-colors cursor-pointer"
        @click="emit('openTokenModal')"
      >
        <div class="flex items-center gap-2">
          <Key class="w-4 h-4 text-gray-400" />
          <span>控制台密码设置</span>
        </div>
        <span class="text-[10px] text-gray-400 font-mono">配置</span>
      </button>

      <div class="flex items-center justify-between rounded-lg border border-gray-200/60 bg-gray-50/60 px-3 py-3 text-xs">
        <div class="flex items-center gap-2">
          <span
            class="w-2 h-2 rounded-full transition-colors"
            :class="{
              'bg-emerald-500 shadow-[0_0_9px_#21ffc2]': healthState === 'online',
              'bg-rose-500': healthState === 'offline',
              'bg-amber-400 animate-pulse': healthState === 'checking',
            }"
          />
          <span class="font-medium text-gray-700">
            {{ healthState === 'online' ? '系统在线' : healthState === 'offline' ? '服务离线' : '探测中' }}
          </span>
        </div>

        <Radio
          v-if="!authStore.authEnabled"
          class="size-4 text-gray-400"
        />
        <button
          v-if="authStore.authEnabled"
          type="button"
          class="text-gray-400 hover:text-rose-600 transition-colors p-1 rounded hover:bg-gray-200 cursor-pointer"
          title="退出登录"
          @click="handleLogout"
        >
          <LogOut class="w-4 h-4" />
        </button>
      </div>
    </div>
  </aside>
</template>

<style scoped>
.sidebar {
  background: linear-gradient(180deg, #0c142bea 0%, #090f24ee 55%, #080d1df5);
  border-right: 1px solid var(--glass-border);
  backdrop-filter: blur(24px);
}
.skyline {
  background: url('@/assets/skyline.svg') center bottom / 100% auto no-repeat;
  mask-image: linear-gradient(transparent, #000 18%, #000 80%, transparent);
}
.nav-item[aria-current] {
  color: #8bf6ff;
  background: linear-gradient(100deg, #18deff27, #2198ff0d);
  border-color: #28d7ff42;
  box-shadow: inset 0 1px #adebff0a, 0 0 24px #0ac6ff08;
}
.nav-item[aria-current]::before {
  content: "";
  position: absolute;
  left: -1px;
  width: 3px;
  height: 55%;
  background: #57efff;
  box-shadow: 0 0 12px #27dcff;
  border-radius: 2px;
}
@media (max-height: 570px) {
  nav { flex: 1; }
  .skyline { display: none; }
}
</style>

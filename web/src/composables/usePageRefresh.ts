import { inject, onUnmounted, type InjectionKey, type ShallowRef } from 'vue'

type RefreshPage = () => Promise<void>
export const pageRefreshKey: InjectionKey<ShallowRef<RefreshPage | undefined>> = Symbol('pageRefresh')

/** 页面可以接管顶栏刷新，离开时交回布局。 */
export function usePageRefresh(refresh: RefreshPage) {
  const handler = inject(pageRefreshKey, null)
  if (!handler) return
  handler.value = refresh
  onUnmounted(() => {
    if (handler.value === refresh) handler.value = undefined
  })
}

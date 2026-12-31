# Design

## Source of truth
Active · 2026-12-31 · AI Studio Proxy 管理控制台

页面和交互依据 `web/src/router/index.ts`、`web/src/views/`、`web/src/components/logs/`、`web/src/components/ui/`、`README.md` 及调用记录截图。全站赛博朋克、透明毛玻璃和仅显示进行中的生成进度来自产品需求。配色、动效和紧凑布局为本次设计选择。

## Brand
深色、克制的霓虹和清晰的中文信息。保留 AI Studio Proxy 品牌、在线状态、鉴权状态和确切的错误分类。装饰图形不模拟业务数据。

## Product goals
快速识别哪些请求正在等待、一次调用耗时在哪里、为什么失败。历史筛选与统计一致，用户可以复制可用的诊断信息。视觉改动不影响上游或重试策略。

## Personas and jobs
自托管用户使用桌面或手机检查调用、管理账号、排查服务和修改配置。分享截图时可在调用记录中隐藏邮箱。

## Information architecture
`/` 控制面板、`/accounts` 账号、`/logs` 调用、`/runtime-logs` 日志、`/settings` 设置共用导航和顶栏。`/login` 单独布局。调用页依次为统计、进度与回放、历史筛选和记录详情。

## Design principles
内容和操作优先。颜色与文字双重表达状态。默认展示摘要，分段时间、原始错误和尝试记录按需展开。未知指标留空或标注缺失。

## Visual language
夜蓝底色配低对比网格、城市剪影和蓝紫光晕。主操作使用电青，紫色及粉色区分维度，警示采用黄、橙、红。中文使用系统字体，标识和数值使用等宽或等宽数字。按 4px 间距排布，面板间距 16–24px，玻璃主面板细边、圆角，次级信息使用低对比底色和分隔线。使用 Lucide 图标。

## Components
`web/src/assets/main.css` 集中管理 Tailwind 色板、玻璃、表单和焦点。`components/layout/` 管理导航及品牌。`components/ui/` 复用按钮、徽标、统计卡、弹窗。进度条长度表示已用时间分布，当前阶段用小范围呼吸灯标识。

## Accessibility
以 WCAG AA 对比度为目标。按钮支持键盘、可见焦点、图标操作有名称，展开控件有状态，装饰对读屏隐藏。保留浏览器缩放并尊重减少动态效果设置。

## Responsive behavior
桌面固定侧栏，窄屏使用抽屉。手机保留核心时间和状态，其余数据可展开。宽表局部滚动，长 ID 和报错可换行。关键操作不依赖悬停。

## Interaction states
加载和空结果使用文字说明。刷新失败保留已有数据，区分暂停和离线。操作成功有反馈，忙碌状态禁用重复提交，清空需要确认。

## Content voice
简短中文。区分首包和正文首字、等待和重试、平均速率和实测速率。错误保留上游代码供定位。

## Implementation constraints
Vue 3、Tailwind CSS、TypeScript 与 Bun，图形随前端打包。避免逐行模糊和长时间动画。构建后在桌面及窄屏检查主路径、筛选、展开、空状态和错误反馈。

## Open questions
当前按中文、深色单主题、浏览器本地日期实现。无阻塞项。

# DESIGN.md: Cowboy Connect（设计系统提取）

> 本文件由 firecrawl-website-design-clone 工作流生成，作为 BikeMS 前端 UI 改版的视觉基准。
> 仅参考其设计语言（配色/布局/组件风格）；Cowboy 的 Logo、摄影图与文案不可复用。

## Source

- URL: https://cowboy.com/products/connect
- Capture date: 2026-09-28
- Evidence: Firecrawl v2 scrape（`branding` + `images` + `markdown`，置信度 0.9）+ 全页截图（1920×29516，切片存于 `../.firecrawl/chunk-*.png`，原始长图 `../.firecrawl/cowboy-screenshot.png`，本地工件、不入库）

## Reference Screenshot

![Cowboy Connect 全页截图](../.firecrawl/cowboy-screenshot.png)

以截图为布局/层级/密度/气质的视觉事实来源；下方 token 是同一页面的机器可读形式。

## Design Summary

极简「瑞士风」电动车产品页：大面积暖白/奶油底色上放置近黑文字与摄影，视觉层级完全靠字号对比与留白驱动，而非边框和阴影。交互元素只有三种形态——黑色胶囊按钮（主 CTA）、浅灰平面按钮（次级）、无框透明输入框。数据呈现用「深灰大数字卡片」，地图用浅米灰底 + 深色聚合点。整体气质：克制、精密、城市感（目标人群 "tech-savvy urban commuters"，与 BikeMS 场景天然契合）。

## Design Tokens

### Colors

| 角色 | 值 | 来源 |
| --- | --- | --- |
| 主操作色（按钮/选中态） | `#1D1D1D` 近黑 | branding `colors.accent`（页面上一切 CTA 实为黑色胶囊，蓝几乎不可见） |
| 品牌蓝（辅助强调/链接/轨迹） | `#2563EB` | branding `colors.primary`（本页仅出现于 app 截图内） |
| 页面底色 | `#F5F5F5` → 暖调 `#F6F5F2` | branding `colors.background`（截图因奶油/蜜桃渐变面板观感偏暖，推断取 `#F6F5F2`） |
| 卡片底 | `#FFFFFF` | 截图观察（支持服务卡、规格表区） |
| 主文字 | `#1D1D1D` | branding `colors.textPrimary` |
| 次要文字/说明 | `#6B7280` | branding `colors.link`（页面说明文字同色系） |
| 次级按钮底 | `#DFDFDF`，文字 `#1D1D1D` | branding `components.buttonSecondary` |
| 告警红（地图红点/碰撞倒计时环） | ≈`#D24536` | 截图观察（推断，为品牌红橙的降饱和近似） |
| 成功绿（"Well done" 横幅） | ≈`#3E7C4F` | 截图观察（推断，低饱和森林绿） |
| 深灰数据卡底 | ≈`#3A3A3A` | 截图观察（Battery/Personal records 卡） |
| 分隔线 | ≈`#E5E3DE` | 截图观察（规格表 hairline，推断暖灰） |
| 页脚/全幅深色带 | `#1D1D1D` | 截图观察 |

### Typography

- 字族：`SuisseIntl`（商业字体，**不可直接引入**）；等价免费替代：`Inter` / 系统黑体栈。中文场景沿用 `PingFang SC / Microsoft YaHei`，西文数字优先 Inter/Helvetica。
- 展示级标题（H1）：极大字号（桌面 64–100px，branding 采到 100px）、字重 400–500、行高 1.05、字距 -0.02em。
- 区块模式：小号 overline 眉题（12px，灰）+ 特大标题，如 "Subsidies / How much will you save?"。
- 正文 14–16px；说明文字 12px 灰 `#6B7280`；大数字展示（速度/功率/里程）用超大细体数字 + 小单位后缀。

### Spacing And Layout

- 间距基础单元 6px（branding `spacing.baseUnit`）；区块节奏极大（段落间 96–160px，截图观察）。
- 内容最大宽度 ≈1280px 居中；特性区为两栏网格（视觉物 + 底部小标题/说明），间距 24–32px。
- 圆角：输入框 0px（锐利）、次级按钮 0px、主按钮 9999px（全胶囊）、白卡片 ≈12px、手机 mockup ≈40px。阴影几乎不用（shadow: none），层级靠底色差。
- 页面骨架：细通知条 → 极简导航（左 wordmark / 中少量链接 / 右图标+黑胶囊 CTA）→ 全幅 hero → 两栏特性网格 → 全幅摄影/渐变章节页 → 规格对比表（hairline 分隔）→ 黑色页脚。

## Components

- **主按钮**：黑底白字胶囊（radius 9999px），无阴影，hover 略透明。
- **次级按钮**：`#DFDFDF` 平面方形（radius 0），深灰字。
- **输入框**：透明底、无边框（聚焦时才出现下划线/细框），radius 0。
- **白卡片**：`#FFFFFF` 底、radius ≈12px、无边框无阴影，内含 2×2 快捷操作格（细线图标 + 短语）。
- **深灰数据卡**：`#3A3A3A` 底白字，超大数字（47,4 km / 175 W），小灰标签。
- **地图面板**：浅米灰底图（`#E8E6E1` 系）、深色圆点聚合 pin、左上叠白色圆角信息卡 + 黑胶囊按钮。
- **规格表**：两列对比，行间 hairline `#E5E3DE`，小字灰，✓ 标记。
- **徽章/chip**：小圆点 + 文字胶囊（如 `#Portugal`），状态环（碰撞倒计时橙红环）。

## Page Patterns

- 章节标题 = overline 眉题 + 特大标题，左对齐或居中成对出现。
- 特性网格：一张视觉物（截图/地图/手机）配下方 12px 灰说明，两栏交替。
- 全幅「呼吸段落」：纯底色大留白 + 一段 15px 正文，用于章节转场。
- 响应式：两栏网格收合为单栏；展示标题字号随视口收缩。

## Content Style

- CTA 极短动词短语（"Book a test ride" / "Check now"）；标题口号化（"Level up your ride"）。
- 说明文字 1–3 句、事实性、无感叹号；密度低。

## Agent Build Instructions（BikeMS 适配）

目标栈：Vue 3 + Element Plus（全量引入）+ ECharts + 高德地图。改版分两层：

1. **全局主题层（`src/styles/global.css`）**——用 CSS 变量整体换肤：
   - `--el-color-primary: #1D1D1D`（及其 light-3/5/7/8/9、dark-2 灰阶），主按钮/选中态/菜单激活全部转黑；
   - `--el-color-danger: #D24536`、`--el-color-success: #3E7C4F`、`--el-color-info: #6B7280`（同附灰阶）；
   - `--el-text-color-primary: #1D1D1D`、`--el-text-color-secondary: #6B7280`；
   - body 底色 `#F6F5F2`，白卡片 radius 12px（`--el-card-border-radius`）、`el-button` 全局胶囊化（border-radius: 9999px）；
   - 页面标题统一 overline 眉题 + 大标题（字重 500、字距 -0.02em）模式。
2. **页面层（逐页，破坏面从小到大）**：
   - LoginView：登录卡改白卡片 + 黑胶囊登录按钮，页底奶油渐变；
   - AppHeader：通知条式顶部（白底 hairline 下边线），brand 加粗字距 -0.02em；
   - AdminView/MonitorPanel：统计卡改「深灰大数字卡」；ECharts 配色换成 黑/蓝 `#2563EB`/红 `#D24536`/绿 `#3E7C4F` 的克制色板；
   - RideView：高德底图换浅色样式（`amap://styles/whitesmoke`），控制面板改白卡片浮层 + 黑胶囊主操作，速度盘用超大细体数字；
   - 全局少边框、少阴影，层级靠底色差与留白。

## Rerun Inputs

```yaml
workflow: firecrawl-website-design-clone
source_url: https://cowboy.com/products/connect
target_stack: vue3 + element-plus + echarts + amap
output: frontend/DESIGN.md
```

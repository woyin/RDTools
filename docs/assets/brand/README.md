# RDTools 品牌资产（OSS02）

全部资产为本项目原创矢量图（MIT 许可，随仓库分发），未使用第三方模板图标或字体文件。

## 文件

| 文件 | 用途 | 建议最小尺寸 |
|---|---|---|
| `rdtools-mark.svg` | 方形图标（自带深色圆角底板，浅/深背景通用），favicon 同源 | 16 px |
| `rdtools-mark-mono.svg` | 单色标记（深色墨迹），用于单色印刷/水印；深底请反白 | 24 px |
| `rdtools-logo-horizontal.svg` | 横版字标，浅色背景 | 140 px 宽 |
| `rdtools-logo-horizontal-dark.svg` | 横版字标，深色背景 | 140 px 宽 |
| `rdtools-architecture.svg` | 架构图，内嵌 `prefers-color-scheme` 明暗自适应 | 900 px 宽 |

`frontend/public/favicon.svg` 与 `rdtools-mark.svg` 内容一致；`frontend/src/components/BrandMark.tsx` 为同一标记的内联 React 版本（UI 使用）。

## 设计说明

- 标记：深靛蓝圆角底板（#111C3A → #1E3A8A），几何「R」白色笔画，斜腿渐变青（#38BDF8 → #22D3EE）并以琥珀色菱形节点（#FBBF24）收尾——节点象征工作项/追溯图中的可追踪实体。
- 字标：标记 + 无衬线「RDTools」+ 副标 `AI4CODING R&D PLATFORM`；文字使用系统无衬线回退栈，不内嵌字体。
- 留白：四周至少保留标记高度的 25% 空白；不得拉伸、旋转、改色或叠加其他图形。
- 调色板：墨蓝 #0E1729 / 靛蓝 #1E3A8A / 青 #22D3EE / 天蓝 #38BDF8 / 琥珀 #FBBF24 / 浅底 #F8FAFC。
- 明暗：图标自带底板，两种主题通用；横版字标分浅底/深底两个文件；架构图在支持 `prefers-color-scheme` 的渲染器中自动切换（GitHub 等固定主题环境可直接用 `?raw=1` 或另存为深色版本，颜色变量集中在文件顶部 `:root` 块）。

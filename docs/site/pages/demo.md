## 打开演示

[进入在线演示](demo/)（站点路径 `/RDTools/demo/`，线上地址 <https://woyin.github.io/RDTools/demo/>）。

演示是前端静态产物，直接部署在文档站点的子路径下。它使用**浏览器内生成的合成数据**模拟看板、事项列表与详情、迭代等页面，不连接任何后端服务。

## 设计约束

| 约束 | 做法 |
| --- | --- |
| 无公开可写后端 | 接口调用在浏览器内以合成数据应答 |
| 一键重置 | 演示数据只存在浏览器本地存储；重置即回到初始快照 |
| 无外发 | 不加载外部脚本、字体或分析代码，页面通过 CSP 限制连接 |
| 全部合成 | 项目、事项与用户均为合成内容，不含真实数据 |

## 本地预览

演示是独立的前端入口（源码在 `frontend/demo/`），由 Pages 集成步骤构建并拼入 `/RDTools/demo/`：

```sh
cd frontend && npm ci && cd ..
cd frontend && npx vite build --config demo/vite.config.js --outDir /tmp/rdtools-demo-app --emptyOutDir && cd ..
node scripts/build-oss-site.mjs --out /tmp/rdtools-oss-site --stitch frontend/dist-demo --demo-app /tmp/rdtools-demo-app
```

若你从本地直接打开文档站产物且尚未拼入演示产物，演示入口可能暂时为空。完整拼接命令见仓库 `docs/site/README.md`。

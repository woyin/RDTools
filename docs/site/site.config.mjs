// RDTools 公开文档门户配置（OSS06 专属范围：docs/site/ 与 scripts/build-oss-site*）
// 仅收录公开仓库内已明确公开的文档；不引用 docs/plans、docs/archive、docs/ops、docs/verification。

export const repo = { owner: "woyin", name: "RDTools", branch: "master" };

export const site = {
  name: "RDTools 文档",
  base: "/RDTools/",
  lang: "zh-CN",
  description: "RDTools 开源研发项目管理平台的中文优先文档门户：快速开始、关键流程、部署、治理与安全。",
};

export const groups = [
  { id: "start", label: "开始" },
  { id: "guide", label: "使用指南" },
  { id: "deploy", label: "部署与交付" },
  { id: "org", label: "治理与安全" },
  { id: "lang", label: "English" },
];

export const pages = [
  {
    slug: "index",
    group: "start",
    title: "首页",
    description: "RDTools 开源研发项目管理平台文档门户入口：快速开始、关键流程、部署、治理、安全与在线演示。",
    hero: {
      eyebrow: "开源 · MIT 许可 · 自托管",
      title: "RDTools 文档",
      lead: "Go + React + PostgreSQL 的研发项目管理平台。一条命令在本地拉起整套服务，阅读关键流程、部署与治理说明，或直接打开浏览器内合成数据的在线演示。",
    },
    ctas: [
      { label: "快速开始", href: "docs/quickstart.html", primary: true },
      { label: "在线演示", href: "demo/" },
      { label: "项目概览", href: "docs/overview.html" },
      { label: "English", href: "docs/en.html" },
    ],
    sections: [{ file: "docs/site/pages/home.md" }],
  },
  {
    slug: "overview",
    group: "start",
    title: "项目概览",
    description: "RDTools 仓库结构、验证命令、流水线与许可证概览。",
    sections: [{ file: "README.md" }],
  },
  {
    slug: "quickstart",
    group: "start",
    title: "快速开始",
    description: "在宿主机用一条命令拉起仅绑定回环地址、带随机凭据与合成演示数据的 RDTools 体验栈。",
    sections: [{ file: "deploy/quickstart/README.md" }],
  },
  {
    slug: "demo",
    group: "start",
    title: "演示入口",
    description: "在线演示说明：浏览器内合成数据、无需后端、无外部请求。",
    sections: [{ file: "docs/site/pages/demo.md" }],
  },
  {
    slug: "flows",
    group: "guide",
    title: "关键流程",
    description: "从本地体验到事项流转、查询、编码治理与发布的端到端流程地图。",
    sections: [{ file: "docs/site/pages/flows.md" }],
  },
  {
    slug: "transition",
    group: "guide",
    title: "事项流转与看板容量",
    description: "项目如何启用流转门禁、处理 HTTP 409、恢复操作并验证配置。",
    sections: [{ file: "docs/transition-governance.md" }],
  },
  {
    slug: "rql",
    group: "guide",
    title: "RQL 查询",
    description: "RDTools Query Language 的端点、语法、字段、函数、示例与权限语义。",
    sections: [{ file: "docs/rql.md" }],
  },
  {
    slug: "coding-governance",
    group: "guide",
    title: "编码简报与治理观测",
    description: "交付证据、AI 辅助样本、组合风险、团队基线与站内提醒的配置说明。",
    sections: [{ file: "docs/coding-governance.md" }],
  },
  {
    slug: "deploy",
    group: "deploy",
    title: "部署",
    description: "生产部署制品、主机准备、部署一个提交、自动部署 webhook 与合并纪律。",
    sections: [{ file: "deploy/README.md" }],
  },
  {
    slug: "ci",
    group: "deploy",
    title: "CI 与交付流水线",
    description: "所有 GitHub Actions 工作流地图、CI 运行内容、缓存、合并与失败排查。",
    sections: [{ file: "docs/ci.md" }],
  },
  {
    slug: "governance",
    group: "org",
    title: "治理与贡献",
    description: "项目治理方式、角色、发布流程，以及贡献指南与合并纪律。",
    sections: [
      { file: "GOVERNANCE.md", anchor: "governance", heading: "项目治理" },
      { file: "CONTRIBUTING.md", anchor: "contributing", heading: "贡献指南" },
    ],
  },
  {
    slug: "security",
    group: "org",
    title: "安全",
    description: "漏洞私下上报渠道、范围，以及企业安全与运维配置说明。",
    sections: [
      { file: "SECURITY.md", anchor: "security-policy", heading: "安全策略" },
      { file: "docs/enterprise-security-ops.md", anchor: "enterprise-security", heading: "企业安全与运维配置" },
    ],
  },
  {
    slug: "roadmap",
    group: "org",
    title: "路线图与变更记录",
    description: "已落地能力、候选方向与显著变更记录。",
    sections: [
      { file: "ROADMAP.md", anchor: "roadmap", heading: "路线图" },
      { file: "CHANGELOG.md", anchor: "changelog", heading: "变更记录" },
    ],
  },
  {
    slug: "en",
    group: "lang",
    title: "English",
    lang: "en",
    description: "RDTools documentation entry point in English.",
    sections: [{ file: "README.en.md", fallback: "docs/site/pages/en.md" }],
  },
];

// 仓库相对路径 -> 站点页（含锚点）；未列出的仓库路径在站点里改写为 GitHub 链接，不打包内容。
export const repolinks = {
  "README.md": { slug: "overview" },
  "README.en.md": { slug: "en" },
  "GOVERNANCE.md": { slug: "governance", hash: "governance" },
  "CONTRIBUTING.md": { slug: "governance", hash: "contributing" },
  "SECURITY.md": { slug: "security", hash: "security-policy" },
  "ROADMAP.md": { slug: "roadmap", hash: "roadmap" },
  "CHANGELOG.md": { slug: "roadmap", hash: "changelog" },
  "deploy/README.md": { slug: "deploy" },
  "deploy/quickstart/README.md": { slug: "quickstart" },
  "docs/ci.md": { slug: "ci" },
  "docs/rql.md": { slug: "rql" },
  "docs/transition-governance.md": { slug: "transition" },
  "docs/coding-governance.md": { slug: "coding-governance" },
  "docs/enterprise-security-ops.md": { slug: "security", hash: "enterprise-security" },
};

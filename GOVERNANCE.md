# 项目治理 / Governance

本文件描述 RDTools 当前的贡献与决策方式，仅反映仓库中已有的实际做法，不构成服务级别或响应时间承诺。

## 维护者 / Maintainer

- 仓库目前由仓库所有者（GitHub 账号 `woyin`）维护，负责评审、合并与发布。
- 除所有者外，尚未设立其他正式维护者角色；本文档不虚构人员名单。

## 角色 / Roles

| 角色 | 职责 |
| --- | --- |
| 贡献者 Contributor | 提交 issue、参与讨论、提交 PR |
| 所有者 Owner | 评审、合并、发布镜像、管理仓库设置与合并守卫 |

## 决策方式 / How decisions are made

- 变更通过 PR 进入 `master`；由所有者在 `CI` 全部通过后评论 `/merge`，合并守卫执行合并（见 [docs/ci.md](docs/ci.md)）。
- 影响范围大或存在多种合理方案的改动，应先在 issue 中说明问题与权衡。
- 争议由所有者裁决；本仓库目前没有投票或选举机制。

## 发布 / Releases

- 目前仓库没有带版本号的 git tag；`master` 通过 `CI` 后由 `Container image` 工作流发布 `ghcr.io/woyin/rdtools-oss` 镜像（见 [deploy/README.md](deploy/README.md)）。
- 变更记录见 [CHANGELOG.md](CHANGELOG.md)。

## 行为准则 / Code of conduct

- 仓库目前没有独立的 Code of Conduct 文件或专门的行为举报渠道。
- 参与讨论时请保持尊重与就事论事。

## 修改治理 / Changing this document

- 对本文档的修改通过普通 PR 提交，遵循 [CONTRIBUTING.md](CONTRIBUTING.md)。

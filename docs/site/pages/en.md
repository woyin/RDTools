## RDTools

RDTools is an open-source R&D project management platform: a Go backend, a React 19 + TypeScript frontend, PostgreSQL 17 and Redis, delivered as a single container image `ghcr.io/woyin/rdtools-oss` under the MIT License.

## Start here

- **Try it locally in one command**: [Quick start (Chinese)](docs/quickstart.html) — runs `scripts/quickstart.sh`, binds to loopback only, generates random credentials outside the repository and loads synthetic demo data.
- **Online demo**: [Demo entry](demo/) — static frontend with in-browser synthetic data, no backend and no outbound requests; live at <https://woyin.github.io/RDTools/demo/>.
- **Release and image**: [v0.1.0 release](https://github.com/woyin/RDTools/releases/tag/v0.1.0) (2026-12-26); pull `ghcr.io/woyin/rdtools-oss:0.1.0` (single-platform `linux/amd64`; `arm64` requires emulation).
- **Repository overview**: [Project overview](docs/overview.html) — layout, verification commands, pipeline and license.

## Documentation map

| Topic | Page |
| --- | --- |
| Key flows end to end | [关键流程](docs/flows.html) |
| Work item transitions and WIP limits | [事项流转与看板容量](docs/transition.html) |
| RQL query language | [RQL 查询](docs/rql.html) |
| Coding briefs and delivery governance | [编码简报与治理观测](docs/coding-governance.html) |
| Deployment | [部署](docs/deploy.html) |
| CI and delivery pipeline | [CI 与交付流水线](docs/ci.html) |
| Governance and contributing | [治理与贡献](docs/governance.html) |
| Security policy and enterprise security operations | [安全](docs/security.html) |
| Roadmap and changelog | [路线图与变更记录](docs/roadmap.html) |

Most operational documents are maintained in Chinese; this page is the English entry point. Contributions in English are welcome following [CONTRIBUTING.md](https://github.com/woyin/RDTools/blob/master/CONTRIBUTING.md).

## License

MIT License, Copyright (c) 2026 woyin. See [LICENSE](https://github.com/woyin/RDTools/blob/master/LICENSE).

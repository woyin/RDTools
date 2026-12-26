# RDTools

![RDTools](docs/assets/brand/rdtools-logo-horizontal.svg)

[![CI](https://github.com/woyin/RDTools/actions/workflows/ci.yml/badge.svg)](https://github.com/woyin/RDTools/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

**A self-hosted AI4Coding R&D management platform**: a Go backend (`backend-go/`) + React 19/TypeScript frontend (`frontend/`) + PostgreSQL 17 in a single container image, runnable on your laptop or your own server. The repository ships source code and container images; it does not operate a hosted service.

中文: [README.md](README.md)

## Positioning and scope

RDTools brings R&D work items, sprints, boards, acceptance traceability and AI-assisted governance into one self-hosted platform. The AI4Coding governance area in the UI covers the specification gate, the definition-of-done (DoD) gate, AI impact diagnostics and cost/benefit observability. Until you configure a model provider, AI panels stay in their real "AI service not configured" state and no external AI service is called.

The repository contains source code, documentation, tests and pipeline definitions only: no real project data, real people's details, credentials or production environments.

## Capabilities

| Area | Available capabilities |
| --- | --- |
| Work items and planning | Work items, sprints, project boards with WIP limits, My Work, RQL search and saved filters |
| Acceptance and traceability | Acceptance criteria, evidence records, four-node traceability matrix, specification and DoD gates, transition governance |
| AI4Coding governance | Coding briefs and delivery evidence, standalone AI review, AI impact and process diagnostics, team baselines, cost and benefit (FinOps), portfolio risk overview, management assistant |
| Enterprise security and operations | OIDC single sign-on, SCIM 2.0 sync, permission matrix and audit log, organization isolation, anomaly center, system health, agent run tracing |
| Integrations and automation | MCP service (`rdtools-mcp`), GitHub integration and delivery proof, automation rules and in-app notifications, Docker sandbox execution isolation (`local` / `docker`) |
| Engineering | Sharded CI, `/merge` merge guard, pre-push guard, Dependabot, container image and Release workflows, documentation portal and public demo |

## Screenshots

All screenshots come from real pages of the local isolated quickstart stack (`rdtools-quickstart`). The data is entirely synthetic (synthetic project `DEMO`, synthetic account `demo-admin@example.test`); the recapture script idempotently adds 1 synthetic sprint and 10 synthetic work items. No page is mocked up. See [docs/assets/screenshots/README.md](docs/assets/screenshots/README.md) for how to recapture them.

| Login | My Work |
| --- | --- |
| ![Login](docs/assets/screenshots/01-login.png) | ![My Work](docs/assets/screenshots/02-my-work.png) |

| Work item pool and RQL filters | Project board |
| --- | --- |
| ![Work items](docs/assets/screenshots/03-work-items.png) | ![Project board](docs/assets/screenshots/04-board.png) |

![AI4Coding dual-gate governance](docs/assets/screenshots/05-ai-governance.png)

## Quickstart (copy and run)

Prerequisites: Docker with Compose v2, `bash`, `curl`, `jq`, `openssl`.

```sh
scripts/quickstart.sh
```

- Open <http://127.0.0.1:8080> after startup: the port is bound to loopback only (`deploy/quickstart/compose.override.yaml` maps the backend port as `127.0.0.1:${RDTOOLS_PORT}->8000`).
- The demo admin account is `demo-admin`. Its password and the database/JWT secrets are generated randomly on first start and written outside the repository to `~/.config/rdtools-quickstart/quickstart.env` (mode 600). Never commit that file.
- Idempotent synthetic data: project `DEMO` ("演示项目（合成）") plus 2 synthetic work items (one story, one bug); restarting does not duplicate them.
- All AI provider keys stay empty: no external AI or network requests are made, and AI panels show the not-configured notice.
- Readiness: the script reports ready only after `/health/readiness` returns 200.

Stop and clean up:

```sh
scripts/quickstart-stop.sh          # stop and remove only the rdtools-quickstart project's volumes and network
scripts/quickstart-stop.sh --purge  # also delete the credentials file outside the repository
```

Details and supported environment variables (`RDTOOLS_QUICKSTART_HOME`, `RDTOOLS_QUICKSTART_PORT`, `RDTOOLS_QUICKSTART_WAIT_SECONDS`) are in [deploy/quickstart/README.md](deploy/quickstart/README.md).

### Container image (GHCR)

`ghcr.io/woyin/rdtools-oss` is Public and can be pulled anonymously (single-platform `linux/amd64`, verified; `arm64` requires emulation):

```sh
docker pull ghcr.io/woyin/rdtools-oss:0.1.1        # pinned to patch release v0.1.1 (commit 807ca12)
docker pull ghcr.io/woyin/rdtools-oss:sha-807ca12   # pinned to the verified commit 807ca12
docker pull ghcr.io/woyin/rdtools-oss:0.1.0        # pinned to the first release v0.1.0 (commit ecbcc47)
docker pull ghcr.io/woyin/rdtools-oss:sha-ecbcc47   # pinned to the verified commit ecbcc47 (v0.1.0)
docker pull ghcr.io/woyin/rdtools-oss:latest        # latest verified build from the default branch
```

Available tags right now: `0.1.1`, `0.1` (latest 0.1.x, i.e. 0.1.1), `sha-807ca12`, `0.1.0`, `sha-ecbcc47`, `master` and `latest`. `v0.1.0` (2026-12-26, commit `ecbcc47`) and patch release `v0.1.1` (2026-12-26, commit `807ca12`) are both published; release notes: <https://github.com/woyin/RDTools/releases/tag/v0.1.0> and <https://github.com/woyin/RDTools/releases/tag/v0.1.1>. `v0.1.1` refreshes dependencies and hardens the CI merge gates; it contains no confirmed CVE/GHSA fixes and no API or database migration changes.

## Documentation and demo entry points

Online addresses: documentation portal <https://woyin.github.io/RDTools/> · live demo <https://woyin.github.io/RDTools/demo/> (both live, anonymous access returns 200).

### Public demo (synthetic data in the browser)

The demo is a standalone static app: it connects to no backend, needs no login, calls no real AI and makes no external network requests. Edits stay in browser `localStorage` (namespace `rdtools-demo:v1`) and can be reset with one click.

```sh
cd frontend
npm ci
DEMO_OUT=/tmp/rdtools-demo node node_modules/vite/bin/vite.js build --config demo/vite.config.js
DEMO_OUT=/tmp/rdtools-demo node node_modules/vite/bin/vite.js preview --config demo/vite.config.js --port 4174
# open http://localhost:4174/RDTools/demo/ in a browser
```

Demo scope and its acceptance script are in [frontend/demo/README.md](frontend/demo/README.md).

### Documentation portal

Complete stitching identical to `.github/workflows/pages.yml` (documentation portal + demo), previewed locally:

```sh
cd frontend
npm ci
DEMO_OUT=/tmp/rdtools-demo-app node node_modules/vite/bin/vite.js build --config demo/vite.config.js
cd ..
node scripts/build-oss-site.mjs --out /tmp/rdtools-oss-site --stitch /tmp/rdtools-pages/dist-demo --demo-app /tmp/rdtools-demo-app
mkdir -p /tmp/rdtools-preview && ln -sfn /tmp/rdtools-pages/dist-demo /tmp/rdtools-preview/RDTools
cd /tmp/rdtools-preview && python3 -m http.server 8099
# open http://127.0.0.1:8099/RDTools/ (docs) and http://127.0.0.1:8099/RDTools/demo/ (demo) in a browser
```

To preview the documentation portal alone, run `node scripts/build-oss-site.mjs --out /tmp/rdtools-site`; that output has no `demo/`, so the demo link returns 404. Stitching and deployment layout are in [docs/site/README.md](docs/site/README.md).

`.github/workflows/pages.yml` publishes the documentation portal and public demo to GitHub Pages, and both are live (anonymous access returns 200): documentation portal <https://woyin.github.io/RDTools/>, public demo <https://woyin.github.io/RDTools/demo/>. Documentation pages live at `/RDTools/docs/<slug>.html` (`overview`, `quickstart`, `demo`, `flows`, `transition`, `rql`, `coding-governance`, `deploy`, `ci`, `governance`, `security`, `roadmap`, `en`), and the in-site search index is `/RDTools/search-index.json`. Every push to `master` rebuilds them; portal source and stitching instructions are in [docs/site/README.md](docs/site/README.md).

## Architecture

![RDTools architecture](docs/assets/brand/rdtools-architecture.svg)

A single image (root `Dockerfile`) builds four binaries: `rdtools-server`, `rdtools-migrate`, `rdtools-admin` and `rdtools-mcp`. The root `compose.yaml` defines these services:

| Service | Role |
| --- | --- |
| `postgres` | PostgreSQL 17 (`pgvector/pgvector:pg17`) with a persistent data volume |
| `redis` | Event and queue cache (`redis:7-alpine`) |
| `migrate` | One-shot migration running `rdtools-migrate up --target head` |
| `backend` | API service (`rdtools-server api`), publishes `8080:8000` by default |
| `worker` | Background job execution (`rdtools-server worker`) |
| `scheduler` | Scheduled runs (`rdtools-server scheduler`) |
| `mcp` | MCP service (`rdtools-mcp --transport http`, port 8081 inside the container, not published by compose) |

## Configuration boundaries

| Setting | Default | Boundary and notes |
| --- | --- | --- |
| `JWT_SECRET` (or `RDTOOLS_AUTH__JWT_SECRET`), `POSTGRES_PASSWORD` | No default; compose fails when missing | Generate your own at deploy time (e.g. `openssl rand -hex 32`); never commit them |
| `RDTOOLS_PORT` | `8080`; compose maps `0.0.0.0:8080→8000` | You own the public listen address and TLS reverse proxy; the quickstart script switches it to `127.0.0.1` loopback |
| `RDTOOLS_AUTH__ALLOW_REGISTRATION` | `false` (fixed in compose) | Self-registration is off by default; create the first admin with `rdtools-admin create-admin` (see [deploy/README.md](deploy/README.md)) |
| `RDTOOLS_AI__OPENAI__*` / `RDTOOLS_AI__ANTHROPIC__*` / `RDTOOLS_AI__GOOGLE__*` keys | Empty | Empty means no external AI calls; once set, real external requests and costs occur |
| `RDTOOLS_AI__PRICING` | Unset | Unknown models stay unknown instead of costing 0; budget rejection codes and format are in [docs/enterprise-security-ops.md](docs/enterprise-security-ops.md) |
| OIDC / SCIM environment variables | Off unless configured | Settings, migration order and rollback guards are in [docs/enterprise-security-ops.md](docs/enterprise-security-ops.md) |
| `RDTOOLS_CONFIG__DOTENV_PATH` | Unset | A local `.env` is read only when explicitly set; refused in `production` |
| `DEPLOY_WEBHOOK_URL`, `DEPLOY_WEBHOOK_SECRET`, `PRODUCTION_URL` | Unset | CD only confirms the image is published and skips deployment; set these to call your webhook |
| `RDTOOLS_FEATURES__<NAME>` | All `false` | Optional modules are off by default; set `true` to enable; non-boolean values fail at startup |

Optional module switch names (`backend-go/internal/config/features.go`): `INSIGHTS`, `REPOS`, `TRACEABILITY`, `GANTT`, `LEAN_KANBAN`, `AI_AGENT`, `AI_SDLC`, `FIVE_WHYS`, `VALUE_MAP`, `PM_ASSESSMENT`, `PROCESSES`, `DEFECT_ANALYSIS`, `CUSTOM_DASHBOARD`, `METRICS`.

## Verify

```sh
cd backend-go && go build ./... && go vet ./... && go run ./cmd/codecheck && go test -count=1 ./...
cd frontend && npm run generate:api-types && git diff --exit-code src/api/generated/schema.d.ts && npm run typecheck && npm run lint && npm test && npm run build
```

`go test ./...` needs `RDTOOLS_TEST_DATABASE_URL` and `RDTOOLS_TEST_REDIS_URL`. Without them the ordinary tests fail and name the missing variables; `go test -short ./...` is the static-only run.

Repository guards and documentation-site tests:

```sh
node --test .github/scripts/*.test.mjs scripts/build-oss-site.test.mjs
```

## Project status and boundaries

- **Versions and releases**: `v0.1.0` (2026-12-26, commit `ecbcc47`, [GitHub Release](https://github.com/woyin/RDTools/releases/tag/v0.1.0)) is the first release; patch release `v0.1.1` (2026-12-26, commit `807ca12`, [GitHub Release](https://github.com/woyin/RDTools/releases/tag/v0.1.1)) refreshes frontend, backend and base-image dependencies and hardens the CI merge gates, and is not claimed to fix any specific vulnerability; [CHANGELOG.md](CHANGELOG.md) records both releases. Future `vX.Y.Z` tags trigger the version image and Release workflows, provided the tagged commit has already passed `CI` on the default branch (see [docs/ci.md](docs/ci.md)).
- **Container image**: workflows always publish to `ghcr.io/woyin/rdtools-oss`; the package is now Public and anonymous pulls work (see "Container image (GHCR)" above). Available tags right now: `0.1.1`, `0.1`, `sha-807ca12`, `0.1.0`, `sha-ecbcc47`, `master` and `latest`; images are published for `linux/amd64` only. A package first published from a personal account starts private and does not inherit repository visibility; anonymous pulls only work after the owner switches it to Public (see [deploy/README.md](deploy/README.md)).
- **Deployment**: the repository contains no real production environment, credentials or data; automatic deployment runs only after you configure your own webhook.
- **Pages**: GitHub Pages is enabled; the documentation portal <https://woyin.github.io/RDTools/> and demo <https://woyin.github.io/RDTools/demo/> are live (anonymous 200).
- **Data**: tests, screenshots and demo data in this repository are all synthetic.

## Delivery pipeline

Every pull request runs `CI`: Go build/vet and static gates, five PostgreSQL-backed Go test shards, frontend gates and tests, Docker sandbox integration tests, the delivery image booted with the root `compose.yaml`, and three browser E2E shards. Only after `CI` passes on a push to the default branch is the image published; version tags and Releases are covered in [docs/ci.md](docs/ci.md). The `master` ruleset `protect-master` (id `30555567`, active, scoped to `refs/heads/master` only, `bypass_actors=[]`) requires the `CI required` and `Dependency review required` checks and forbids deletion and force pushes. The repository owner comments `/merge` on a pull request to trigger the merge guard, and `.githooks/pre-push` can refuse local pushes containing commits without a successful `CI` run (`git config core.hooksPath .githooks`). Every workflow is mapped in [docs/ci.md](docs/ci.md); production rollout and rollback are in [deploy/README.md](deploy/README.md).

## Documentation index

| Document | Content |
| --- | --- |
| [docs/ci.md](docs/ci.md) | Workflow map, CI jobs, caches, merging and failure triage |
| [docs/rql.md](docs/rql.md) | RQL query language grammar and endpoints |
| [docs/transition-governance.md](docs/transition-governance.md) | Work item transitions, specification gate and board WIP capacity |
| [docs/coding-governance.md](docs/coding-governance.md) | Coding briefs, delivery evidence, AI impact diagnostics and governance observability |
| [docs/enterprise-security-ops.md](docs/enterprise-security-ops.md) | Migration order, OIDC/SCIM, AI pricing and local .env settings |
| [deploy/README.md](deploy/README.md) | Production deployment, version releases and auto-deploy configuration |
| [deploy/quickstart/README.md](deploy/quickstart/README.md) | One-command local quickstart |
| [docs/site/README.md](docs/site/README.md) | Documentation portal build and Pages stitching |
| [frontend/demo/README.md](frontend/demo/README.md) | Public demo scope, build and acceptance |
| [docs/assets/brand/README.md](docs/assets/brand/README.md) | Brand asset guidelines and palette |
| [docs/assets/screenshots/README.md](docs/assets/screenshots/README.md) | Screenshot list and recapture method |
| [ROADMAP.md](ROADMAP.md) / [CHANGELOG.md](CHANGELOG.md) | Landed and candidate directions / change log |

## Contributing and community

- Contribution flow, commit and PR conventions are in [CONTRIBUTING.md](CONTRIBUTING.md); use [.github/ISSUE_TEMPLATE/](.github/ISSUE_TEMPLATE/) and [.github/PULL_REQUEST_TEMPLATE.md](.github/PULL_REQUEST_TEMPLATE.md).
- Governance and the current maintainer situation are in [GOVERNANCE.md](GOVERNANCE.md) (currently maintained by repository owner `woyin`; there is no standalone Code of Conduct file yet).
- Report security issues privately as described in [SECURITY.md](SECURITY.md): never disclose vulnerability details in a public issue, pull request or commit. GitHub private vulnerability reporting is enabled and can be used directly; see [SECURITY.md](SECURITY.md) for details.
- Set your Git author email to a GitHub noreply address (such as `ID+woyin@users.noreply.github.com`) and never commit real data, secrets, personal emails or absolute local paths.
- See [ROADMAP.md](ROADMAP.md) and [CHANGELOG.md](CHANGELOG.md) for directions and changes.

## License

RDTools is released under the [MIT License](LICENSE). Copyright (c) 2026 woyin. Third-party dependencies remain under their own licenses; the dependency lists are `backend-go/go.mod` and `frontend/package.json`.

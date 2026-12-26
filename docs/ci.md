# Continuous integration and delivery

All workflows live in `.github/workflows/`. This page is the map for reading a run;
`deploy/README.md` covers the production deployment itself.

## Workflows

| Workflow | Runs | Purpose |
|---|---|---|
| `CI` | every pull request, every push to `master`, by hand (`workflow_dispatch` on any ref) | build, vet, static gates, tests with real PostgreSQL and Redis, Docker sandbox integration, browser E2E |
| `Container image` | after a green `CI` of a push to `master`, on semantic version tags (`vX.Y.Z`), by hand | build the image, boot it with the root `compose.yaml`, publish to `ghcr.io/woyin/rdtools-oss`; a tag publishes only a commit `CI` already verified on `master` |
| `Release` | on semantic version tags (`vX.Y.Z`), or by hand with a tag input | create the GitHub Release and its generated notes for a commit `CI` already verified on `master`; never builds an image or deploys |
| `CD` | called by `Container image` after publication for green default-branch CI, or by hand | verify the image tag for the supplied commit, call the deploy webhook, check readiness |
| `Pages` | push to `master` of the public repository, or by hand on `master` | build the documentation portal and synthetic-data demo, check the artifact allowlist, deploy to GitHub Pages at `/RDTools/` and `/RDTools/demo/`; never a pull request, tag or other repository |
| `Merge when green` | `/merge` comment by the owner | merge a pull request only after every check passed |
| Dependabot | weekly | pull requests for GitHub Actions, npm, Go modules and Docker base images |

## What CI runs

| Job | What it proves |
|---|---|
| Detect changed areas | which jobs a pull request can skip |
| Go build, vet and static gates | the code passes `go vet`, `cmd/codecheck`, the route contract; builds the race-instrumented test binaries for the shared cache |
| Go tests (api-1, api-2, data, store, rest) | every package against PostgreSQL and Redis, with `-race` |
| Frontend gates | generated API types are current, typecheck, lint, production build |
| Frontend tests (1/2, 2/2) | Vitest runs the entire suite in two parallel shards alongside the frontend gates |
| Docker sandbox integration | the real Docker sandbox tests (`-tags sandboxdocker`, so the Go shards never compile them) run against the offline stub image: local unix Docker socket, synthetic temp repository, no database, no secrets, `--network none` inside the container, nothing published |
| Browser E2E (1/3, 2/3, 3/3) | the complete Playwright suite against a real backend, split by measured duration; the job sets `E2E_OIDC_IDP=1` and guarantees `psql` before starting, then shard 1 asserts the pilot spec ran without skips (see below) |
| Delivery image | the image builds, has no Python, boots as a stack (pull requests and manual runs only; never on a push) |
| Workflow build provenance guard | every `docker/build-push-action` step sets `provenance: false`, `DOCKER_BUILD_SUMMARY=false`, `DOCKER_BUILD_RECORD_UPLOAD=false` and `BUILDX_NO_DEFAULT_ATTESTATIONS=true`, so no build record, summary or provenance attestation can embed the GitHub event payload |

### Documentation site and demo on GitHub Pages

`pages.yml` publishes only from the public repository `woyin/RDTools` on its
default branch: both jobs require `github.repository == 'woyin/RDTools'`,
`github.event.repository.private == false`, `github.ref == 'refs/heads/master'`
and `github.event_name != 'pull_request'`, so a pull request, tag, fork or the
private repository can never reach the upload or deploy. The build job holds
`contents: read` only; the deploy job alone holds `pages: write` and
`id-token: write` in the `github-pages` environment, and deployments never
cancel each other. `node --test .github/scripts/workflow-pages.test.mjs` runs
before the build and enforces these boundaries.

The demo is built to a temporary directory with `DEMO_OUT`, then
`scripts/build-oss-site.mjs --stitch` assembles the portal and demo under one
tree; `.github/scripts/pages-site-whitelist.mjs` must pass before
`actions/upload-pages-artifact` uploads it. The published site loads no
external data and the demo runs on synthetic localStorage data only.

`frontend/dist-demo/` is generated output and never committed: the demo build
writes a `*` `.gitignore` into it, `frontend/.gitignore` lists `dist-demo`,
and `frontend/eslint.config.js` ignores it in `globalIgnores`, so a local Pages
build never changes `git status` or breaks `npm run lint`. The demo source in
`frontend/demo/` stays linted.

### Image namespace and public pull requests

All executable publishing, compose and deployment defaults target
`ghcr.io/woyin/rdtools-oss`, a package dedicated to this public repository. The
workflows never derive the image name from `github.repository` and never write
to the package of the private repository. `ci.yml` runs pull requests with
`permissions: contents: read`, uses no secrets and never pushes; the merge guard
requires an owner comment; and `container-images.yml` publishes only for a green
`CI` of a push to the default branch of this repository, so an untrusted pull
request can neither write a package nor reach `CD`. `.github/scripts/workflow-image-namespace.test.mjs`
enforces this in CI.

### Version tags, release notes and package visibility

A semantic version tag (`vX.Y.Z`, optional `-prerelease`) is the release marker. Two independent workflows react to it and neither deploys:

- `Container image` publishes the version image tags (`X.Y.Z`, `X.Y`, `sha-<7>`) to `ghcr.io/woyin/rdtools-oss` only after proving the tagged commit is reachable from the default branch and already passed `CI` as a push to it; the build inspection and compose acceptance journey run first.
- `Release` creates the GitHub Release with `gh release create --generate-notes`, categorized by `.github/release.yml`, under the same proof. It never checks out tag content, holds only `contents: write` plus `actions: read` to read the CI runs, and never calls `CD`.

Both paths are idempotent: re-running the same tag rebuilds the same image tags, and an existing release is left unchanged instead of failing. No tag build reaches production: the `deploy` job of `Container image` and `cd.yml` require a `workflow_run` of a default-branch push, so a tag or a manual run never calls the deploy webhook. `.github/scripts/workflow-image-namespace.test.mjs` enforces the tag gate, the release permissions and the idempotent release step.

GHCR package visibility does not inherit the repository's: a package first published from a personal account starts private. The owner changes `ghcr.io/woyin/rdtools-oss` to public once in the package settings; until then anonymous pulls fail and hosts authenticate with a `read:packages` token (see `deploy/README.md`).

### Image builds and personal data

`docker/build-push-action` v7 generates provenance by default and, when the build
summary is available, exports and uploads a `.dockerbuild` build record. Both carry
`buildDefinition.internalParameters.github_event_payload`, which includes commit
author names and email addresses. Every build step therefore sets
`provenance: false` and disables the summary and the build record upload;
`GIT_COMMIT` build args and image tags remain for traceability.
`.github/scripts/workflow-build-provenance.test.mjs` enforces this in CI.

### Browser E2E prerequisites and the no-skip assertion

The pilot spec `frontend/e2e/pilot-p06-p07.spec.ts` needs two fixtures: the
loopback OIDC IdP (`E2E_OIDC_IDP=1`) and a way to seed its local account
(`psql` on `PATH` or `E2E_PG_CONTAINER`). In CI a missing prerequisite is a
failure, not a skip: `requireFixture()` throws when `CI` is set, while a local
run without `CI` still skips. The `e2e` job asserts both up front and shard 1
parses the Playwright JSON report to require exactly three pilot tests whose
last result is `passed` and none `skipped`; the list/json/html reporters and
the `frontend/playwright-report/` diagnostic artifact feed that check.

Keep the `psql` probe independent of the `synchronous_commit` server setting:
`synchronous_commit` is a server GUC that pgx accepts but libpq/psql rejects in
a URI query (`invalid URI query parameter: "synchronous_commit"`). Strip it or
pass it as an option instead of embedding it in the connection URI:

```bash
psql "${E2E_DATABASE_URL%%&*}" -v ON_ERROR_STOP=1 -tAc 'select 1'
# or keep the setting without putting it in the URI:
url="${E2E_DATABASE_URL%%&*}"
PGOPTIONS='-c synchronous_commit=off' psql "$url" -v ON_ERROR_STOP=1 -tAc 'select 1'
```

The `sandbox-docker` job is self-contained and needs no credentials; replay it
locally with the same commands:

```bash
docker pull node:22-bookworm-slim
docker build --network=none -t rdtools-sandbox-stub:local deploy/sandbox
cd backend-go && SANDBOX_TEST_IMAGE=rdtools-sandbox-stub:local \
  go test -tags sandboxdocker -count=1 -v ./internal/execution
go vet -tags sandboxdocker ./internal/execution
```

### Running CI on a private branch

A private repository has no branch protection, so verify a branch by hand
without touching `master` or publishing anything. Push only the commit you want
to test, dispatch `ci.yml` against that branch, and watch the single run:

```bash
branch="pilot-ci-$(git rev-parse --short HEAD)"
git push origin "HEAD:refs/heads/$branch"
gh workflow run ci.yml --repo woyin/RDTools --ref "$branch"
run_id="$(gh run list --repo woyin/RDTools --branch "$branch" --limit 1 --json databaseId --jq '.[0].databaseId')"
gh run watch "$run_id" --repo woyin/RDTools --exit-status
gh run view "$run_id" --repo woyin/RDTools --json headSha,headBranch,event,conclusion
```

Why a non-default branch cannot publish: `ci.yml` declares `permissions:
contents: read`, references no `secrets.`, and its `image` job builds with
`load: true` and never pushes; `container-images.yml` reaches `workflow_run`
only for `branches: [main, master]`, and its build and deploy jobs additionally
require `github.event.workflow_run.event == 'push'`,
`head_repository.full_name == github.repository` and
`head_branch == github.event.repository.default_branch`, so a pull request
(including a fork or a branch named like the default branch) cannot publish or
deploy; it otherwise runs on semantic version tags (which must name a commit
`CI` already verified on the default branch) or manual dispatch; `cd.yml` runs
only by manual dispatch or `workflow_call`. Keep the branch until the run is read, then
delete it if it is no longer needed.

For a PR adding or modifying at most 20 standalone `frontend/src/__tests__/**/*.test.*` files only, one Vitest job runs those files. Type checking, linting, API verification and the frontend build still run. The image and browser jobs skip this case. Renames, deletions, helpers and mixed source changes keep the normal matrix. A mismatch with the event's base or head SHA triggers all checks. Run `node .github/scripts/test-impact.mjs` from the repository root with Bash and jq to replay the classifier offline.

PRs limited to `README.md` and Markdown under `docs/` run only change detection. Both sides of renames count. Incomplete file lists trigger the full suite.

On a pull request that changes only `frontend/` (outside `frontend/e2e/`) the Go jobs are
skipped; one that changes only `backend-go/` (outside `internal/api/openapi.json`) skips the
frontend gates. A push to `master` always runs everything, except for documentation-only
changes, which skip the whole workflow.

## Caches

| Cache | Key | A miss means |
|---|---|---|
| `node_modules` | lock file and Node version | `npm ci` |
| Chromium | lock file | a browser download |
| Go modules and build artifacts | OS, architecture, Go toolchain, dependency files and UTC week | restore a compatible earlier cache, then populate missing entries in the static job |
| TypeScript and ESLint | OS, architecture, Node, package/config files and source content | restore the previous compatible snapshot and recheck changed files |

`Warm build caches` runs Mondays at 00:17 UTC or by manual dispatch. It prepares Go modules, normal and race builds, frontend dependencies, Chromium and incremental checks. It has no deployment trigger. Hosted VMs are ephemeral. Cache availability depends on GitHub retention and branch visibility. Shards restore the Go cache read-only. The static job always builds the current source, including on an exact hit.

For a three-trial hosted comparison, enable `benchmark` on the manual run and inspect the job summary. Locally, install frontend dependencies and download Go modules first, then run `node .github/scripts/bench-incremental.mjs` from the repository root. Each invocation copies the source into a temporary directory and measures fresh compiler caches, an unchanged rerun, then edits to the RQL lexer and API error helper. Durations in milliseconds exclude runner startup, dependency installation, cache transfer, tests and deployment.

## Merging

GitHub Free cannot protect a branch in a private repository. Comment `/merge` on a pull
request; the guard waits for every check of its head commit, merges with rebase, deletes the
branch, and reports on the pull request. With the default token it also starts and awaits
`CI`, `Container image` and `CD` for the merge commit, because GitHub starts no follow-up
workflow from a run that the default token dispatched. A `MERGE_TOKEN` secret (personal
access token) restores the automatic chain.

Before pushing to `master` from a local clone, `.githooks/pre-push` refuses commits without
a successful `CI` run; `git config core.hooksPath .githooks` enables it.

## Reading a failure

| Symptom | Look at |
|---|---|
| A Go test job failed | the step prints every failed test with its output; `go-tests-<shard>` holds the JSON events |
| `Docker sandbox integration` failed | the stub image build or `go test -tags sandboxdocker ./internal/execution`; the container runs `--network none` and asserts no `docker.sock`/`--privileged`/`--cap-add`/`--mount` |
| A browser shard failed | the `browser-diagnostics-<shard>` artifact (trace, screenshot, report) |
| Browser shard fails at the `psql` probe | `invalid URI query parameter: "synchronous_commit"` means the probe passed a server GUC in the URI; strip it or use `PGOPTIONS` as above |
| `Assert the pilot OIDC/psql spec ran without skips` failed | read its printed problems: wrong test count, a non-`passed` last result, or a skipped test means a fixture prerequisite was missing, not that the suite passed |
| `Container image` skipped | the `CI` run of that commit did not succeed |
| `Container image` or `Release` failed at the tag gate | the tagged commit has no successful `CI` push run on the default branch, or the tag is not `vX.Y.Z` |
| `CD` failed while waiting | the `sha-<commit>` tag is missing; read the `Container image` run of the same commit |
| `/merge` did nothing | the comment must be exactly `/merge`, by the repository owner, on an open pull request |

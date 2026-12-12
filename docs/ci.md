# Continuous integration and delivery

All workflows live in `.github/workflows/`. This page is the map for reading a run;
`deploy/README.md` covers the production deployment itself.

## Workflows

| Workflow | Runs | Purpose |
|---|---|---|
| `CI` | every pull request, every push to `master` | build, vet, static gates, tests with real PostgreSQL and Redis, browser E2E |
| `Container image` | after a green `CI` on `master`, on `v*` tags, by hand | build the image, boot it with the root `compose.yaml`, publish to GHCR |
| `CD` | after `CI` on `master`, by hand | wait for the image of that commit, call the deploy webhook, check readiness |
| `Merge when green` | `/merge` comment by the owner | merge a pull request only after every check passed |
| Dependabot | weekly | pull requests for GitHub Actions and npm dependencies |

## What CI runs

| Job | What it proves |
|---|---|
| Detect changed areas | which jobs a pull request can skip |
| Go build, vet and static gates | the code passes `go vet`, `cmd/codecheck`, the route contract; builds the race-instrumented test binaries for the shared cache |
| Go tests (api-1, api-2, data, store, rest) | every package against PostgreSQL and Redis, with `-race` |
| Frontend gates | generated API types are current, typecheck, lint, unit tests, production build |
| Browser E2E (1/3, 2/3, 3/3) | the complete Playwright suite against a real backend, split by measured duration |
| Delivery image | the image builds, has no Python, boots as a stack (pull requests only) |

On a pull request that changes only `frontend/` (outside `frontend/e2e/`) the Go jobs are
skipped; one that changes only `backend-go/` (outside `internal/api/openapi.json`) skips the
frontend gates. A push to `master` always runs everything, except for documentation-only
changes, which skip the whole workflow.

## Caches

| Cache | Key | A miss means |
|---|---|---|
| `node_modules` | lock file and Node version | `npm ci` |
| Chromium | lock file | a browser download |
| Go build cache | `go.mod`, `go.sum`, calendar week | the static job rebuilds the test binaries; the other jobs fall back to an older week |

The Go cache changes key whenever `go.mod` changes, so the first run after a dependency
upgrade is cold: about 3m20s and 26 job minutes, against about 2m10s and 16 job minutes
when warm. A single slow hosted runner can add several minutes to any run.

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
| A browser shard failed | the `browser-diagnostics-<shard>` artifact (trace, screenshot, report) |
| `Container image` skipped | the `CI` run of that commit did not succeed |
| `CD` failed while waiting | the `sha-<commit>` tag is missing; read the `Container image` run of the same commit |
| `/merge` did nothing | the comment must be exactly `/merge`, by the repository owner, on an open pull request |

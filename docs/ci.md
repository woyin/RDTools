# Continuous integration and delivery

All workflows live in `.github/workflows/`. This page is the map for reading a run;
`deploy/README.md` covers the production deployment itself.

## Workflows

| Workflow | Runs | Purpose |
|---|---|---|
| `CI` | every pull request, every push to `master`, by hand (`workflow_dispatch` on any ref) | build, vet, static gates, tests with real PostgreSQL and Redis, Docker sandbox integration, browser E2E |
| `Container image` | after a green `CI` of a push to `master`, on semantic version tags (`vX.Y.Z`), by hand | build the `linux/amd64` and `linux/arm64` image from one cross-compiled Dockerfile, inspect both runtimes, boot the stack with the root `compose.yaml` and run the acceptance journey with the injected application version, publish the multi-architecture index to `ghcr.io/woyin/rdtools-oss`, then verify the manifest, write one SPDX SBOM per platform and sign and attest every digest without a stored key; a tag publishes only a commit `CI` already verified on `master` |
| `Release` | on semantic version tags (`vX.Y.Z`), or by hand with a tag input | create the GitHub Release with the notes extracted from the versioned `CHANGELOG.md` at the tagged commit (validated by `.github/scripts/release-notes.mjs`, never generated notes) for a commit `CI` already verified on `master`; never builds an image or deploys |
| `CD` | called by `Container image` after publication for green default-branch CI, or by hand | verify the image for the supplied commit, require `linux/amd64` and `linux/arm64` in its published manifest, call the deploy webhook, then check production readiness, that `/health/version` reports the requested commit and that `/health` reports an application version |
| `Pages` | push to `master` of the public repository, or by hand on `master` | build the documentation portal and synthetic-data demo, check the artifact allowlist, deploy to GitHub Pages at `/RDTools/` and `/RDTools/demo/`; never a pull request, tag or other repository |
| `Dependency review` | every pull request, every push to `master`, by hand | review dependency changes of public pull requests (`Review dependency changes`), guard the Dependabot configuration and review boundary (`Dependency configuration guard`), and report the aggregate `Dependency review required`; no path filter, read-only, no secrets |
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
| `CI required` | the single stable aggregate context (see below); `.github/scripts/required-check.mjs ci` fails it unless every job the change detection required ran and succeeded |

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
- `Release` creates the GitHub Release from the versioned `CHANGELOG.md` under the same proof: the notes of the tagged version are extracted and validated by `.github/scripts/release-notes.mjs` (missing, duplicate, placeholder, empty or date-mismatched sections fail before any write) and passed with `gh release create --notes-file`; `.github/release.yml` still categorizes the changelog configuration. It never checks out tag content, holds only `contents: write` plus `actions: read` to read the CI runs, and never calls `CD`.

Both paths are idempotent: re-running the same tag rebuilds the same image tags, and an existing release is left unchanged instead of failing. No tag build reaches production: the `deploy` job of `Container image` and `cd.yml` require a `workflow_run` of a default-branch push, so a tag or a manual run never calls the deploy webhook. `.github/scripts/workflow-image-namespace.test.mjs` enforces the tag gate, the release permissions and the idempotent release step.

GHCR package visibility does not inherit the repository's: a package first published from a personal account starts private. The owner changes `ghcr.io/woyin/rdtools-oss` to public once in the package settings; until then anonymous pulls fail and hosts authenticate with a `read:packages` token (see `deploy/README.md`).

### Application version, contract version and build commit

Three version surfaces stay separate:

| Surface | Source | On a tag | Everywhere else |
|---|---|---|---|
| Release version | the semantic version tag `vX.Y.Z` and the image tags | `X.Y.Z` | none |
| Application version (`/health` `version`, `/version.json` `version`, `RDTOOLS_APP__VERSION`) | `APP_VERSION` build arg derived from the tag; the compiled default is the neutral `0.0.0-dev` | `X.Y.Z` | `0.0.0-dev` |
| API contract version (`openapi.json` `info.version`) | the committed OpenAPI document | unchanged by the tag | unchanged |
| Build commit (`/health/version` and `/version.json` `commit`, `RDTOOLS_BUILD_COMMIT`) | the verified commit SHA | the tagged commit | the built commit |

`Container image` derives the application version once (`steps.appver`): a semantic version tag maps to its version without the `v`, and every other build gets `0.0.0-dev` and never borrows a release number. The value is passed as `APP_VERSION` to every build (both inspection builds and the publish build), read back from the image (`RDTOOLS_APP__VERSION`, `/app/static/version.json`) and asserted in the acceptance journey through `RDTOOLS_VERIFY_EXPECTED_VERSION` and `RDTOOLS_VERIFY_EXPECTED_COMMIT` (see `docs/ops/full-go/verify-compose.mjs`). `ci.yml` always passes `APP_VERSION=0.0.0-dev` and reads `RDTOOLS_APP__VERSION` back from the delivery image. `.github/scripts/release-surface.test.mjs` guards the derivation, the injection and the fallback.

### Multi-architecture image, SBOM and keyless signature

`Container image` publishes one multi-architecture index (`linux/amd64` and `linux/arm64` by default). `Dockerfile` builds the frontend and the four Go entrypoints on `$BUILDPLATFORM` and cross-compiles with `GOOS=$TARGETOS GOARCH=$TARGETARCH`, so no target platform is emulated to compile. The amd64 image is booted with the root `compose.yaml` and runs the full acceptance journey; every requested platform is inspected, smoke-tested and its baked application version read back.

After the push, the job reads the published index back from the registry and requires every requested platform. The build-push step keeps `provenance: false` and the built-in attestations off, so the SBOM and the signature are separate steps bound to digests:

- the index digest is signed with cosign keyless OIDC (`id-token: write` on the build job only, no stored key, no repository secret);
- the `attest` job resolves each platform digest from the index, writes an SPDX JSON SBOM for that digest, uploads it as the `sbom-<arch>-<short>` artifact (90 days) and signs and attests the digest (`cosign sign`, `cosign attest --type spdxjson`), then verifies both;
- the `deploy` job needs both jobs, so a manifest without its SBOM, attestation and signature is never deployed.

The signatures, SBOMs and per-platform manifest entries exist for images published after the multi-architecture change. Older tags (`0.1.0`, `0.1.1`) stay single-platform and unsigned. Verify a published image yourself; the certificate identity and issuer pin the workflow, not a person:

```bash
image=ghcr.io/woyin/rdtools-oss
ref=sha-<7-char-commit>   # or a version tag published after the multi-architecture change
# the index digest and the per-platform digests it lists
docker buildx imagetools inspect "$image:$ref" --raw \
  | jq -r '.manifests[] | "\(.platform.os)/\(.platform.architecture) \(.digest)"'
digest="$(docker buildx imagetools inspect "$image:$ref" --format '{{.Manifest.Digest}}')"
cosign verify \
  --certificate-identity-regexp '^https://github\.com/woyin/RDTools/\.github/workflows/container-images\.yml@refs/(heads/master|tags/v[0-9]+\.[0-9]+\.[0-9]+(-[0-9A-Za-z.-]+)?)$' \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com \
  "$image@$digest"
cosign verify-attestation --type spdxjson \
  --certificate-identity-regexp '^https://github\.com/woyin/RDTools/\.github/workflows/container-images\.yml@refs/(heads/master|tags/v[0-9]+\.[0-9]+\.[0-9]+(-[0-9A-Za-z.-]+)?)$' \
  --certificate-oidc-issuer https://token.actions.githubusercontent.com \
  "$image@$digest"
```

Download the `sbom-amd64-<short>` and `sbom-arm64-<short>` artifacts of the run to inspect the SPDX package lists.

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
docker pull node:26-bookworm-slim@sha256:91800df00693b328158b9ed5ed77eb28d63afdba500fed37789eed57dc17e214
docker build --network=none -t rdtools-sandbox-stub:local deploy/sandbox
cd backend-go && SANDBOX_TEST_IMAGE=rdtools-sandbox-stub:local \
  go test -tags sandboxdocker -count=1 -v ./internal/execution
go vet -tags sandboxdocker ./internal/execution
```

### Running CI on a non-default branch

The `master` ruleset targets only `refs/heads/master`, so a non-default
branch is not protected; verify a branch by hand without touching `master` or
publishing anything. Push only the commit you want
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

### Required checks and the aggregate context

Branch protection can only require a check name that is reported on **every** pull
request. A required check on a conditional or path-filtered job leaves docs-only,
one-sided, dependency or fork pull requests waiting forever ("Expected"), because
GitHub reports a job only when it ran. Two aggregate jobs solve this; require
exactly these two contexts on `master`:

| Required context | Workflow | What it proves |
|---|---|---|
| `CI required` | `ci.yml` (job `required`) | every CI job the change detection required ran and succeeded; failures, cancellations and unexpected skips block |
| `Dependency review required` | `dependency-review.yml` (job `required`) | on pull requests both `Review dependency changes` and `Dependency configuration guard` ran and succeeded; on pushes the guard ran |

The individual job names (`Go tests (api-1)`, `Frontend tests (1/2)`, `Review dependency changes`, …) must **not** be required: they only exist when their condition matched.

`ci.yml` reports `CI required` on every event (`if: always()`), needs every CI
job and runs `.github/scripts/required-check.mjs ci` with `toJSON(needs)`.
`dependency-review.yml` has **no path filter** at all, so both jobs run on every
pull request (the review action succeeds when no dependency changed) and the
configuration guard runs on pushes and manual runs too; its `required` aggregate
reports `Dependency review required` on every event. `node --test .github/scripts/workflow-required-check.test.mjs`
and `node --test .github/scripts/dependency-config.test.mjs` enforce both.

#### Trusted-source evaluation and the residual boundary

Both aggregate jobs evaluate **trusted code, never the pull request's**:

- The `required` job of each workflow pins
  `ref: ${{ github.event.pull_request.base.sha || github.sha }}` with
  `persist-credentials: false`. A pull request is judged by the evaluator of
  its **base** commit (the default branch); a push or manual run
  (`workflow_dispatch` stays allowed on both workflows) by the commit being
  verified, `github.sha`. Nothing in the aggregate reads `head.sha` or the
  merge commit.
- Permissions are unchanged: `permissions: contents: read` at workflow level,
  no write permission in the aggregate, no `secrets.`, no
  `pull_request_target`, and the checkout keeps no token for later steps.
- **First landing (bootstrap).** The base commit of the landing pull request
  predates `.github/scripts/required-check.mjs`. The step then fails closed
  without running the pull request's copy: it requires the strongest available
  signal instead — every needed job finishing `success` (the dependency
  aggregate additionally allows `Review dependency changes` to be `skipped`
  outside pull requests). A pull request touching `.github/` changes both
  areas, so the full suite runs and the landing pull request is judged by real
  job results rather than by a missing script. A direct push of the landing
  commit to `master` evaluates `github.sha`, which already contains the
  evaluator, so it needs no bootstrap branch at all.

**Residual boundary (not fixable inside a workflow):** on `pull_request`,
GitHub runs the **workflow definition from the pull request's merge commit**.
A pull request that edits `ci.yml` or `dependency-review.yml` itself — the
aggregate's `if:`, its `run:` step or its `ref:` — can therefore still make
`CI required` / `Dependency review required` green while every test fails.
Pinning the evaluator to the base commit removes the untrusted *script*, not
the untrusted *workflow definition*; the same applies to the guard tests the
`workflow-config` and `config` jobs run from the pull request checkout.
The active `master` ruleset has **no** `workflows` rule and
`bypass_actors=[]`, so nothing on the GitHub side closes this boundary.
Treat `.github/**` changes as owner-reviewed: read that diff before merging
(no approving review is required by the ruleset; the single maintainer
reviews by hand), and do not rely on the two aggregate contexts alone when a
pull request edits their workflow definitions — confirm the real job results
in the run log. `/merge` is defined on the default branch, but it only waits
for the reported checks, so it does not detect a forged aggregate either. A
ruleset `workflows` rule (require workflows to pass, evaluated from the
default branch) would close this boundary if it is ever added and verified.

Classification of pull request shapes (all pass with only the expected jobs skipped):

| Pull request | Change detection | Jobs that must pass | Jobs that may be skipped |
|---|---|---|---|
| docs-only (`README.md`, `docs/**/*.md`) | go=false, frontend=false | `Detect changed areas`, `Migration expectations match the committed graph`, `Workflow provenance and image namespace guard` | Go, frontend, image, E2E |
| frontend only (outside `frontend/e2e/`) | go=false, frontend=true | frontend gates + unit tests + image + E2E | Go jobs |
| frontend standalone tests only (≤20 added/modified `frontend/src/__tests__/**/*.test.*`) | go=false, frontend=true, focus set | frontend gates, focused Vitest job | Go jobs, image, E2E |
| backend only (outside `openapi.json`) | go=true, frontend=false | Go static + shards + sandbox + image + E2E | frontend gates + unit tests |
| dependency manifest, workflow or both sides | go/frontend as classified, usually both true | full suite; `Review dependency changes` + `Dependency configuration guard` | none (image skipped on push) |
| fork pull request | same as any pull request | same as the equivalent pull request | same |
| push to `master` / manual dispatch | go=true, frontend=true | everything except `Delivery image` on push | `Delivery image` on push |

A **failure**, a **cancellation** (`cancelled`), a `timed_out` result, a missing
result, an unknown change-detection output or a job that should have run but was
`skipped` makes the aggregate exit non-zero. If the workflow itself is cancelled
before the aggregate starts, GitHub leaves `CI required` missing or cancelled,
which also blocks a required check. No job or step uses `continue-on-error`.
Fork pull requests run with the read-only `GITHUB_TOKEN`; neither workflow
references secrets. A first-time contributor's workflow run needs maintainer
approval before any check appears, so the required contexts stay absent until
it is approved.

**Documentation-only pull requests:** a pull request limited to `README.md`
and Markdown under `docs/` still runs `ci.yml` and `dependency-review.yml`
on `pull_request` (the `paths-ignore` filter applies only to pushes to
`master`), so both aggregate contexts `CI required` and `Dependency review
required` are reported on it and are required by the ruleset. The docs-only
classification skips the Go, frontend, image and E2E jobs, but `CI required`
must still be green and the dependency review aggregate succeeds with no
dependency change. A docs-only push to `master` skips the whole `CI`
workflow, but direct pushes to `master` are blocked by the ruleset, so
documentation lands through a pull request with both required contexts green.

### Unregistered workflows and the registration trigger

GitHub registers a workflow on the default branch only when one of its events
fires. `CD`, `Merge when green` and `Warm build caches` were dispatch-, comment-
and schedule-only, so the Actions API never listed them (`gh api repos/woyin/RDTools/actions/workflows`
showed 5 of 8 files). Each now carries a `push` trigger restricted with `paths:`
to its own workflow file, which makes the next push to `master` register it:

- `cd.yml` keeps only the static `IMAGE` at workflow level (the `secrets` and
  `vars` contexts are not available in a workflow-level `env`, which made the
  workflow invalid); the deploy job env holds the webhook secrets and the job
  refuses every event except `workflow_dispatch`, `workflow_call` and a green
  `workflow_run`. A push deploys nothing and added no permission
  (`contents: read`, `packages: read`).
- `merge-when-green.yml` keeps its exact-owner `/merge` condition and now also
  requires `github.event_name == 'issue_comment'`; its permissions, the
  `gh pr checks --watch` gate and the optional `MERGE_TOKEN` are unchanged.
- `warm-caches.yml` skips every job on the registration push.

After merging, verify with `gh api repos/woyin/RDTools/actions/workflows --jq '.workflows[].path'`:
all eight workflow files must be listed. If one is still missing, push a trivial
change to that workflow file again and re-check. `node --test .github/scripts/workflow-registration.test.mjs`
guards these triggers and boundaries.

### Rollout order for the required checks

1. Land the workflow change (CI now also runs `workflow-required-check.test.mjs`
   and `workflow-registration.test.mjs`). Do not require the two aggregate
   contexts before this step: the landing pull request's base predates
   `.github/scripts/required-check.mjs` and is judged by the bootstrap branch
   (every needed job must succeed), while a push of the landing commit to
   `master` evaluates `github.sha` directly.
2. On a docs-only pull request confirm `CI required` and `Dependency review required`
   are both reported and green (the dependency review job passes with no
   dependency change), and on a dependency pull request confirm both
   `Review dependency changes` and `Dependency configuration guard` ran.
3. Confirm all eight workflows are registered (section above) before relying on
   `/merge` and the post-merge pipeline.
4. Create the `master` ruleset requiring exactly `CI required` and
   `Dependency review required`, with `strict_required_status_checks_policy=false`,
   `non_fast_forward`, `deletion`, **no bypass actors** (`bypass_actors=[]`,
   `current_user_can_bypass=never`), no required approving review (single
   maintainer) and `allow_auto_merge=false`. Do not require the conditional
   job names. **Applied:** ruleset `protect-master` (id `30555567`),
   `enforcement=active`, target `refs/heads/master`; the effective rules on
   `master` are exactly `deletion`, `non_fast_forward` and
   `required_status_checks` (`CI required` and `Dependency review required`,
   both `integration_id` 15368 = GitHub Actions).
5. Verify: a failing test pull request disables the Merge button and `/merge`
   refuses; a cancelled run leaves the aggregate failing; a fork pull request
   after approval reports both aggregates.
6. Only after that, if desired, pin the remaining tag-referenced actions to full
   commit SHAs before enabling `sha_pinning_required`.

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

`master` is protected by the active repository ruleset `protect-master`
(id `30555567`, target `refs/heads/master`). The effective rules are:

- `deletion` — `master` cannot be deleted.
- `non_fast_forward` — no force push or history rewrite on `master`.
- `required_status_checks` — `CI required` and `Dependency review required`
  (both from GitHub Actions, `integration_id` 15368) must be green on the
  pull request; `strict_required_status_checks_policy=false` means the branch
  need not be up to date with `master`, but conflicts still block the merge.
- `bypass_actors=[]` and `current_user_can_bypass=never` — **nobody**,
  including the owner or an admin, can bypass the ruleset. There is no admin
  bypass, no `--admin` merge and no direct push to `master`. The classic
  branch-protection API is unused (`protected=true` comes from the ruleset
  alone).

The correct path for every change to `master`:

1. Branch from `master`, commit, and push the branch (never `master`).
2. Open a pull request against `master`.
3. Wait until both required contexts `CI required` and `Dependency review
   required` are reported and green on the pull request head. A cancelled,
   failed, timed-out or missing aggregate blocks the merge. Fork pull requests
   by a first-time contributor need maintainer approval before any check
   appears.
4. Merge through GitHub's normal pull-request flow (Merge button or
   `/merge`); `allow_auto_merge=false`. `/merge` (an exact comment by the
   repository owner) waits for every check of the head commit, merges with
   rebase, deletes the branch, and reports on the pull request. With the
   default token it also starts and awaits `CI`, `Container image` and
   `CD` for the merge commit, because GitHub starts no follow-up workflow
   from a run that the default token dispatched. A `MERGE_TOKEN` secret
   (personal access token) restores the automatic chain.

The ruleset has no `pull_request` rule (no required approving review), so the
Merge button enforces the required status checks only; the owner still reviews
by hand. `.githooks/pre-push` refuses commits without a successful `CI` run;
`git config core.hooksPath .githooks` enables it. It is a local guard only and
does not replace the ruleset.

A pull request that edits `.github/**` changes the workflows that judge it
(see "Trusted-source evaluation and the residual boundary"): the ruleset
cannot detect a forged aggregate from an edited workflow definition, and no
ruleset `workflows` rule is applied, so review that diff by hand and confirm
the real job results before merging. `/merge` runs from the default branch
but only waits for reported checks, so it does not replace that review.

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
| `Container image` failed while verifying the manifest | the registry index lacks a requested platform, or the build step produced no digest; read the `Verify the published manifest lists every platform` step |
| `Container image` failed while signing or attesting | the `attest` job logs show the cosign error; the build-push step never signs and the SBOM is written by the separate `anchore/sbom-action` step |
| `CD` failed at the version check | production `/health/version` reports another commit than the one being deployed, or `/health` reports no application version |
| `Release` failed while extracting notes | the tagged version has no single `## [vX.Y.Z] - YYYY-MM-DD` section in `CHANGELOG.md`, or its date differs from the tagged commit date; run `node .github/scripts/release-notes.mjs --tag vX.Y.Z --changelog CHANGELOG.md --date YYYY-MM-DD` locally |
| `/merge` did nothing | the comment must be exactly `/merge`, by the repository owner, on an open pull request |

import assert from 'node:assert/strict';
import test from 'node:test';
import fs from 'node:fs';
import path from 'node:path';

// Guards the release surface: one application version source (the semantic
// version tag), a cross-compiled amd64+arm64 image, the published manifest
// with its per-platform SBOM, attestation and keyless signature, and the CD
// checks that read the real version back. The existing provenance, namespace
// and registration guards keep their own boundaries and are not relaxed here.

const root = process.cwd();
const read = (rel) => fs.readFileSync(path.join(root, rel), 'utf8');
const workflow = (name) => read('.github/workflows/' + name);

function jobBlock(yaml, job) {
  const lines = yaml.split(/\r?\n/);
  const start = lines.findIndex((line) => new RegExp('^  ' + job + ':\\s*$').test(line));
  assert.notEqual(start, -1, 'job ' + job + ' must exist');
  let end = lines.length;
  for (let i = start + 1; i < lines.length; i += 1) {
    if (/^  [A-Za-z0-9_-]+:/.test(lines[i])) { end = i; break; }
  }
  return lines.slice(start, end).join('\n');
}

function permissionsOf(block) {
  const match = /^    permissions:\n((?:      [^\n]*\n)+)/m.exec(block);
  if (!match) return {};
  const out = {};
  for (const line of match[1].split('\n')) {
    const entry = /^      ([a-z-]+):\s*(\w+)$/.exec(line);
    if (entry) out[entry[1]] = entry[2];
  }
  return out;
}

test('the image cross-compiles amd64 and arm64 from the build platform and bakes one application version', () => {
  const dockerfile = read('Dockerfile');
  assert.match(dockerfile, /^FROM --platform=\$BUILDPLATFORM node:26@sha256:[0-9a-f]{64} AS frontend$/m, 'the frontend stage builds on the build platform');
  assert.match(dockerfile, /^FROM --platform=\$BUILDPLATFORM golang:1\.27-alpine@sha256:[0-9a-f]{64} AS build$/m, 'the Go stage builds on the build platform');
  assert.match(dockerfile, /^ARG TARGETOS$/m);
  assert.match(dockerfile, /^ARG TARGETARCH$/m);
  const builds = dockerfile.split('\n').filter((line) => /go build -trimpath/.test(line));
  assert.equal(builds.length, 4, 'all four Go entrypoints must be built');
  for (const line of builds) {
    assert.match(line, /CGO_ENABLED=0 GOOS=\$TARGETOS GOARCH=\$TARGETARCH go build -trimpath/, 'every Go build must cross-compile for the target platform');
  }
  assert.match(dockerfile, /^ARG APP_VERSION=0\.0\.0-dev$/m, 'the image declares a neutral application version default');
  assert.match(dockerfile, /printf '\{"commit":"%s","version":"%s"\}\\n' "\$GIT_COMMIT" "\$APP_VERSION" > dist\/version\.json/, 'version.json carries the commit and the application version');
  assert.match(dockerfile, /^ENV RDTOOLS_BUILD_COMMIT=\$GIT_COMMIT RDTOOLS_APP__VERSION=\$APP_VERSION RDTOOLS_LISTEN_ADDR=:8000$/m, 'the runtime exposes the injected application version');
  assert.match(dockerfile, /^FROM alpine@sha256:[0-9a-f]{64}$/m, 'the runtime base image stays pinned by digest');
  assert.match(dockerfile, /^USER rdtools$/m, 'the runtime user is unchanged');
});

test('the compiled default application version is a development fallback, never a release number', () => {
  const config = read('backend-go/internal/config/config.go');
  assert.match(config, /AppVersion:\s+env\("RDTOOLS_APP__VERSION", "0\.0\.0-dev"\)/, 'the default must be the neutral fallback');
  assert.ok(!/RDTOOLS_APP__VERSION", "0\.1\./.test(config), 'no release number may be hard-coded as the default');
});

test('the publish workflow derives the application version from the tag only and injects it into every build', () => {
  const yaml = workflow('container-images.yml');
  assert.match(yaml, /default: "linux\/amd64,linux\/arm64"/, 'both platforms are the default');
  assert.match(yaml, /PLATFORMS: \$\{\{ inputs\.platforms \|\| 'linux\/amd64,linux\/arm64' \}\}/, 'both platforms are the default without input');
  assert.match(yaml, /version="0\.0\.0-dev"/, 'the development fallback is explicit');
  assert.match(yaml, /if \[ "\$REF_TYPE" = "tag" \]; then/, 'only a tag may set a release version');
  assert.match(yaml, /version="\$\{REF_NAME#v\}"/, 'a tag maps to its semantic version without the v prefix');
  const build = jobBlock(yaml, 'build');
  const args = build.split('\n').filter((line) => /APP_VERSION=\$\{\{ steps\.appver\.outputs\.version \}\}/.test(line));
  assert.equal(args.length, 3, 'both inspection builds and the publish build must receive APP_VERSION');
  assert.match(build, /RDTOOLS_VERIFY_EXPECTED_VERSION: \$\{\{ steps\.appver\.outputs\.version \}\}/, 'the acceptance journey asserts the injected version');
  assert.match(build, /RDTOOLS_VERIFY_EXPECTED_COMMIT: \$\{\{ steps\.rev\.outputs\.sha \}\}/, 'the acceptance journey asserts the built commit');
  assert.match(build, /test "\$RDTOOLS_APP__VERSION" = "\$EXPECTED_APP_VERSION"/, 'the inspection step reads the baked version back');
  assert.match(build, /version.json/, 'version.json is checked for the baked version');
  // The CI delivery image is never a release build.
  const ci = workflow('ci.yml');
  assert.match(ci, /APP_VERSION=0\.0\.0-dev/, 'CI passes the neutral development version');
  assert.match(ci, /test "\$RDTOOLS_APP__VERSION" = "0\.0\.0-dev"/, 'CI reads the development version back');
});

test('the published manifest, SBOM, attestation and keyless signature are bound to digests', () => {
  const yaml = workflow('container-images.yml');
  const build = jobBlock(yaml, 'build');
  assert.match(build, /- name: Build and push\n        id: build/, 'the publish step exposes its digest');
  assert.match(build, /docker buildx imagetools inspect "\$IMAGE@\$DIGEST" --raw/, 'the published index is read back from the registry');
  assert.match(build, /grep -qx "\$platform"/, 'every requested platform must be listed in the index');
  assert.match(build, /cosign sign --yes "\$IMAGE@\$DIGEST"/, 'the index digest is signed');
  assert.match(build, /cosign verify/, 'the signature is verified after signing');
  const attest = jobBlock(yaml, 'attest');
  assert.match(attest, /platform: linux\/amd64/);
  assert.match(attest, /platform: linux\/arm64/);
  assert.match(attest, /needs: build/);
  assert.match(attest, /anchore\/sbom-action@[0-9a-f]{40} # v[0-9.]+/, 'the SBOM action is pinned to a full commit SHA');
  assert.match(attest, /format: spdx-json/, 'the SBOM is SPDX JSON');
  assert.match(attest, /upload-artifact: false/, 'the SBOM upload is done by the pinned artifact step');
  assert.match(attest, /image: .*@\$\{\{ steps\.platform\.outputs\.digest \}\}/, 'the SBOM scans the platform digest');
  assert.match(attest, /actions\/upload-artifact@[0-9a-f]{40} # v[0-9.]+/, 'the artifact step is pinned');
  assert.match(attest, /cosign sign --yes "\$IMAGE@\$DIGEST"/, 'the platform digest is signed');
  assert.match(attest, /cosign attest --yes --predicate "\$SBOM" --type spdxjson "\$IMAGE@\$DIGEST"/, 'the SPDX SBOM is attested for the platform digest');
  assert.match(attest, /cosign verify-attestation --type spdxjson/, 'the attestation is verified after signing');
  assert.match(attest, /--certificate-identity-regexp/, 'verification pins the workflow identity');
  assert.match(attest, /--certificate-oidc-issuer https:\/\/token\.actions\.githubusercontent\.com/, 'verification pins the OIDC issuer');
  // Signing uses OIDC only in the two jobs that sign; the deploy job keeps
  // its read-only permissions and waits for the attestation to complete.
  assert.deepEqual(permissionsOf(build), { contents: 'read', packages: 'write', actions: 'read', 'id-token': 'write' });
  assert.deepEqual(permissionsOf(attest), { contents: 'read', packages: 'write', 'id-token': 'write' });
  const deploy = jobBlock(yaml, 'deploy');
  assert.ok(!/id-token/.test(deploy), 'the deploy job never requests an OIDC token');
  assert.deepEqual(permissionsOf(deploy), { contents: 'read', packages: 'read' });
  assert.match(deploy, /needs: \[build, attest\]/, 'deployment waits for the manifest, SBOM and signature');
});

test('CD checks the real manifest platforms and the production version and commit', () => {
  const cd = workflow('cd.yml');
  assert.match(cd, /docker manifest inspect "\$image"/, 'CD reads the published manifest');
  assert.match(cd, /for platform in linux\/amd64 linux\/arm64; do/, 'CD requires both platforms in the manifest');
  assert.match(cd, /\/health\/readiness/, 'CD keeps the readiness probe');
  assert.match(cd, /\/health\/version"/, 'CD reads the commit the production host reports');
  assert.match(cd, /test "\$deployed" = "\$SHA"/, 'the deployed commit must equal the requested commit');
  assert.match(cd, /\/health" \| jq -r '\.version/, 'CD reads the application version production reports');
  assert.match(cd, /test -n "\$version"/, 'an empty application version fails the check');
  const perms = [...cd.matchAll(/^\s+(contents|packages|id-token|actions):\s*(\w+)$/gm)].map((m) => m[1] + ':' + m[2]);
  assert.deepEqual([...new Set(perms)].sort(), ['contents:read', 'packages:read'], 'CD stays read-only');
});

test('the docs describe the real version, multi-architecture, SBOM and signature usage', () => {
  const ci = read('docs/ci.md');
  const deploy = read('deploy/README.md');
  for (const [name, text] of [['docs/ci.md', ci], ['deploy/README.md', deploy]]) {
    assert.match(text, /linux\/amd64/, name + ' must name the amd64 platform');
    assert.match(text, /linux\/arm64/, name + ' must name the arm64 platform');
    assert.match(text, /cosign verify/, name + ' must show how to verify the signature');
    assert.match(text, /verify-attestation/, name + ' must show how to verify the SBOM attestation');
    assert.match(text, /spdx/i, name + ' must name the SBOM format');
    assert.match(text, /0\.0\.0-dev/, name + ' must document the development version fallback');
    assert.ok(!/v0\.2\.0[^\n]*已发布/.test(text), name + ' must not claim an unreleased version was published');
  }
  assert.match(ci, /CHANGELOG/, 'docs/ci.md must say the release notes come from the CHANGELOG');
  assert.ok(!/--generate-notes/.test(ci), 'docs/ci.md must not describe generated release notes');
  assert.match(deploy, /\/health\/version/, 'deploy/README.md must document the commit endpoint');
  assert.match(deploy, /\/health/, 'deploy/README.md must document the health version');
});

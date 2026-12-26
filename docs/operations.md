# Operations — UX-creator-agent

## AgentCanvas MCP workspace binding

Every MCP tool call requires the absolute path of a workspace registered in
`$HOME/.openhands/workspaces.json` by default. Custom deployments can set
`OH_PERSISTENCE_DIR` in the broker process through operator-controlled
configuration; the bundled MCP configuration does not expand it from
conversation secrets. The registry includes registered projects within the
state's `agent-canvas/workspaces` directory.
The launcher rejects missing, unregistered,
parent and symlink paths. The Docker worker binds only that workspace.
This binding is not authenticated per conversation: the model can name any
registered workspace. Do not register workspaces that this agent must not access.

## 2026-12-26 bundled Node dependency re-evaluation

The npm-vendored copies in the ux tools image are patched in place to tar
7.5.24 and http-cache-semantics 4.3.0 from sha256-verified registry tarballs.
The affected pre-patch package was tar 7.5.22 in Node 26.15.1 bundled npm.

tar 7.5.24 is the latest compatible 7.x release. tar 8 is not an in-place
replacement for npm because it removes the callback and Node-stream APIs that
npm and pacote still use, so only the advisory fixed in the 7.x line
(CVE-2026-140242) is cleared by the patch. The v8-only tar advisories remain
upstream-owned and expire **2027-01-23**. Re-scan on a Node/npm migration to
a compatible fixed bundle or by the expiration date, whichever comes first.
The http-cache-semantics 4.3.0 patch is a direct cache-correctness fix and
needs no waiver.

## Release process

Set up the `production` environment with at least one required reviewer,
administrator bypass disabled, and exactly one deployment policy: tag
`v*` (no branch policies).

1. Check that `git ls-remote --exit-code --tags origin refs/tags/vX.Y.Z` returns
   status 2 (no matching tag), then merge the version update through a PR.
2. Wait for the main-branch publisher to pass all image gates and attest the
   candidate. Push an unsigned `vX.Y.Z` tag on the verified main commit.
3. After CI and installation smoke pass, approve the `production` deployment.
   Publication rechecks the policy and the exact digest, refuses an existing
   Release (including a draft), and never creates or moves the Git tag.
4. Install from that Git tag as before. The launcher needs a recent GitHub CLI
   (`gh`) and network access to verify the per-version Release metadata and
   resolve the immutable `ux-tools` digest. The development lock is not a
   fallback for tags that require versioned metadata.

Default-branch installs, exact tag checkouts awaiting publication, and
legacy releases can use the checked-in lock
when both assets are absent and the version tag either lacks the verifier
or has no public Release yet. Once a public Release exists for a tag
containing the verifier, both assets are required. An exact tag checkout
also requires the signed source commit to match its local HEAD. A partial upload,
malformed metadata, failed signature, or network error stops execution
rather than falling back. Neither path resolves a mutable `:latest` tag.

Run the plugin launcher's `prewarm` command with Docker, network access, and
a GitHub CLI that provides `gh attestation trusted-root`. It verifies the Release
assets and pulls the immutable digest. Later commands can verify the cached
signed assets with the cached GitHub trust roots and use the local image offline.
Keep `gh` installed. To fetch and verify fresh metadata, remove the version's
archive under `~/.cache/vibebb/verified-releases/VibeBB/UX-creator-agent/` and run `prewarm` online. A bad cache fails closed.

The release job publishes the immutable version tag and signed GitHub Release.
A separate protected job verifies the public metadata before moving `:latest`.
If verification or promotion fails, use **Re-run failed jobs** on that run
(or rerun **Verify published Release and promote latest** only). Approve its
`production` deployment if prompted. Do not rerun successful publication:
it refuses to modify the existing Release. A retry will not move `:latest`
back to an older tag once GitHub designates a newer Release as latest.

With a recent `gh` and a local checkout of the published tag, you can also
diagnose verification without changing GitHub or GHCR:

```bash
PYTHONPATH=plugins/ux/scripts python3 - <<'PY'
import subprocess
from pathlib import Path

from ux_release_image import IMAGE, resolve

metadata = resolve(Path("plugins/ux/.plugin/plugin.json"))
commit = subprocess.check_output(
    ["git", "rev-parse", "HEAD"], encoding="utf-8"
).strip()
if metadata.commit != commit:
    raise SystemExit("published metadata does not match the checked-out tag")
print(f"{IMAGE}@{metadata.digest}")
PY
```

Compare the printed digest with the candidate recorded by the release job.
If verification still fails or the digest differs, leave that Release
untouched and publish a fix on a new version tag.

Release, dependency-update, and CI policy. Product documentation lives in
the README and `docs/`; design decisions live in `docs/adr/`.

For a release-pinned eleven-plugin installation check, use the
[family installation procedure](research/session-reassessment-2026-11-15/family-installation.md).
Its inventory separates plugin assets, native CLI/MCP entry points and tools-image
preparation; loading a plugin is not evidence of product acceptance.
The [domain verification matrix](research/session-reassessment-2026-11-15/family-domain-validation.md)
records fixed-image fixture executions, retained failures and unknown acceptance
conditions; it also distinguishes current-source fixes from published releases.

## Documentation map

- [Architecture](architecture.md), [workflow](workflow.md),
  [agents](agents.md), [skills](skills.md), and [commands](commands.md)
  describe the product and authoring surface.
- [MCP](mcp.md), [hooks](hooks.md), [contracts](contracts.md),
  [records and vision](records-and-vision.md), and
  [sister cooperation](sister-cooperation.md) define integration behavior.
- [Performance and limits](performance-and-limits.md),
  [development](development.md), and
  [improvement notes](improvement-notes.md) record practical constraints and
  maintainer follow-ups.
- [ADR index](README.md) lists accepted decisions.

## SBOM attestations

`publish-ux-images.yml` generates and attests a package-level SPDX-2.3 SBOM
for the published tools digest and uploads the full Syft SBOM as a 90-day
workflow-run artifact. The returned URL is stored as `sbom_attestation` and
verified by `locked-image-check.yml` when present;
an absent URL warns and continues.
The attested SBOM omits file entries and relationships involving files to
stay below the 16 MiB limit.

## Verification stages

`scripts/verify_all.py` gates every change:

- `docs` — markdown-only changes: verify_docs + git diff --check
- `fast` — ruff check, ruff format --check, pyright (strict), pytest,
  verify_docs, git diff --check
- `standard` — fast + `check_plugin_load.py` (SDK 1.54.0 plugin load) +
  locked-image e2e on `examples/smart-kettle` (`e2e_authoring.py`) +
  `check_ruby_dsl.py` inside the image
- `ruby` — Ruby DSL parity/lint/minitest inside the image only

### Partial runs and local image builds

`--list` dumps each stage's commands as JSON; `--group` (`lint`, `unit`,
`docker`), `--match <substr>`, and `--shard K/N` select a subset of a stage:

```bash
uv run python scripts/verify_all.py --stage fast --group lint
uv run python scripts/verify_all.py --stage fast --match test_contract
```

CI uses the same flags for its matrix legs, so a local partial run reproduces
a failing check exactly. Run the full `fast` stage before submitting.

Local `ux-tools` builds can reuse the CI-warmed registry buildcache; it is a
public `buildcache` tag, so no GHCR login is needed:

```bash
docker buildx build --load \
  -f docker/ux-tools.Dockerfile -t ux-tools:local \
  --cache-from type=registry,ref=ghcr.io/vibebb/ux-tools:buildcache \
  .
```

## Dependency updates

`scripts/check_dependency_updates.py` polls the external sources below;
run it locally whenever `pyproject.toml` or
`docker/ux-tools.Dockerfile` pins change. Deferrals (with reasons and a
re-check deadline) go in `scripts/dependency_update_deferrals.json`.

| Source | Where pinned |
|---|---|
| PyPI packages (pydantic, mcp, dev deps) | `pyproject.toml` + `uv.lock` |
| uv (`UV_VERSION`, image tag) | Dockerfile + `astral-sh/uv` releases |
| `ruby:*-slim-trixie` base digest | Dockerfile FROM |
| `SEMERU_JRE_VERSION` (+sha256) | Dockerfile ARG — `ibmruntimes/semeru27-binaries` releases |
| `PLANTUML_VERSION` (+sha256) | Dockerfile ARG — `plantuml/plantuml` releases (mit jar) |
| `MRUBY_VERSION` (+sha256) | Dockerfile ARG — `mruby/mruby` releases |
| `MERMAID_CLI_VERSION` | Dockerfile ARG — `mermaid-js/mermaid-cli` releases |
| `RUBOCOP_VERSION`, `MINITEST_VERSION` | Dockerfile ARG — rubygems |
| `NODE_VERSION` (+sha256) | Dockerfile ARG — `nodejs/node` releases (official tarball) |
| Chromium / Graphviz | Debian trixie apt (rolling with the release) |
| openhands-sdk/-tools `1.54.0` | `pyproject.toml` sdk-check group |
| GitHub Action SHAs | `.github/workflows/*.yml` + `dependabot.yml` |
| Lynis audit version | `container-audit.yml` `git clone --branch` — `CISOfy/lynis` tags |

When bumping, review the complete changelog of each updated component
and record adoption decisions in the PR or `docs/research/` (see the
repo rules).

## Image publishing and the digest lock

`docker/image-digests.json` and the per-skill `tools-image.json` files
remain checked-in development pins. Publishing a candidate does not rewrite
them. Older pins without provenance metadata remain usable:

- `ux_launcher.py` and `run_in_locked_image.py` resolve the image from
  `$UX_TOOLS_IMAGE` or the digest lock; with neither resolvable they exit
  non-zero with an explicit "no image resolvable" error — never a silent
  local build.
- `locked-image-check.yml` and `verify_all.py --stage standard`/`ruby`
  require the lock or `UX_TOOLS_IMAGE` and are skipped/fail loudly
  otherwise.
- Published locks include the provenance attestation URL. The locked-image
  check verifies it against the publisher workflow; older pins without
  provenance remain usable with a warning.
- Publish and locked-image smoke outputs are uploaded even when the smoke
  fails, so the gate report remains available for diagnosis.
- Doctor (`--warn` at session start) reports the missing lock as a
  warning and exits 0.

## Release flow

`publish-ux-images.yml` accepts a `dry_run` dispatch input that rehearses
the publish: the ux-tools image builds into the local daemon and the
Trivy gate, SBOM chain, measurements, and smoke checks still run against
it, but no image is pushed or attested, and no SARIF reaches code scanning.
The run summary lists every skipped step.

## CI hygiene

## Launcher-side verification

`UX_VERIFY_ATTESTATION` accepts `auto` (the default), `require`, or `off`.
Before pulling a lock-provided image, and on every `prewarm`, the launcher
uses `gh attestation verify` with the lock entry and publisher workflow.
`auto` prints one note and skips for an image override, missing attestation,
missing `gh`, or failed `gh auth status`; once verification starts, failure
or timeout prevents the pull. `require` makes skip conditions errors, while
`off` never verifies. Ordinary invocations do not re-verify a locally
present image, and `--warn` doctor paths never verify.

## Container hardening

Three layers were adopted after a comparative evaluation of Lynis,
`docker build --check`, Trivy, Grype, Dockle, and hadolint:

- **Dockerfile lint** (`dockerfile-lint` job in `ci.yml`): hadolint
  v2.15.1 via `hadolint-action` v3.5.0 plus `docker build --check`
  (BuildKit built-in). `.hadolint.yaml` allows only docker.io and
  ghcr.io registries and waives DL3008 (exact deb pins rot when archives
  drop them; downloaded tools are already version+sha256 pinned) and
  DL3066 (the `ux` account is intentionally named, uid 1000).
- **Image scan on publish** (`publish-ux-images.yml`): Trivy v0.75.0
  via `trivy-action` v0.36.0 scans the pushed digest for
  CRITICAL/HIGH fixable vulnerabilities, secrets, and misconfiguration,
  gated (`exit-code 1`), with SARIF uploaded to code scanning
  (`category: trivy-ux-tools`) and a full JSON report as an artifact.
  The action is SHA-pinned and `version:` is explicit — the March 2026
  Trivy supply-chain compromise made both non-negotiable.
- **Weekly audit** (`container-audit.yml`, Mondays 03:57 UTC): pulls the
  pinned digest from `docker/image-digests.json`, re-scans with a fresh
  vulnerability DB (new CVEs against the frozen image), runs the Docker
  CIS compliance report, runs an informational in-image Lynis 3.1.7
  audit, aggregates `container-hardening.json` (artifact), and
  edits/creates a "Container hardening report" issue. The issue closes
  automatically when fixable HIGH/CRITICAL findings reach zero. The
  Lynis Hardening Index is recorded as a trend metric only — its
  denominator shifts with container-skipped tests, so it never gates.

Not adopted, with reasons: `lynis audit dockerfile` (~6 greps, frozen
since 2018, subset of hadolint, hardening index always 1);
Dockle (v0.4.15 stale; its CIS-derived checks are covered by Trivy's
`--compliance docker-cis` report); Grype (equivalent for the SBOM path,
kept as fallback); checkov (redundant third linter); `cisofy/lynis`
Docker image (does not exist — Lynis runs from a pinned git clone);
non-root USER enforcement and HEALTHCHECK enforcement (CI tools images —
deferred policy decisions).

Changelog evaluation for the adopted pins is in the introducing PR.
Suppressions: `.hadolint.yaml` waivers above; `.trivyignore` holds
time-boxed finding IDs — entries must carry an `exp:` date and a
rationale line here when added.

The uv-managed CPython's bundled `pip` payload (vendored urllib3,
msgpack, setuptools — never invoked; dependencies install via `uv` and
the shipped venv is pip-less) is stripped in the `uv python install`
layer, so the publish gate stays clean without `.trivyignore` waivers.

Other CVE-driven image surgery: the base image's default `json` gem
ships its gemspec and stdlib copies that shadow updates, so the gem
layer removes every 2.18.x trace before installing the pinned release;
base-image Debian packages that carry a released fix (e.g.
`libpcre2-8-0`, the openssl trio) are listed in the apt install layer
so they upgrade — the digest-pinned base never self-updates. The same
surgery applies inside the bundled npm's vendored tree: when the
publish Trivy gate flags a vendored dep that no npm release fixes yet
(e.g. brace-expansion, undici), the Dockerfile replaces that vendored
directory from a sha256-pinned registry tarball, pinned at patch level
within npm's vendored major.

The weekly audit runs Lynis as the image's unprivileged `ux` user —
`tests/test_workflow_paths.py` requires every workflow `docker run
--user` to be `ux` — so kernel- and account-level tests are skipped and
the index reads lower; that is acceptable for a trend-only audit.

### CIS baseline

The Trivy CIS compliance scan reports `DS-0002` (image runs as root) and
`DS-0026` (no `HEALTHCHECK`) on every tools image. Both are waived with
`exp:` entries in `.trivyignore`: these are CI build/tool containers, not
deployed services — workflows that need a non-root UID already run the
image with `docker run --user`, and batch tooling has no health endpoint
to probe. The waivers renew or get re-fixed by Dockerfile changes when
they lapse.

## CI runner network auditing

CI and image-publishing jobs use `step-security/harden-runner` in audit-only mode. It observes network egress without blocking requests; per-run insights are available in the GitHub Actions job summary.

SPDX generation prefers the GHCR registry source, writes temporary data under
the runner's temporary directory, and disables file metadata. The publisher
removes file entries and relationships involving files to produce the
package-level SPDX-2.3 SBOM. A guard reports disk space and the attested SBOM
size after transformation and fails above 16 MiB; the full Syft SBOM is
uploaded as a 90-day workflow-run artifact.

## Python canary promotion policy

The `3.15` canary leg in `ci.yml` is advisory: step-level
`continue-on-error` converts its failure into a `::warning::` signal so a
forward-incompatible interpreter never blocks the gate chain. Promote it
to a required matrix leg only when all of these hold:

1. The interpreter is a stable release — release candidates and earlier
   pre-releases stay advisory.
2. Every required dependency publishes wheels carrying the new ABI tag.
   The blockers seen so far are `cadquery-ocp-novtk` (no `cp315` wheels)
   and PyO3-based transitive pins such as `fastuuid` via the OpenHands
   SDK. The leg detects the landing itself: it goes green once wheels
   exist.
3. Three consecutive green runs on main — weekly or push-triggered runs
   with no canary `::warning::` in their logs.

Promotion moves `3.15` into the required version list and drops the
`continue-on-error`/`::warning::` reporting step; record the adoption in
`docs/dependency-updates.md` where that file exists, otherwise in this
section. A regression after promotion is handled like any main CI
failure — the leg does not silently revert to advisory.

## Settings-level posture (recorded decisions)

The following live in repository Settings rather than code; they are
intentional for the solo-maintainer bot-merge workflow and are recorded
here so audits do not re-flag them:

## Dependency update sweep procedure

When sweeping dependencies to latest releases:

1. Refresh `EXPECTED` hashes from the repo's actual canonical files
   (`sha256sum`); never copy a value from another repo.
2. Regenerate every lockfile (`uv.lock` plus language-specific locks).
3. Grep the whole repo for the previous version literals to catch a
   second hardcoded copy outside the checker's covered files.
4. Verify heavyweight pins end-to-end (download the artifact and run it);
   "latest" is not always adoptable.
5. Newly fixable Debian CVEs can land between PR CI and the publish
   gate; done means post-merge publish and CI runs are green.

- 2026-10-29: Added a `pull_request` dry-run rehearsal
  to `publish-ux-images.yml` (same `paths:` as the push trigger; every
  irreversible step is normalized off on pull_request events, so the build
  `--load` and the Trivy gates rehearse the publish gate pre-merge).
  Added `scripts/trivy_gate_triage.py` which groups HIGH/CRITICAL gate
  findings into re-resolve / dockerfile / waiver / review and suggests
  `.trivyignore` lines. Extended the dependency checker with a "bundled"
  surface: it reads the undici version vendored inside the latest npm
  release tarball, flags when the UNDICI_VERSION tarball swap becomes
  removable, and tracks newer undici releases for the swap pin.
- 2026-10-29: Added `scripts/lint_workflows_local.sh`, which runs
  the same pinned actionlint + zizmor checks as workflow-lint.yml locally
  before pushing workflow edits.

- 2026-11-14: Added `jsonschema>=4` as a runtime dependency.
  `src/ux_creator/mcp_server.py` uses `Draft202012Validator` to restore the
  mcp 1.x request-layer inputSchema validation that mcp 2.x dropped —
  `call_tool` validates `arguments` against the tool's `input_schema`
  and returns an `Input validation error` `CallToolResult` on failure.
  The checker covers it as a direct PyPI dependency; no checker change
  needed.

- 2026-11-29: Dependency sweep. sdk/tools `==1.63.1` -> `==1.64.1`, uv `==0.13.9`
  -> `==0.13.10`, zizmor `1.32.0` -> `1.33.1`, codeql-action v4.39.5,
  anchore/sbom-action v0.24.4 where used. Repo-specific updates: packaging 26.3 -> 26.4; rubocop 1.92.3 -> 1.93.0; json gem 3.1.0 -> 3.2.0.
  Full changelog review:
  [SDK v1.64.1 feature evaluation](research/sdk-v1.64.1-feature-evaluation.md).

- 2026-11-30: Dependency sweep. sdk/tools `==1.64.1` -> `==1.65.0`;
  Python lockfiles regenerated with current compatible transitive versions.
  Full changelog review:
  [SDK v1.65.0 feature evaluation](research/sdk-v1.65.0-feature-evaluation.md).

- 2026-12-10: Dependency sweep. sdk/tools `==1.66.0` -> `==1.67.0`,
  codeql-action v4.39.5 -> v4.39.6; Python lockfiles regenerated without a
  broad transitive upgrade. Repo-specific update: Node.js 26.14.0 -> 26.15.0 in ux-tools.
  Full changelog review:
  [SDK v1.67.0 feature evaluation](research/sdk-v1.67.0-feature-evaluation.md).

- 2026-12-26: Dependency sweep. mcp `2.3.0` -> `2.4.1`, harden-runner `v2.24.0` -> `v2.24.1`, and Python lockfiles were regenerated with uv 0.14.0, including checker-visible transitive maintenance updates. Heavyweight external artifacts were downloaded and hash-verified before pinning. The dependency checker reports zero non-deferred outdated rows after the sweep. Full changelog review: [dependency sweep 2026-12-26](research/dependency-sweep-2026-12-26.md).
  Repo-specific updates: Ruby `json` `3.3.1` -> `3.3.2`.

- 2026-12-18: Dependency sweep. sdk/tools `==1.67.0` -> `==1.73.1`,
  uv `==0.13.13` -> `==0.14.0`, pytest-xdist `3.8.0` -> `3.9.0`,
  ruff `0.17.6` -> `0.17.8`, and codeql-action v4.39.6 -> v4.39.7.
  Python lockfiles were regenerated with uv 0.14.0, including checker-visible
  transitive maintenance updates.
  The dependency checkers now parse uv dry-run update lines from stderr as well
  as stdout because uv 0.14.0 emits those lines on stderr; this keeps the
  transitive-drift surface exhaustive.
  Full shared changelog review:
  [SDK v1.73.1 feature evaluation](research/sdk-v1.73.1-feature-evaluation.md).
  Repo-specific updates: IBM Semeru OpenJ9 JRE `27.0.1.0` -> `27.0.1.10`,
  mruby `4.1.0` -> `4.1.1`, Node.js `26.15.0` -> `26.15.1`, and Ruby `json`
  `3.2.0` -> `3.3.1`. mruby 4.1.1 is a security-only release for reachable
  memory-safety bugs; no bytecode format, host gem, or `mrbc` invocation change
  is adopted. Node 26.15.1 is a patch commit sweep with no CLI migration;
  bundled npm remains 11.21.3 with tar 7.5.22 and undici 6.29.1, so the npm
  patching remains necessary. Ruby json 3.3.0/3.3.1 fix frozen-state,
  generator, IO, nesting, stack-overflow, and exponent parsing edge cases;
  the JSON API and current compile pipeline need no change. The Semeru release
  metadata was re-verified as a runtime-only update; no JVM or launcher flags
  change.

2026-12-18 publish-cache hardening: the tools-image publish build now passes a
per-run `SECURITY_UPDATE_CACHE_BUSTER` build argument and the Dockerfile uses it
in the final apt security-refresh layer. This preserves cache reuse for heavy
toolchain/dependency layers while preventing a stale cached apt layer from
hiding security fixes that were published after the pinned base digest. Local
builds keep the deterministic `local` default.

2026-12-18 dependency-checker hardening: bundled npm package latest-version
selection now ignores prerelease versions instead of failing the whole lookup,
so a beta in a later major cannot hide stable patch drift in the pinned major.

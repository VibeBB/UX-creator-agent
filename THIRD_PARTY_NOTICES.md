# Third-Party Notices

`UX-creator-agent` is licensed under the BSD 3-Clause License (see
`LICENSE`). The `ux-tools` container image and development environment
bundle or invoke the third-party components below. All of them are used
as unmodified subprocesses or package-manager installs — none is
import-linked into `ux_creator` (per ADR-0004).

| Component | Version pin | License | Notes |
|---|---|---|---|
| Ruby | `ruby:4.0.10-slim-trixie` (digest-pinned) | Ruby License / BSD-2-Clause | Base image; DSL runtime |
| Debian 13 (trixie) packages | apt `graphviz`, `chromium`, `fonts-ipafont`, `fonts-noto-cjk`, `build-essential`, `bison`, `git`, `curl`, `ca-certificates`, `xz-utils` | various (GPL-family system tools, BSD, OFL, IPA Font License) | OS layer only |
| uv | `ghcr.io/astral-sh/uv:0.14.0` | Apache-2.0 / MIT | Python + package manager |
| CPython | 3.14.x via `uv python install` | PSF-2.0 | Agent runtime |
| IBM Semeru OpenJ9 JRE | `27.0.1.10` sha256-pinned tarball → `/opt/jre` | GPLv2 + Classpath Exception, EPL-2.0, Apache-2.0 (per component; see `license/` inside the JRE) | PlantUML runtime only — no linking |
| PlantUML MIT jar | `v1.2026.10` sha256-pinned → `/opt/plantuml/plantuml.jar` | MIT | Diagram renderer (subprocess) |
| Graphviz | Debian package | EPL-1.0 | PlantUML layout engine (`dot`) |
| Mermaid + mermaid-cli | `@mermaid-js/mermaid-cli@12.2.0` | MIT | Journey/statechart render (`mmdc`) |
| Chromium | Debian package | BSD-3-Clause | Puppeteer headless browser (`--no-sandbox` config committed) |
| Node.js | `v26.15.1` sha256-pinned tarball → `/usr/local` | MIT | mermaid-cli + npm runtime |
| brace-expansion (npm vendored patch) | `5.0.12` sha256-pinned registry tarball → `/usr/local/lib/node_modules/npm/node_modules` | MIT | Publish-gate fix for npm's vendored copy |
| undici (npm vendored patch) | `6.29.2` sha256-pinned registry tarball → `/usr/local/lib/node_modules/npm/node_modules` | MIT | Publish-gate fix for npm's vendored copy |
| tar (npm vendored patch) | `7.5.24` sha256-pinned registry tarball → `/usr/local/lib/node_modules/npm/node_modules` | BlueOak-1.0.0 | Publish-gate fix for npm's vendored copy |
| http-cache-semantics (npm vendored patch) | `4.3.0` sha256-pinned registry tarball → `/usr/local/lib/node_modules/npm/node_modules` | BSD-2-Clause | Cache-correctness fix for npm's vendored copy |
| mruby | `4.1.1` sha256-pinned tarball → `/opt/mruby` | MIT | `mruby`/`mrbc` for firmware-side UX checks |
| rubocop | `gem rubocop:1.93.0` | MIT | Ruby linter |
| minitest | `gem minitest:6.1.0` | MIT | Ruby test framework |
| pydantic | `>=2` via `uv.lock` | MIT | Contract models |
| mcp | `>=1.29,<2` via `uv.lock` | MIT | MCP server SDK |
| openhands-sdk / openhands-tools | `1.73.1` (sdk-check group) | MIT | Plugin-load verification only; explicitly excluded from the tools image export |
| fonts-ipafont / fonts-noto-cjk | Debian packages | IPA Font License / SIL OFL-1.1 | CJK glyphs in rendered SVG/PNG |

## Sources recorded in the image

The Dockerfile writes `SOURCE` files under `/usr/share/doc/` for each
manual install (semeru-jre, plantuml, mruby, node); apt/npm/gem components
carry their own metadata. Any addition to `docker/ux-tools.Dockerfile`
must add a row here and a license check in the build smoke where
practical.

## Workflow security lint tools

- zizmor 1.33.1: MIT; downloaded as the pinned PyPI wheel by workflow lint and
  run unmodified against `.github/workflows`.
- actionlint 1.7.12: MIT; downloaded as the pinned release tarball by workflow
  lint and run unmodified against `.github/workflows`.

ARG UV_VERSION=0.14.0
ARG UV_DIGEST=sha256:63f073253f2826c7776cfd6072c08003422c4ada0ed87c7edc734ad2358f2c7f
FROM ghcr.io/astral-sh/uv:${UV_VERSION}@${UV_DIGEST} AS uv

# ruby:4.0.10-slim-trixie — Debian 13 with Ruby 4.0.10 (YJIT+ZJIT).
FROM ruby:4.0.10-slim-trixie@sha256:a8dbaa17068941812c9eeee3cfccf8ee4e46ca862eb70edf12659bc261b49f57

ARG DEBIAN_FRONTEND=noninteractive
ARG UV_VERSION=0.14.0
ARG IMAGE_REVISION=unknown
ARG SEMERU_JRE_VERSION=27.0.1.10
ARG SEMERU_JRE_SHA256=79db24bf0c3f2fd2b3e44190c0ef67f8f74fdc6bae6c84af33be45901d5f5cd8
ARG PLANTUML_VERSION=1.2026.10
ARG PLANTUML_SHA256=30a66b81a16127fd3ec560992f31964fe9ae3f1233c614ef4558a4558a21489e
ARG MRUBY_VERSION=4.1.1
ARG MRUBY_SHA256=6cda5e4653568443f92006a0e46febd746098bd789ebac1feafa2498b953f299
ARG NODE_VERSION=26.15.1
# sha256 of https://nodejs.org/dist/v26.15.1/node-v26.15.1-linux-x64.tar.xz
ARG NODE_SHA256=382e7f8a496c242fcfa2063d23d7904cb5b0629a6cb059e26548f047511e41ae
# Node bundles npm's transitive dependencies;
# patched in place below from sha256-verified registry tarballs.
ARG BRACE_EXPANSION_VERSION=5.0.12
# sha256 of https://registry.npmjs.org/brace-expansion/-/brace-expansion-5.0.12.tgz
ARG BRACE_EXPANSION_SHA256=ef8448ec78f20b692f04fa6d01f39b5ab34c66404bea3429f5a39c6c9e0be8b4
ARG UNDICI_VERSION=6.29.2
# sha256 of https://registry.npmjs.org/undici/-/undici-6.29.2.tgz
ARG UNDICI_SHA256=34fa0efc6d579df3d7519bdcd17ada0d9f5dfe5f655b76481a2bd5c9e43e76fb
# npm's vendored tar 7.x line remains ABI/API-compatible with npm; tar 8
# removes the callback/Node-stream API npm and pacote use.
ARG TAR_VERSION=7.5.24
# sha256 of https://registry.npmjs.org/tar/-/tar-7.5.24.tgz
ARG TAR_SHA256=c6720e7bb10839d1bc01261741b12ec0e5f46d16f15f5e5691ce6bae561d85f6
ARG HTTP_CACHE_SEMANTICS_VERSION=4.3.0
# sha256 of https://registry.npmjs.org/http-cache-semantics/-/http-cache-semantics-4.3.0.tgz
ARG HTTP_CACHE_SEMANTICS_SHA256=d75e1e6a11587954da5e2f0e2b5c4b397a16d28cc2f7bdf64e9027fc2fe593ee
ARG MERMAID_CLI_VERSION=12.2.0
# sha256 of https://registry.npmjs.org/@mermaid-js/mermaid-cli/-/mermaid-cli-12.2.0.tgz
ARG MERMAID_CLI_SHA256=5aea6d89f3c54cfdff969430e1bcdc0212459806d74fd450d4a36d3144869a3b
ARG RUBOCOP_VERSION=1.93.0
ARG MINITEST_VERSION=6.1.0
ARG JSON_VERSION=3.3.2

# Fail the build when the left side of a verification pipe (curl|sha256sum)
# breaks instead of silently passing the right side.
SHELL ["/bin/bash", "-o", "pipefail", "-c"]

ENV DEBIAN_FRONTEND=noninteractive
ENV UV_PYTHON_INSTALL_DIR=/opt/uv-python
ENV JAVA_HOME=/opt/jre
ENV PLANTUML_JAR=/opt/plantuml/plantuml.jar
ENV PUPPETEER_EXECUTABLE_PATH=/usr/bin/chromium
ENV PUPPETEER_SKIP_DOWNLOAD=true
ENV PUPPETEER_CONFIG=/opt/ux/docker/puppeteer-config.json
ENV PATH="/opt/mruby/bin:/opt/jre/bin:/usr/local/bundle/bin:/opt/ux/.venv/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"
# Keep runtime bytecode caches out of the root-owned /opt/ux tree so the
# non-root `ux` user does not need write access to the sources.
ENV PYTHONPYCACHEPREFIX=/tmp/ux-pycache

LABEL org.opencontainers.image.source="https://github.com/VibeBB/UX-creator-agent" \
      org.opencontainers.image.licenses="BSD-3-Clause" \
      org.opencontainers.image.revision="${IMAGE_REVISION}" \
      ux.uv.version="${UV_VERSION}" \
      ux.semeru.version="${SEMERU_JRE_VERSION}" \
      ux.plantuml.version="${PLANTUML_VERSION}" \
      ux.mruby.version="${MRUBY_VERSION}" \
      ux.node.version="${NODE_VERSION}" \
      ux.mermaid-cli.version="${MERMAID_CLI_VERSION}"

COPY --from=uv /uv /uvx /usr/local/bin/

# apt resilience: Acquire::Retries covers single fetches, not a mirror that
# is down for minutes (archive.ubuntu.com outage killed several builds).
# Retry the whole update+install round with bounded backoff.
RUN for attempt in 1 2 3 4 5; do \
        apt-get -o Acquire::Retries=5 -o Acquire::http::Timeout=30 -o Acquire::https::Timeout=30 update \
        && apt-get -o Acquire::Retries=5 -o Acquire::http::Timeout=30 -o Acquire::https::Timeout=30 install --no-install-recommends -y \
            ca-certificates \
            curl \
            git \
            graphviz \
            fontconfig \
            fonts-ipafont \
            fonts-noto-cjk \
            build-essential \
            bison \
            chromium \
            xz-utils \
            # Ships in the digest-pinned base image; listed so apt upgrades it to
            # the security build (CVE-2026-103111, fixed in 10.46-1~deb13u3).
            libpcre2-8-0 \
            # Same pattern for openssl: the pinned base ships 3.5.7-1~deb13u2,
            # deb13u3 fixes CVE-2026-75804 and CVE-2026-84782.
            libssl3t64 \
            openssl \
            openssl-provider-legacy \
        # Apply every Debian security fix published after the pinned base
        # digest so the publish Trivy gate cannot trip on fixable findings
        # (apt always pulls the latest published fix).
        && apt-get -o Acquire::Retries=5 -o Acquire::http::Timeout=30 -o Acquire::https::Timeout=30 upgrade -y --no-install-recommends \
        && rm -rf /var/lib/apt/lists/* \
        && break; \
        [ "$attempt" = 5 ] && exit 1; \
        echo "::warning::apt update+install attempt ${attempt} failed; retrying"; \
        sleep $((attempt * 30)); \
    done

# Node.js official tarball — Debian trixie ships nodejs 20.x, which blocks
# mermaid-cli 12 (needs Node >=22.13). Installed from a sha256-verified
# nodejs.org tarball, the same verified-download pattern as the other tools.
# Provides /usr/local/bin/{node,npm,npx,corepack} (npm is bundled).
RUN curl --fail --location --silent --show-error \
        --retry 8 --retry-delay 20 --retry-max-time 600 --retry-all-errors \
        --output /tmp/node.tar.xz \
        "https://nodejs.org/dist/v${NODE_VERSION}/node-v${NODE_VERSION}-linux-x64.tar.xz" \
    && echo "${NODE_SHA256}  /tmp/node.tar.xz" | sha256sum --check \
    && tar -xJf /tmp/node.tar.xz -C /usr/local --strip-components=1 --no-same-owner \
    && rm -f /tmp/node.tar.xz \
    && node --version | grep -F "v${NODE_VERSION}" \
    && npm --version \
    && mkdir -p /usr/share/doc/node \
    && printf '%s\n' \
        "source=https://nodejs.org/dist/v${NODE_VERSION}/node-v${NODE_VERSION}-linux-x64.tar.xz" \
        "version=v${NODE_VERSION}" \
        > /usr/share/doc/node/SOURCE

# Patch npm's vendored dependencies in place: the bundled npm ships
# vulnerable brace-expansion (CVE-2026-102276, CVE-2026-102278),
# undici (CVE-2026-109383, CVE-2026-109869, CVE-2026-87018), tar, and
# http-cache-semantics copies; the publish Trivy gate counts them as
# fixable findings. These pins follow
# npm's bundled tree (patch-level bumps within its vendored majors), not
# upstream latest — drop this block once NODE_VERSION's npm vendors the
# fixed versions.
RUN npm_root=/usr/local/lib/node_modules/npm/node_modules \
    && curl --fail --location --silent --show-error \
        --retry 8 --retry-delay 20 --retry-max-time 600 --retry-all-errors \
        --output /tmp/brace-expansion.tgz \
        "https://registry.npmjs.org/brace-expansion/-/brace-expansion-${BRACE_EXPANSION_VERSION}.tgz" \
    && echo "${BRACE_EXPANSION_SHA256}  /tmp/brace-expansion.tgz" | sha256sum --check \
    && rm -rf "${npm_root}/brace-expansion" \
    && mkdir -p "${npm_root}/brace-expansion" \
    && tar -xzf /tmp/brace-expansion.tgz -C "${npm_root}/brace-expansion" --strip-components=1 \
    && curl --fail --location --silent --show-error \
        --retry 8 --retry-delay 20 --retry-max-time 600 --retry-all-errors \
        --output /tmp/undici.tgz \
        "https://registry.npmjs.org/undici/-/undici-${UNDICI_VERSION}.tgz" \
    && echo "${UNDICI_SHA256}  /tmp/undici.tgz" | sha256sum --check \
    && rm -rf "${npm_root}/undici" \
    && mkdir -p "${npm_root}/undici" \
    && tar -xzf /tmp/undici.tgz -C "${npm_root}/undici" --strip-components=1 \
    && curl --fail --location --silent --show-error \
        --retry 8 --retry-delay 20 --retry-max-time 600 --retry-all-errors \
        --output /tmp/node-tar.tgz \
        "https://registry.npmjs.org/tar/-/tar-${TAR_VERSION}.tgz" \
    && echo "${TAR_SHA256}  /tmp/node-tar.tgz" | sha256sum --check \
    && rm -rf "${npm_root}/tar" \
    && mkdir -p "${npm_root}/tar" \
    && tar -xzf /tmp/node-tar.tgz -C "${npm_root}/tar" --strip-components=1 \
    && curl --fail --location --silent --show-error \
        --retry 8 --retry-delay 20 --retry-max-time 600 --retry-all-errors \
        --output /tmp/http-cache-semantics.tgz \
        "https://registry.npmjs.org/http-cache-semantics/-/http-cache-semantics-${HTTP_CACHE_SEMANTICS_VERSION}.tgz" \
    && echo "${HTTP_CACHE_SEMANTICS_SHA256}  /tmp/http-cache-semantics.tgz" | sha256sum --check \
    && rm -rf "${npm_root}/http-cache-semantics" \
    && mkdir -p "${npm_root}/http-cache-semantics" \
    && tar -xzf /tmp/http-cache-semantics.tgz -C "${npm_root}/http-cache-semantics" --strip-components=1 \
    && rm -f /tmp/brace-expansion.tgz /tmp/undici.tgz /tmp/node-tar.tgz /tmp/http-cache-semantics.tgz \
    && grep -F "\"version\": \"${BRACE_EXPANSION_VERSION}\"" "${npm_root}/brace-expansion/package.json" \
    && grep -F "\"version\": \"${UNDICI_VERSION}\"" "${npm_root}/undici/package.json" \
    && grep -F "\"version\": \"${TAR_VERSION}\"" "${npm_root}/tar/package.json" \
    && grep -F "\"version\": \"${HTTP_CACHE_SEMANTICS_VERSION}\"" "${npm_root}/http-cache-semantics/package.json" \
    && npm --version

# Install mermaid-cli from the registry tarball so the fetch is
# sha256-verified like every other external download in this image.
RUN curl --fail --location --silent --show-error \
        --retry 8 --retry-delay 20 --retry-max-time 600 --retry-all-errors \
        --output /tmp/mermaid-cli.tgz \
        "https://registry.npmjs.org/@mermaid-js/mermaid-cli/-/mermaid-cli-${MERMAID_CLI_VERSION}.tgz" \
    && echo "${MERMAID_CLI_SHA256}  /tmp/mermaid-cli.tgz" | sha256sum --check \
    && npm install -g /tmp/mermaid-cli.tgz \
    && rm -f /tmp/mermaid-cli.tgz \
    && mmdc --version

# IBM Semeru OpenJ9 JRE (for PlantUML) — same verified pattern as
# electrical-circuit-agent's circuit-tools image.
RUN mkdir -p /opt/jre \
    && curl --fail --location --silent --show-error \
        --retry 8 --retry-delay 20 --retry-max-time 600 --retry-all-errors \
        --output /tmp/semeru-jre.tar.gz \
        "https://github.com/ibmruntimes/semeru27-binaries/releases/download/jdk-${SEMERU_JRE_VERSION}/ibm-semeru-open-jre_x64_linux_${SEMERU_JRE_VERSION}.tar.gz" \
    && echo "${SEMERU_JRE_SHA256}  /tmp/semeru-jre.tar.gz" | sha256sum --check \
    && tar -xzf /tmp/semeru-jre.tar.gz -C /opt/jre --strip-components=1 \
    && rm -f /tmp/semeru-jre.tar.gz \
    && command -v java | grep -E '^/opt/jre/bin/java$' \
    && java -version 2>&1 | grep -q 'Eclipse OpenJ9 VM' \
    && java -version 2>&1 | grep -F "IBM Semeru Runtime Open Edition ${SEMERU_JRE_VERSION}" \
    && mkdir -p /usr/share/doc/semeru-jre \
    && printf '%s\n' \
        "source=https://github.com/ibmruntimes/semeru27-binaries" \
        "version=jdk-${SEMERU_JRE_VERSION}" \
        > /usr/share/doc/semeru-jre/SOURCE

# PlantUML MIT jar (GitHub releases; Maven Central rate-limits CI).
RUN mkdir -p /opt/plantuml \
    && curl --fail --location --silent --show-error \
        --retry 8 --retry-delay 20 --retry-max-time 600 --retry-all-errors \
        --output /opt/plantuml/plantuml.jar \
        "https://github.com/plantuml/plantuml/releases/download/v${PLANTUML_VERSION}/plantuml-mit-${PLANTUML_VERSION}.jar" \
    && echo "${PLANTUML_SHA256}  /opt/plantuml/plantuml.jar" | sha256sum --check \
    && java -jar /opt/plantuml/plantuml.jar -version 2>&1 | grep -F "PlantUML" \
    && mkdir -p /usr/share/doc/plantuml \
    && curl --fail --location --silent --show-error \
        --retry 8 --retry-delay 20 --retry-max-time 600 --retry-all-errors \
        --output /usr/share/doc/plantuml/LICENSE \
        "https://raw.githubusercontent.com/plantuml/plantuml/v${PLANTUML_VERSION}/LICENSE" \
    && printf '%s\n' \
        "source=https://github.com/plantuml/plantuml (mit jar)" \
        "version=v${PLANTUML_VERSION}" \
        > /usr/share/doc/plantuml/SOURCE

# mruby built from the pinned source tarball (embedded-firmware UX checks).
RUN curl --fail --location --silent --show-error \
        --retry 8 --retry-delay 20 --retry-max-time 600 --retry-all-errors \
        --output /tmp/mruby.tar.gz \
        "https://github.com/mruby/mruby/releases/download/${MRUBY_VERSION}/mruby-${MRUBY_VERSION}.tar.gz" \
    && echo "${MRUBY_SHA256}  /tmp/mruby.tar.gz" | sha256sum --check \
    && tar -xzf /tmp/mruby.tar.gz -C /tmp \
    && ruby -C"/tmp/mruby-${MRUBY_VERSION}" ./minirake -j"$(nproc)" \
    && mkdir -p /opt/mruby/bin \
    && install -m 0755 \
        "/tmp/mruby-${MRUBY_VERSION}/build/host/bin/mruby" \
        "/tmp/mruby-${MRUBY_VERSION}/build/host/bin/mrbc" \
        "/tmp/mruby-${MRUBY_VERSION}/build/host/bin/mirb" \
        /opt/mruby/bin/ \
    && mruby --version | grep -F "mruby" \
    && rm -rf "/tmp/mruby-${MRUBY_VERSION}" /tmp/mruby.tar.gz \
    && mkdir -p /usr/share/doc/mruby \
    && printf '%s\n' \
        "source=https://github.com/mruby/mruby" \
        "version=${MRUBY_VERSION}" \
        > /usr/share/doc/mruby/SOURCE

# The base image ships json 2.18.0 as a default gem (CVE-2026-33210). Install
# the fixed release, then remove every 2.18.0 trace — the default gemspec that
# Trivy flags plus the stdlib copies that would otherwise shadow the update.
RUN rm -f /usr/local/lib/ruby/gems/*/specifications/default/json-*.gemspec \
    && rm -rf /usr/local/lib/ruby/gems/*/gems/json-* \
              /usr/local/lib/ruby/*/json.rb \
              /usr/local/lib/ruby/*/json \
              /usr/local/lib/ruby/*/x86_64-linux/json \
    && gem install "json:${JSON_VERSION}" --no-document \
    && gem install "rubocop:${RUBOCOP_VERSION}" "minitest:${MINITEST_VERSION}" --no-document \
    && rubocop --version | grep -F "${RUBOCOP_VERSION}" \
    && ruby -rjson -e 'exit 1 unless JSON::VERSION == ENV.fetch("JSON_VERSION")'

# The uv-managed CPython bundles pip with vendored copies of urllib3,
# msgpack, and setuptools that nothing in the image invokes — dependencies
# install via uv and the shipped venv is pip-less — so strip the payload
# instead of shipping unused vulnerable vendored packages.
RUN uv python install 3.14 \
    && rm -rf /opt/uv-python/bin/pip* \
              /opt/uv-python/cpython-*/bin/pip* \
              /opt/uv-python/cpython-*/lib/python3.*/site-packages/pip \
              /opt/uv-python/cpython-*/lib/python3.*/site-packages/pip-*.dist-info \
              /opt/uv-python/cpython-*/lib/python3.*/ensurepip \
              /root/.cache/uv \
    && uv venv --python 3.14 /opt/ux/.venv

COPY pyproject.toml uv.lock /opt/ux/
COPY src /opt/ux/src
COPY plugins/ux /opt/ux/plugins/ux
COPY ruby /opt/ux/ruby
COPY scripts/e2e_authoring.py /opt/ux/scripts/e2e_authoring.py
COPY scripts/check_ruby_dsl.py /opt/ux/scripts/check_ruby_dsl.py
COPY examples /opt/ux/examples
COPY docker/puppeteer-config.json /opt/ux/docker/puppeteer-config.json

WORKDIR /opt/ux

RUN uv export --frozen --no-dev --no-group sdk-check --no-emit-project --format requirements-txt \
        --output-file /tmp/ux-requirements.txt \
    && uv pip install --python /opt/ux/.venv/bin/python \
        --requirement /tmp/ux-requirements.txt \
    && uv pip install --python /opt/ux/.venv/bin/python --no-deps /opt/ux \
    && python -c "import ux_creator, pydantic; print(ux_creator.__version__)" \
    && python -m ux_creator doctor \
    && rm -f /tmp/ux-requirements.txt

# Tighten the login.defs umask to 027 (Lynis AUTH-9328): the image has no
# interactive users, so files created at runtime stay group-readable only.
RUN printf 'UMASK 027\n' >> /etc/login.defs

RUN if ! getent group ux >/dev/null; then groupadd ux; fi \
    && if getent passwd 1000 >/dev/null; then \
         existing="$(getent passwd 1000 | cut -d: -f1)"; \
         if [ "$existing" != ux ]; then usermod --login ux --gid ux "$existing"; fi; \
         usermod --home /home/ux ux; \
       else \
         useradd --uid 1000 --gid ux --create-home --shell /bin/bash ux; \
       fi \
    && mkdir -p /home/ux/.cache \
    && chown -R ux:ux /home/ux


# Refresh apt security fixes after the heavy dependency layers. The publish
# workflow passes a per-run cache buster so this intentionally cheap layer
# cannot reuse a stale cached apt archive state.
ARG SECURITY_UPDATE_CACHE_BUSTER=local
RUN : "${SECURITY_UPDATE_CACHE_BUSTER}" \
    && for attempt in 1 2 3 4 5; do \
        apt-get -o Acquire::Retries=5 -o Acquire::http::Timeout=30 -o Acquire::https::Timeout=30 update \
        && apt-get -o Acquire::Retries=5 -o Acquire::http::Timeout=30 -o Acquire::https::Timeout=30 upgrade -y --no-install-recommends \
        && rm -rf /var/lib/apt/lists/* \
        && break; \
        [ "$attempt" = 5 ] && exit 1; \
        echo "::warning::apt security-refresh attempt ${attempt} failed; retrying"; \
        sleep $((attempt * 30)); \
    done

USER ux

# Build-time smoke: ruby DSL -> contract -> author -> gates pass; mruby,
# mermaid-cli and plantuml verified end to end.
RUN ruby /opt/ux/ruby/bin/ux-dsl /opt/ux/examples/smart-kettle/smart-kettle.ux.rb \
      > /tmp/smart-kettle.ux.json \
    && diff -u /opt/ux/examples/smart-kettle/smart-kettle.ux.json /tmp/smart-kettle.ux.json \
    && python /opt/ux/scripts/e2e_authoring.py \
      --contract /opt/ux/examples/smart-kettle/smart-kettle.ux.json \
      --out /tmp/smoke-out --render \
    && python - <<'PY'
import json
report = json.load(open("/tmp/smoke-out/ux-report.json", encoding="utf-8"))
assert report["verdict"] == "pass", report
print("image smoke check: verdict pass")
PY

RUN ruby -w -c /opt/ux/ruby/lib/ux_dsl.rb \
    && rubocop --config /opt/ux/ruby/.rubocop.yml /opt/ux/ruby \
    && ruby -I /opt/ux/ruby/lib /opt/ux/ruby/test/ux_dsl_test.rb \
    && printf 'class Smoke; def ok? = true; end\n' > /tmp/smoke.rb \
    && mrbc -c /tmp/smoke.rb \
    && printf 'journey\n  title smoke\n  section s\n    t: 5: user\n' > /tmp/smoke.mmd \
    && mmdc -i /tmp/smoke.mmd -o /tmp/smoke.svg -b transparent -p /opt/ux/docker/puppeteer-config.json \
    && test -s /tmp/smoke.svg \
    && java -jar /opt/plantuml/plantuml.jar -testdot \
    && printf '@startuml\n[*] --> a\na --> b : go\nb --> [*]\n@enduml\n' > /tmp/smoke.puml \
    && java -jar /opt/plantuml/plantuml.jar -tsvg -output /tmp /tmp/smoke.puml \
    && test -s /tmp/smoke.svg \
    && rm -rf /tmp/smoke*

# CIS Docker DS-0026: the image is a batch CLI, not a long-running service —
# mark the absence of a probe explicitly instead of leaving it undefined.
HEALTHCHECK NONE

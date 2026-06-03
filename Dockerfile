# ╔═══════════════════════════════════════════════════════════════════╗
# ║  UniClaw — Multi-stage Dockerfile                              ║
# ║  Targets: vehicle-service, test, rust-test, zeroclaw              ║
# ╚═══════════════════════════════════════════════════════════════════╝

# ── Vehicle API Service ────────────────────────────────────────────────

FROM python:3.14-slim AS vehicle-service

# Pin UID/GID to 999 so volume-mounted files created by earlier builds
# remain accessible after image rebuilds (avoids PermissionError on /app/data).
RUN groupadd -r -g 999 vehicle && useradd -r -u 999 -g vehicle -d /app vehicle

WORKDIR /app

# Install from the fully-hashed lockfile so every wheel is verified against a
# known digest (supply-chain integrity). requirements.lock is regenerated from
# requirements.txt via pip-compile --generate-hashes; CI fails on drift.
COPY requirements.lock ./
RUN pip install --no-cache-dir --require-hashes -r requirements.lock

COPY src/uniclaw/ uniclaw/
COPY src/providers/ providers/
COPY entrypoint.py ./

RUN mkdir -p /app/data && chown -R vehicle:vehicle /app

USER vehicle

EXPOSE 8100

HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8100/health')"

CMD ["python", "entrypoint.py"]

# ── Test runner (extends vehicle-service) ──────────────────────────────

FROM vehicle-service AS test

USER root
RUN pip install --no-cache-dir pytest httpx pytest-asyncio pytest-cov pytest-xdist "ruff>=0.8.0" \
    "ask-sdk-core>=1.19.0" "ask-sdk-webservice-support>=1.3.0" "slowapi>=0.1.9"
COPY pyproject.toml ./
COPY --chown=vehicle:vehicle tests/ tests/
COPY --chown=vehicle:vehicle extensions/ extensions/
COPY --chown=vehicle:vehicle setup.sh ./
COPY --chown=vehicle:vehicle zeroclaw/entrypoint.sh zeroclaw/entrypoint.sh
COPY --chown=vehicle:vehicle zeroclaw/whatsapp_chat_filter.patch zeroclaw/whatsapp_chat_filter.patch
COPY --chown=vehicle:vehicle zeroclaw/stunnel.conf zeroclaw/stunnel.conf
COPY --chown=vehicle:vehicle zeroclaw/SOUL.md.tmpl zeroclaw/SOUL.md.tmpl
COPY --chown=vehicle:vehicle zeroclaw/config.base.toml.tmpl zeroclaw/config.base.toml.tmpl
COPY --chown=vehicle:vehicle Dockerfile ./
COPY --chown=vehicle:vehicle docker-compose.yml ./
COPY --chown=vehicle:vehicle scripts/ scripts/
COPY --chown=vehicle:vehicle install-local.sh ./

ENV PYTHONPATH="/app:${PYTHONPATH}"

USER vehicle

CMD ["pytest", "-v", "--cov=uniclaw", "--cov=providers", "--cov=extensions", "--cov-report=term-missing", "tests/"]

# ── Rust Desktop Tests ────────────────────────────────────────────────

FROM rust:1.95-slim AS rust-test

RUN apt-get update && apt-get install -y --no-install-recommends \
    pkg-config libssl-dev libwebkit2gtk-4.1-dev libgtk-3-dev \
    libsoup-3.0-dev libjavascriptcoregtk-4.1-dev librsvg2-dev \
    libappindicator3-dev patchelf \
    && rm -rf /var/lib/apt/lists/*

RUN rustup component add llvm-tools-preview
RUN cargo install cargo-llvm-cov --locked

RUN groupadd -r rusttest && useradd -r -g rusttest -d /app -m rusttest

WORKDIR /app
COPY --chown=rusttest:rusttest desktop/src-tauri/ ./

# Tauri build.rs expects ../dist relative to src-tauri and resource files at ../../
RUN mkdir -p /dist && echo '<html></html>' > /dist/index.html \
    && touch /docker-compose.yml /Dockerfile /LICENSE-MIT \
    && echo '# stub' > /.env.example \
    && chown -R rusttest:rusttest /dist

# Pre-fetch dependencies and compile them as root, then fix ownership
RUN cargo fetch && cargo test --no-run 2>/dev/null || true
RUN chown -R rusttest:rusttest /usr/local/cargo/registry /app/target

USER rusttest

CMD ["cargo", "test"]

# ── ZeroClaw builder (Rust compilation) ──────────────────────────────

FROM rust:1.95-slim AS zeroclaw-builder

ARG ZEROCLAW_REPO=https://github.com/zeroclaw-labs/zeroclaw.git
ARG ZEROCLAW_COMMIT=09a5f7a4bb0738162bc9f0a34172d44775e505d7

RUN apt-get update && apt-get install -y --no-install-recommends \
    pkg-config libssl-dev libsqlite3-dev protobuf-compiler git lld \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /build
RUN git init . \
    && git remote add origin ${ZEROCLAW_REPO} \
    && git fetch --depth 1 origin ${ZEROCLAW_COMMIT} \
    && git checkout --detach ${ZEROCLAW_COMMIT} \
    && test "$(git rev-parse HEAD)" = "${ZEROCLAW_COMMIT}"

# Pre-compile all external dependencies using a stub main.rs.
# This layer is keyed on ZEROCLAW_COMMIT: the expensive 300-crate Rust compile
# runs once and is then served from the GHA layer cache on every subsequent
# push. Only zeroclaw's own crates recompile (fast, ~2-5 min) on patch changes.
RUN printf 'fn main() {}' > src/main.rs
# Use lld linker to reduce peak linker memory. Limit to -j2 to cap memory
# during parallel compilation. Requires Docker Desktop memory >= 10GB.
RUN RUSTFLAGS="-C link-arg=-fuse-ld=lld" cargo build --release --features whatsapp-web -j2

# Restore real source, apply the WhatsApp chat-filter patch, wipe zeroclaw's own
# fingerprints so Cargo recompiles only those crates, then do the final link.
# All 300+ external dep artifacts from the layer above are reused unchanged.
# Patch: Filter WhatsApp messages by chat JID (WHATSAPP_ALLOWED_CHAT env var)
# Stored as a versioned patch file — update zeroclaw/whatsapp_chat_filter.patch if upstream changes.
COPY zeroclaw/whatsapp_chat_filter.patch /tmp/
RUN git checkout -- . \
    && git apply --3way /tmp/whatsapp_chat_filter.patch \
    && rm /tmp/whatsapp_chat_filter.patch \
    && find target/release -maxdepth 3 \
         \( -path '*/deps/zeroclaw*' \
            -o -path '*/.fingerprint/zeroclaw*' \
            -o -path '*/incremental/zeroclaw*' \) \
         -delete \
    && RUSTFLAGS="-C link-arg=-fuse-ld=lld" cargo build --release --features whatsapp-web -j2

# ── ZeroClaw runtime ────────────────────────────────────────────────

FROM debian:trixie-slim AS zeroclaw

RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates libssl3 libsqlite3-0 curl gettext-base jq \
    python3 python3-cryptography \
    && rm -rf /var/lib/apt/lists/*

COPY --from=zeroclaw-builder /build/target/release/zeroclaw /usr/local/bin/zeroclaw

RUN groupadd -r zeroclaw && useradd -r -g zeroclaw -d /home/zeroclaw -m zeroclaw

RUN mkdir -p /home/zeroclaw/.zeroclaw/state /home/zeroclaw/.zeroclaw/workspace /app/src \
    && chown -R zeroclaw:zeroclaw /home/zeroclaw

# Copy uniclaw package for on-the-fly decryption (secrets never written to disk)
COPY src/uniclaw/ /app/src/uniclaw/
COPY zeroclaw/entrypoint.py /entrypoint.py
COPY zeroclaw/entrypoint.sh /entrypoint.sh

RUN chmod +x /entrypoint.py /entrypoint.sh

USER zeroclaw

ENTRYPOINT ["/entrypoint.py"]
CMD ["daemon"]

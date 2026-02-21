# ╔═══════════════════════════════════════════════════════════════════╗
# ║  EV9 Automation — Multi-stage Dockerfile                        ║
# ║  Targets: kia-service, zeroclaw, test                           ║
# ╚═══════════════════════════════════════════════════════════════════╝

# ── Kia API Service ──────────────────────────────────────────────────

FROM python:3.12-slim AS kia-service

RUN groupadd -r kia && useradd -r -g kia -d /app kia

WORKDIR /app

COPY kia-service/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY kia-service/kia_service/ kia_service/

RUN mkdir -p /app/data && chown -R kia:kia /app

USER kia

EXPOSE 8100

HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8100/health')"

CMD ["uvicorn", "kia_service.main:app", "--host", "0.0.0.0", "--port", "8100", "--log-level", "info"]

# ── Test runner (extends kia-service) ────────────────────────────────

FROM kia-service AS test

USER root
RUN pip install --no-cache-dir pytest httpx pytest-asyncio
COPY kia-service/pyproject.toml ./
COPY --chown=kia:kia kia-service/tests/ tests/
USER kia

CMD ["pytest", "-v", "tests/"]

# ── ZeroClaw builder (Rust compilation) ──────────────────────────────

FROM rust:1.93-slim AS zeroclaw-builder

RUN apt-get update && apt-get install -y --no-install-recommends \
    pkg-config libssl-dev libsqlite3-dev protobuf-compiler git \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /build
RUN git clone --depth 1 https://github.com/zeroclaw-labs/zeroclaw.git .

# Upstream source patches (required for compilation)
RUN sed -i '662,769d' src/providers/reliable.rs \
    && sed -i '42i\        #[cfg(feature = "memory-postgres")]' src/memory/cli.rs \
    && sed -i '56a\        #[cfg(not(feature = "memory-postgres"))]\n        MemoryBackendKind::Postgres => {\n            bail!("postgres memory backend requires the memory-postgres feature");\n        }' src/memory/cli.rs \
    && sed -i 's/futures::future::join_all/futures_util::future::join_all/g' \
       src/agent/agent.rs src/agent/loop_.rs

RUN cargo build --release --features whatsapp-web

# ── ZeroClaw runtime ────────────────────────────────────────────────

FROM debian:trixie-slim AS zeroclaw

RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates libssl3 libsqlite3-0 curl gettext-base \
    && rm -rf /var/lib/apt/lists/*

COPY --from=zeroclaw-builder /build/target/release/zeroclaw /usr/local/bin/zeroclaw

RUN mkdir -p /root/.zeroclaw/state /root/.zeroclaw/workspace

COPY zeroclaw/entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh

ENTRYPOINT ["/entrypoint.sh"]
CMD ["daemon"]

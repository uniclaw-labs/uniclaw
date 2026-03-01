# ╔═══════════════════════════════════════════════════════════════════╗
# ║  UniClaw — Multi-stage Dockerfile                              ║
# ║  Targets: vehicle-service, zeroclaw, test                        ║
# ╚═══════════════════════════════════════════════════════════════════╝

# ── Vehicle API Service ────────────────────────────────────────────────

FROM python:3.12-slim AS vehicle-service

RUN groupadd -r vehicle && useradd -r -g vehicle -d /app vehicle

WORKDIR /app

COPY vehicle-service/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY vehicle-service/vehicle_service/ vehicle_service/

RUN mkdir -p /app/data && chown -R vehicle:vehicle /app

USER vehicle

EXPOSE 8100

HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8100/health')"

CMD ["uvicorn", "vehicle_service.main:app", "--host", "0.0.0.0", "--port", "8100", "--log-level", "info"]

# ── Test runner (extends vehicle-service) ──────────────────────────────

FROM vehicle-service AS test

USER root
RUN pip install --no-cache-dir pytest httpx pytest-asyncio
COPY vehicle-service/pyproject.toml ./
COPY --chown=vehicle:vehicle vehicle-service/tests/ tests/
USER vehicle

CMD ["pytest", "-v", "tests/"]

# ── ZeroClaw builder (Rust compilation) ──────────────────────────────

FROM rust:1.93-slim AS zeroclaw-builder

RUN apt-get update && apt-get install -y --no-install-recommends \
    pkg-config libssl-dev libsqlite3-dev protobuf-compiler git \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /build
RUN git clone --depth 1 https://github.com/zeroclaw-labs/zeroclaw.git .

# Patch: Filter WhatsApp messages by chat JID (WHATSAPP_ALLOWED_CHAT env var)
RUN sed -i '271i\                                // Chat JID filter (env: WHATSAPP_ALLOWED_CHAT)\n                                if let Ok(allowed_chat) = std::env::var("WHATSAPP_ALLOWED_CHAT") {\n                                    if !allowed_chat.is_empty() \&\& !chat.contains(\&allowed_chat) {\n                                        tracing::debug!("Skipping message in chat {} (filter: {})", chat, allowed_chat);\n                                        return;\n                                    }\n                                }' src/channels/whatsapp_web.rs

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

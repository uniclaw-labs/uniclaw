# ╔═══════════════════════════════════════════════════════════════════╗
# ║  UniClaw — Multi-stage Dockerfile                              ║
# ║  Targets: vehicle-service, zeroclaw, test                        ║
# ╚═══════════════════════════════════════════════════════════════════╝

# ── Vehicle API Service ────────────────────────────────────────────────

FROM python:3.12-slim AS vehicle-service

RUN groupadd -r vehicle && useradd -r -g vehicle -d /app vehicle

WORKDIR /app

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY src/uniclaw/ uniclaw/
COPY src/providers/ providers/

RUN mkdir -p /app/data && chown -R vehicle:vehicle /app

USER vehicle

EXPOSE 8100

HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://localhost:8100/health')"

CMD ["uvicorn", "uniclaw.main:app", "--host", "0.0.0.0", "--port", "8100", "--log-level", "info"]

# ── Test runner (extends vehicle-service) ──────────────────────────────

FROM vehicle-service AS test

USER root
RUN pip install --no-cache-dir pytest httpx pytest-asyncio pytest-cov \
    ask-sdk-core>=1.19.0 ask-sdk-webservice-support>=1.4.0 slowapi>=0.1.9
COPY pyproject.toml ./
COPY --chown=vehicle:vehicle tests/ tests/
COPY --chown=vehicle:vehicle extensions/ extensions/
COPY --chown=vehicle:vehicle setup.sh ./
COPY --chown=vehicle:vehicle zeroclaw/entrypoint.sh zeroclaw/entrypoint.sh

ENV PYTHONPATH="/app:${PYTHONPATH}"

USER vehicle

CMD ["pytest", "-v", "--cov=uniclaw", "--cov=providers", "--cov=extensions", "--cov-report=term-missing", "tests/"]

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

RUN groupadd -r zeroclaw && useradd -r -g zeroclaw -d /home/zeroclaw -m zeroclaw

RUN mkdir -p /home/zeroclaw/.zeroclaw/state /home/zeroclaw/.zeroclaw/workspace \
    && chown -R zeroclaw:zeroclaw /home/zeroclaw

COPY zeroclaw/entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh

USER zeroclaw

ENTRYPOINT ["/entrypoint.sh"]
CMD ["daemon"]

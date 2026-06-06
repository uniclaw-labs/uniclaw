#!/bin/sh
#
# Generate the mutual-TLS certificate material for internal service-to-service
# traffic: a private CA, a server certificate for the vehicle service, and a
# client certificate for the extensions that call it.
#
# The script is idempotent: if every expected file already exists it exits
# without regenerating (so the compose "mtls-init" service is a no-op on
# restart). Pass --force to regenerate from scratch.
#
# POSIX sh (no bash-isms) so it runs both on the host and inside a minimal
# Alpine init container with only openssl installed.
#
# Usage:
#   scripts/gen_mtls_certs.sh [OUTPUT_DIR] [--force]
#
# OUTPUT_DIR defaults to $UNICLAW_MTLS_DIR, then ./secrets/mtls.
set -eu

FORCE=0
OUT_DIR=""
for arg in "$@"; do
  case "$arg" in
    --force) FORCE=1 ;;
    *) OUT_DIR="$arg" ;;
  esac
done

OUT_DIR="${OUT_DIR:-${UNICLAW_MTLS_DIR:-secrets/mtls}}"

# Subject Alternative Names the server certificate must cover. These match the
# hostnames the extensions use to reach the vehicle service on the Docker
# network plus the loopback addresses used by the in-container health check.
SERVER_DNS_1="vehicle-service"
SERVER_DNS_2="localhost"
SERVER_IP_1="127.0.0.1"

CA_KEY="$OUT_DIR/ca.key"
CA_CERT="$OUT_DIR/ca.crt"
SERVER_KEY="$OUT_DIR/server.key"
SERVER_CERT="$OUT_DIR/server.crt"
CLIENT_KEY="$OUT_DIR/client.key"
CLIENT_CERT="$OUT_DIR/client.crt"

DAYS_CA=3650
DAYS_LEAF=825

all_present() {
  [ -f "$CA_CERT" ] && [ -f "$SERVER_CERT" ] && [ -f "$SERVER_KEY" ] &&
    [ -f "$CLIENT_CERT" ] && [ -f "$CLIENT_KEY" ]
}

if [ "$FORCE" -eq 0 ] && all_present; then
  echo "mTLS: certificate material already present in $OUT_DIR — nothing to do"
  exit 0
fi

if ! command -v openssl >/dev/null 2>&1; then
  echo "ERROR: openssl is required to generate mTLS certificates" >&2
  exit 1
fi

mkdir -p "$OUT_DIR"
chmod 700 "$OUT_DIR"

echo "mTLS: generating certificate material in $OUT_DIR"

server_ext="$OUT_DIR/.server.ext"
client_ext="$OUT_DIR/.client.ext"
ca_ext="$OUT_DIR/.ca.ext"
printf 'basicConstraints=critical,CA:TRUE\nkeyUsage=critical,keyCertSign,cRLSign\nsubjectKeyIdentifier=hash\n' >"$ca_ext"
printf 'subjectAltName=DNS:%s,DNS:%s,IP:%s\nextendedKeyUsage=serverAuth\n' \
  "$SERVER_DNS_1" "$SERVER_DNS_2" "$SERVER_IP_1" >"$server_ext"
printf 'extendedKeyUsage=clientAuth\n' >"$client_ext"

# 1. Private certificate authority — generate key, then self-sign CSR with
#    extensions so Python 3.14+ ssl accepts it (requires keyUsage on CA cert).
openssl genrsa -out "$CA_KEY" 4096 2>/dev/null
openssl req -new -key "$CA_KEY" \
  -subj "/CN=UniClaw Internal CA/O=UniClaw" -out "$OUT_DIR/ca.csr" 2>/dev/null
openssl x509 -req -in "$OUT_DIR/ca.csr" -signkey "$CA_KEY" -sha256 \
  -days "$DAYS_CA" -out "$CA_CERT" -extfile "$ca_ext" 2>/dev/null
rm -f "$OUT_DIR/ca.csr"

# 2. Server certificate (vehicle-service) with SANs.
openssl genrsa -out "$SERVER_KEY" 2048 2>/dev/null
openssl req -new -key "$SERVER_KEY" \
  -subj "/CN=vehicle-service/O=UniClaw" -out "$OUT_DIR/server.csr" 2>/dev/null
openssl x509 -req -in "$OUT_DIR/server.csr" -CA "$CA_CERT" -CAkey "$CA_KEY" \
  -CAcreateserial -days "$DAYS_LEAF" -sha256 -out "$SERVER_CERT" \
  -extfile "$server_ext" 2>/dev/null

# 3. Client certificate (extensions).
openssl genrsa -out "$CLIENT_KEY" 2048 2>/dev/null
openssl req -new -key "$CLIENT_KEY" \
  -subj "/CN=uniclaw-extension/O=UniClaw" -out "$OUT_DIR/client.csr" 2>/dev/null
openssl x509 -req -in "$OUT_DIR/client.csr" -CA "$CA_CERT" -CAkey "$CA_KEY" \
  -CAcreateserial -days "$DAYS_LEAF" -sha256 -out "$CLIENT_CERT" \
  -extfile "$client_ext" 2>/dev/null

rm -f "$OUT_DIR/server.csr" "$OUT_DIR/client.csr" "$server_ext" "$client_ext" "$ca_ext"

# The CA private key is the root of trust and is never read by a service, so it
# stays owner-only. The server/client leaf keys must be readable by the
# non-root service users that mount this directory read-only, so they are
# world-readable within the already-restricted host secrets/ directory.
chmod 600 "$CA_KEY"
chmod 644 "$SERVER_KEY" "$CLIENT_KEY" "$CA_CERT" "$SERVER_CERT" "$CLIENT_CERT"

echo "mTLS: done — CA, server, and client certificates written to $OUT_DIR"

#!/usr/bin/env bash
# local-ci.sh — Run all CI jobs in parallel, mirroring .github/workflows/ci.yml.
#
# Usage:
#   ./scripts/local-ci.sh              # run everything
#   ./scripts/local-ci.sh lint         # run a specific job
#   ./scripts/local-ci.sh py-core py-contract  # run multiple specific jobs
#
# Requirements: Docker running, Node/npm, Rust/cargo, Python 3.12+
# Compatible with bash 3.2+ (macOS built-in)

set -euo pipefail

# ── Colours ──────────────────────────────────────────────────────────────────
RED='\033[0;31m'; GREEN='\033[0;32m'; YELLOW='\033[1;33m'
BOLD='\033[1m'; NC='\033[0m'
pass() { echo -e "  ${GREEN}✓${NC} ${BOLD}$1${NC}"; }
fail() { echo -e "  ${RED}✗${NC} ${BOLD}$1${NC}"; }
info() { echo -e "${YELLOW}▶${NC} $*"; }

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LOG_DIR="/tmp/local-ci-$$"
mkdir -p "$LOG_DIR"
trap 'rm -rf "$LOG_DIR"' EXIT

# ── Human-readable label for a job key ───────────────────────────────────────
job_label() {
    case "$1" in
        lint)              echo "Lint (ruff)" ;;
        py_core)           echo "Tests: core + extensions + functional" ;;
        py_contract)       echo "Tests: contract" ;;
        py_providers_a_l)  echo "Tests: providers a-l" ;;
        py_providers_m_z)  echo "Tests: providers m-z" ;;
        vitest)            echo "Vitest (frontend)" ;;
        tsc)               echo "TypeScript check" ;;
        cargo_clippy)      echo "Cargo clippy" ;;
        cargo_fmt)         echo "Cargo fmt" ;;
        cargo_test)        echo "Cargo tests" ;;
        security)          echo "Security (pip-audit + bandit)" ;;
        *)                 echo "$1" ;;
    esac
}

# ── Job definitions ───────────────────────────────────────────────────────────
job_lint() {
    docker compose run --rm -T test \
        ruff check uniclaw/ providers/ extensions/ tests/
}

job_py_core() {
    docker compose run --rm -T test \
        pytest -n 4 --tb=short -q \
        tests/core/ tests/extensions/ tests/functional/
}

job_py_contract() {
    docker compose run --rm -T test \
        pytest -n 4 --tb=short -q tests/contract/
}

job_py_providers_a_l() {
    docker compose run --rm -T test \
        pytest -n 4 --tb=short -q \
        tests/providers/test_audi.py \
        tests/providers/test_bmw.py \
        tests/providers/test_byd.py \
        tests/providers/test_contract.py \
        tests/providers/test_cupra.py \
        tests/providers/test_demo.py \
        tests/providers/test_ford.py \
        tests/providers/test_honda.py \
        tests/providers/test_hyundai_kia.py \
        tests/providers/test_jlr.py \
        tests/providers/test_kia.py \
        tests/providers/test_lucid.py
}

job_py_providers_m_z() {
    docker compose run --rm -T test \
        pytest -n 4 --tb=short -q \
        tests/providers/test_mazda.py \
        tests/providers/test_mercedes.py \
        tests/providers/test_nio.py \
        tests/providers/test_nissan.py \
        tests/providers/test_onstar.py \
        tests/providers/test_polestar.py \
        tests/providers/test_porsche.py \
        tests/providers/test_renault.py \
        tests/providers/test_rivian.py \
        tests/providers/test_seat.py \
        tests/providers/test_skoda.py \
        tests/providers/test_stellantis.py \
        tests/providers/test_subaru.py \
        tests/providers/test_tesla.py \
        tests/providers/test_teslapy.py \
        tests/providers/test_toyota.py \
        tests/providers/test_utils.py \
        tests/providers/test_volkswagen.py \
        tests/providers/test_volvo.py \
        tests/providers/test_xpeng.py
}

job_vitest() {
    cd "$REPO_ROOT/desktop" && npx vitest run --reporter=dot
}

job_tsc() {
    cd "$REPO_ROOT/desktop" && npx tsc --noEmit
}

job_cargo_clippy() {
    cd "$REPO_ROOT/desktop/src-tauri" && \
        cargo clippy -- -D warnings
}

job_cargo_fmt() {
    cd "$REPO_ROOT/desktop/src-tauri" && \
        cargo fmt -- --check
}

job_cargo_test() {
    mkdir -p "$REPO_ROOT/desktop/dist"
    cd "$REPO_ROOT/desktop/src-tauri" && \
        cargo test --all-targets
}

job_security() {
    pip-audit -r "$REPO_ROOT/requirements.txt" -q 2>/dev/null || true
    bandit -r "$REPO_ROOT/src" "$REPO_ROOT/extensions" "$REPO_ROOT/entrypoint.py" \
        -lll -q
}

# ── All jobs in order: prereqs run first sequentially, rest in parallel ───────
PREREQ_JOBS="lint"
PARALLEL_JOBS="py_core py_contract py_providers_a_l py_providers_m_z vitest tsc cargo_clippy cargo_fmt cargo_test security"

# ── Filter to requested jobs ──────────────────────────────────────────────────
should_run() {
    local job="$1"
    [[ $# -eq 1 && "${REQUESTED:-}" == "" ]] && return 0
    local r
    for r in ${REQUESTED:-}; do
        local normalized="${r//-/_}"
        [[ "$normalized" == "$job" ]] && return 0
    done
    return 1
}

REQUESTED="${*:-}"

# ── Prerequisite: build Docker test image ────────────────────────────────────
cd "$REPO_ROOT"
echo ""
info "Building test Docker image..."
if ! docker compose build test > "$LOG_DIR/docker-build.log" 2>&1; then
    fail "docker compose build test"
    cat "$LOG_DIR/docker-build.log"
    exit 1
fi
pass "Docker test image built"
echo ""

# ── Prereq jobs (sequential) ─────────────────────────────────────────────────
for job in $PREREQ_JOBS; do
    should_run "$job" || continue
    label="$(job_label "$job")"
    log="$LOG_DIR/${job}.log"
    info "Running: $label"
    if "job_${job}" > "$log" 2>&1; then
        pass "$label"
    else
        fail "$label"
        echo "--- $label output (last 30 lines) ---"
        tail -30 "$log"
        echo "---"
        exit 1
    fi
done
echo ""

# ── Parallel jobs ─────────────────────────────────────────────────────────────
info "Launching parallel jobs..."
PIDS=""
RUNNING=""

for job in $PARALLEL_JOBS; do
    should_run "$job" || continue
    log="$LOG_DIR/${job}.log"
    ("job_${job}" > "$log" 2>&1) &
    pid=$!
    PIDS="${PIDS}${pid} "
    RUNNING="${RUNNING}${job}:${pid} "
    echo "  started: $(job_label "$job") (pid $pid)"
done

echo ""
info "Waiting for all jobs to complete..."
echo ""

# ── Collect results ───────────────────────────────────────────────────────────
PASS=true
for entry in $RUNNING; do
    job="${entry%%:*}"
    pid="${entry##*:}"
    label="$(job_label "$job")"
    log="$LOG_DIR/${job}.log"
    if wait "$pid" 2>/dev/null; then
        pass "$label"
    else
        fail "$label"
        echo "--- $label output (last 40 lines) ---"
        tail -40 "$log"
        echo "---"
        PASS=false
    fi
done

echo ""
if [[ "$PASS" == "true" ]]; then
    echo -e "${GREEN}${BOLD}All CI jobs passed.${NC}"
    exit 0
else
    echo -e "${RED}${BOLD}One or more CI jobs failed.${NC}"
    exit 1
fi
#
# Usage:
#   ./scripts/local-ci.sh              # run everything
#   ./scripts/local-ci.sh lint         # run a specific job
#   ./scripts/local-ci.sh py-core py-contract  # run multiple specific jobs
#
# Requirements: Docker running, Node/npm, Rust/cargo, Python 3.12+
#
# Each job writes to /tmp/ci-<job>.log; failures print the relevant log section.

set -euo pipefail

# ── Colours ──────────────────────────────────────────────────────────────────
RED='\033[0;31m'; GREEN='\033[0;32m'; YELLOW='\033[1;33m'
BOLD='\033[1m'; NC='\033[0m'
pass() { echo -e "  ${GREEN}✓${NC} ${BOLD}$1${NC}"; }
fail() { echo -e "  ${RED}✗${NC} ${BOLD}$1${NC}"; }
info() { echo -e "${YELLOW}▶${NC} $*"; }

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
LOG_DIR="/tmp/local-ci-$$"
mkdir -p "$LOG_DIR"
trap 'rm -rf "$LOG_DIR"' EXIT

# ── Job registry ─────────────────────────────────────────────────────────────
# Each function is a CI job. Name must match the key in the JOBS array below.

job_lint() {
    docker compose run --rm -T test \
        ruff check uniclaw/ providers/ extensions/ tests/
}

job_py_core() {
    docker compose run --rm -T test \
        pytest -n 4 --tb=short -q \
        tests/core/ tests/extensions/ tests/functional/
}

job_py_contract() {
    docker compose run --rm -T test \
        pytest -n 4 --tb=short -q tests/contract/
}

job_py_providers_a_l() {
    docker compose run --rm -T test \
        pytest -n 4 --tb=short -q \
        tests/providers/test_audi.py \
        tests/providers/test_bmw.py \
        tests/providers/test_byd.py \
        tests/providers/test_contract.py \
        tests/providers/test_cupra.py \
        tests/providers/test_demo.py \
        tests/providers/test_ford.py \
        tests/providers/test_honda.py \
        tests/providers/test_hyundai_kia.py \
        tests/providers/test_jlr.py \
        tests/providers/test_kia.py \
        tests/providers/test_lucid.py
}

job_py_providers_m_z() {
    docker compose run --rm -T test \
        pytest -n 4 --tb=short -q \
        tests/providers/test_mazda.py \
        tests/providers/test_mercedes.py \
        tests/providers/test_nio.py \
        tests/providers/test_nissan.py \
        tests/providers/test_onstar.py \
        tests/providers/test_polestar.py \
        tests/providers/test_porsche.py \
        tests/providers/test_renault.py \
        tests/providers/test_rivian.py \
        tests/providers/test_seat.py \
        tests/providers/test_skoda.py \
        tests/providers/test_stellantis.py \
        tests/providers/test_subaru.py \
        tests/providers/test_tesla.py \
        tests/providers/test_teslapy.py \
        tests/providers/test_toyota.py \
        tests/providers/test_utils.py \
        tests/providers/test_volkswagen.py \
        tests/providers/test_volvo.py \
        tests/providers/test_xpeng.py
}

job_vitest() {
    cd "$REPO_ROOT/desktop" && npx vitest run --reporter=dot
}

job_tsc() {
    cd "$REPO_ROOT/desktop" && npx tsc --noEmit
}

job_cargo_clippy() {
    cd "$REPO_ROOT/desktop/src-tauri" && \
        cargo clippy -- -D warnings
}

job_cargo_fmt() {
    cd "$REPO_ROOT/desktop/src-tauri" && \
        cargo fmt -- --check
}

job_cargo_test() {
    mkdir -p "$REPO_ROOT/desktop/dist"
    cd "$REPO_ROOT/desktop/src-tauri" && \
        cargo test --all-targets
}

job_security() {
    pip-audit -r "$REPO_ROOT/requirements.txt" -q 2>/dev/null || true
    bandit -r "$REPO_ROOT/src" "$REPO_ROOT/extensions" "$REPO_ROOT/entrypoint.py" \
        -lll -q
}

# ── Job metadata (display name → function name) ───────────────────────────────
declare -A JOB_NAMES=(
    [lint]="Lint (ruff)"
    [py_core]="Tests: core + extensions + functional"
    [py_contract]="Tests: contract"
    [py_providers_a_l]="Tests: providers a-l"
    [py_providers_m_z]="Tests: providers m-z"
    [vitest]="Vitest (frontend)"
    [tsc]="TypeScript check"
    [cargo_clippy]="Cargo clippy"
    [cargo_fmt]="Cargo fmt"
    [cargo_test]="Cargo tests"
    [security]="Security (pip-audit + bandit)"
)

# Jobs that must run before Python shards (no parallelism inside this group)
PREREQ_JOBS=(lint)

# Jobs that run in parallel
PARALLEL_JOBS=(
    py_core
    py_contract
    py_providers_a_l
    py_providers_m_z
    vitest
    tsc
    cargo_clippy
    cargo_fmt
    cargo_test
    security
)

# ── Filter to requested jobs (if any) ────────────────────────────────────────
REQUESTED=("$@")

should_run() {
    local job="$1"
    [[ ${#REQUESTED[@]} -eq 0 ]] && return 0
    for r in "${REQUESTED[@]}"; do
        # Allow both "py-core" and "py_core" spellings
        local normalized="${r//-/_}"
        [[ "$normalized" == "$job" ]] && return 0
    done
    return 1
}

# ── Prerequisite step: build test image ──────────────────────────────────────
cd "$REPO_ROOT"
echo ""
info "Building test Docker image..."
if ! docker compose build test > "$LOG_DIR/docker-build.log" 2>&1; then
    fail "docker compose build test"
    cat "$LOG_DIR/docker-build.log"
    exit 1
fi
pass "Docker test image built"
echo ""

# ── Run prerequisite jobs sequentially ───────────────────────────────────────
info "Running prerequisite jobs..."
for job in "${PREREQ_JOBS[@]}"; do
    should_run "$job" || continue
    label="${JOB_NAMES[$job]:-$job}"
    log="$LOG_DIR/${job}.log"
    if (job_"$job" > "$log" 2>&1); then
        pass "$label"
    else
        fail "$label"
        echo "--- $label output (last 30 lines) ---"
        tail -30 "$log"
        echo "---"
        exit 1
    fi
done
echo ""

# ── Launch parallel jobs ──────────────────────────────────────────────────────
info "Launching parallel jobs..."
declare -a PIDS=()
declare -a RUNNING_JOBS=()

for job in "${PARALLEL_JOBS[@]}"; do
    should_run "$job" || continue
    log="$LOG_DIR/${job}.log"
    (job_"$job" > "$log" 2>&1) &
    PIDS+=("$!")
    RUNNING_JOBS+=("$job")
    echo "  started: ${JOB_NAMES[$job]:-$job} (pid $!)"
done

echo ""
info "Waiting for all jobs to complete..."
echo ""

# ── Collect results ───────────────────────────────────────────────────────────
PASS=true
for i in "${!PIDS[@]}"; do
    pid="${PIDS[$i]}"
    job="${RUNNING_JOBS[$i]}"
    label="${JOB_NAMES[$job]:-$job}"
    log="$LOG_DIR/${job}.log"
    if wait "$pid" 2>/dev/null; then
        pass "$label"
    else
        fail "$label"
        echo "--- $label output (last 40 lines) ---"
        tail -40 "$log"
        echo "---"
        PASS=false
    fi
done

echo ""
if [[ "$PASS" == "true" ]]; then
    echo -e "${GREEN}${BOLD}All CI jobs passed.${NC}"
    exit 0
else
    echo -e "${RED}${BOLD}One or more CI jobs failed.${NC}"
    exit 1
fi

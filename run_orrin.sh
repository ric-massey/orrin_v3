#!/usr/bin/env bash
# run_orrin.sh — start Orrin with auto-restart and macOS sleep prevention
# Usage:  ./run_orrin.sh
# Stop:   Ctrl-C  (or kill the sleep-inhibitor + python pids)

set -euo pipefail

REPO="$(cd "$(dirname "$0")" && pwd)"
VENV="$REPO/.venv"
LOG="$REPO/brain/data/run_log.txt"
CYCLE_SLEEP="${ORRIN_CYCLE_SLEEP:-1}"
RUN_LOCK="${ORRIN_RUN_LOCK:-1}"
RUN_LOCK_SCRIPT="$REPO/scripts/orrin_run_lock.sh"
RUN_LOCK_HELD=0

# Dual-process (dual_process_loop.md Phase 5): run the Executive as a continuous
# background daemon by default — goal steps advance every ~7s, decoupled from the
# cognitive cycle, freeing the conscious slot. It's LLM-free (symbolic planning),
# procedural-only (no code-writing/speech/deletion off-thread), and affect-complete.
# Disable with: ORRIN_EXECUTIVE_DAEMON=0 ./run_orrin.sh
export ORRIN_EXECUTIVE_DAEMON="${ORRIN_EXECUTIVE_DAEMON:-1}"

cd "$REPO"

if [ -f "$VENV/bin/python" ]; then
    PYTHON="$VENV/bin/python"
elif command -v python3 &>/dev/null; then
    PYTHON="python3"
else
    echo "[run] ERROR: no python found" >&2
    exit 1
fi

# Build provenance: a life's evidence is only reproducible if the code that ran
# it has a commit hash (Run 9 ran on an uncommitted build and its verdict can
# never name one). Refuse a dirty tree unless explicitly overridden; either way
# the SHA (with a -dirty marker) is exported for the run and stamped in the log.
ORRIN_BUILD_SHA="unknown"
if git -C "$REPO" rev-parse --git-dir >/dev/null 2>&1; then
    ORRIN_BUILD_SHA="$(git -C "$REPO" rev-parse --short HEAD 2>/dev/null || echo unknown)"
    DIRTY_COUNT="$(git -C "$REPO" status --porcelain 2>/dev/null | wc -l | tr -d ' ')"
    if [ "$DIRTY_COUNT" != "0" ]; then
        if [ "${ORRIN_ALLOW_DIRTY:-0}" != "1" ]; then
            echo "[run] ERROR: working tree has $DIRTY_COUNT uncommitted change(s)." >&2
            echo "[run] A staging life must run on committed code so the verdict can name a build." >&2
            echo "[run] Commit first, or override with ORRIN_ALLOW_DIRTY=1 ./run_orrin.sh" >&2
            exit 4
        fi
        ORRIN_BUILD_SHA="${ORRIN_BUILD_SHA}-dirty"
        echo "[run] WARNING: launching on a dirty tree ($DIRTY_COUNT change(s)) — build stamped ${ORRIN_BUILD_SHA}"
    fi
fi
export ORRIN_BUILD_SHA

echo "[run] Starting Orrin — press Ctrl-C to stop"
echo "[run] Python: $PYTHON"
echo "[run] Log:    $LOG"
echo "[run] Build:  $ORRIN_BUILD_SHA"
echo "[run] Cycle sleep: ${CYCLE_SLEEP}s"
if "$PYTHON" -c "import spacy; spacy.load('en_core_web_sm')" >/dev/null 2>&1; then
    echo "[run] Sentence parser: en_core_web_sm loaded"
else
    echo "[run] WARNING: sentence parser missing — fact extraction will find far less."
    echo "[run]          Install with: $PYTHON -m spacy download en_core_web_sm"
fi
# E3 (Run 11 §8): the lifespan band is consumed only when a FRESH life rolls
# (first boot after reset), so it must be set at launch time or the default
# 1-2yr band silently wins and natural death never lands inside the run.
# Staging value for a ~20k-cycle life at the measured ~4.5 s/cycle: 1.1-1.3.
if [ -n "${ORRIN_LIFESPAN_MIN_DAYS:-}" ] || [ -n "${ORRIN_LIFESPAN_MAX_DAYS:-}" ]; then
    export ORRIN_LIFESPAN_MIN_DAYS ORRIN_LIFESPAN_MAX_DAYS
    echo "[run] Lifespan band: ${ORRIN_LIFESPAN_MIN_DAYS:-default}-${ORRIN_LIFESPAN_MAX_DAYS:-default} days (staged)"
else
    echo "[run] Lifespan band: defaults (1-2yr) — set ORRIN_LIFESPAN_MIN/MAX_DAYS for a staged life"
fi

cleanup() {
    local exit_code=$?
    if [ -n "${CAFF_PID:-}" ]; then
        kill "$CAFF_PID" 2>/dev/null || true
    fi
    stop_status_producer
    if [ "$RUN_LOCK_HELD" -eq 1 ]; then
        "$RUN_LOCK_SCRIPT" unlock >/dev/null || {
            echo "[run] WARNING: run lock cleanup failed; run ./scripts/orrin_run_lock.sh unlock" >&2
        }
    fi
    echo "[run] stopped."
    exit "$exit_code"
}

# Site status producer (master plan A6): the read-only sidecar that feeds the
# "IS ORRIN RUNNING?" card on ricmassey.com/orrin.html lives in the site checkout
# (RicsWebsite/projects/orrin/producer/push_status.py). It reads brain/data only,
# never writes into Orrin, so starting it with the life cannot touch a verdict.
# Started once per wrapper (it survives relaunches), stopped in cleanup() with one
# final push so the card flips to "not running" without waiting out the 3 min
# staleness window. Skipped silently when the checkout or token is absent;
# disable with ORRIN_STATUS_PRODUCER=0.
STATUS_DIR="${HOME}/.config/orrin-status"
STATUS_SCRIPT="${ORRIN_SITE_DIR:-$HOME/RicsWebsite}/projects/orrin/producer/push_status.py"
STATUS_PID=""
start_status_producer() {
    if [ "${ORRIN_STATUS_PRODUCER:-1}" = "0" ]; then
        echo "[run] Status producer: disabled (ORRIN_STATUS_PRODUCER=0)"
        return
    fi
    if [ ! -f "$STATUS_SCRIPT" ]; then
        echo "[run] Status producer: skipped (no $STATUS_SCRIPT)"
        return
    fi
    if [ -z "${ORRIN_STATUS_TOKEN:-}" ] && [ ! -s "$STATUS_DIR/token" ]; then
        echo "[run] Status producer: skipped (no token in $STATUS_DIR/token)"
        return
    fi
    # A hand-started producer (nohup, pre-A6) would double-push; leave it be.
    if pgrep -f "projects/orrin/producer/push_status.py" >/dev/null 2>&1; then
        echo "[run] Status producer: already running — not starting a second"
        return
    fi
    mkdir -p "$STATUS_DIR"
    ORRIN_DIR="$REPO" "$PYTHON" -u "$STATUS_SCRIPT" >>"$STATUS_DIR/producer.log" 2>&1 &
    STATUS_PID=$!
    echo "[run] Status producer: pid $STATUS_PID (log $STATUS_DIR/producer.log)" | tee -a "$LOG"
}
stop_status_producer() {
    [ -n "$STATUS_PID" ] || return 0
    kill "$STATUS_PID" 2>/dev/null || true
    ORRIN_DIR="$REPO" "$PYTHON" -u "$STATUS_SCRIPT" --once >>"$STATUS_DIR/producer.log" 2>&1 || true
    STATUS_PID=""
}

trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
# Terminal close sends HUP; without this the shell dies trap-less and the run
# lock stays engaged (the 07-18 aborted run left the whole repo r-x).
trap 'exit 129' HUP

if [ "$RUN_LOCK" != "0" ]; then
    if [ ! -x "$RUN_LOCK_SCRIPT" ]; then
        echo "[run] ERROR: run lock helper is missing or not executable: $RUN_LOCK_SCRIPT" >&2
        exit 1
    fi
    echo "[run] Run lock: enabled (disable with ORRIN_RUN_LOCK=0)"
    "$RUN_LOCK_SCRIPT" lock --owner-pid "$$"
    RUN_LOCK_HELD=1
    export PYTHONDONTWRITEBYTECODE="${PYTHONDONTWRITEBYTECODE:-1}"
else
    echo "[run] Run lock: disabled"
fi

# Prevent macOS from sleeping while Orrin runs. A staging life runs unattended
# for hours-to-days; if the process is suspended during an idle/power-nap window
# the cognitive loop freezes mid-cycle (no logging) and the run's cadence + WAL
# telemetry read as a fake stall. `-i` alone (idle) is not enough — an unattended
# overnight run also needs display (-d), disk (-m), system (-s, AC only), and
# user-inactive (-u) assertions. Keep the machine on AC for a full-length life;
# on battery -s cannot hold system sleep off. Tied to this wrapper's lifetime and
# killed in cleanup().
# Portability (Windows/WSL, 2026-09-02): `caffeinate` is macOS-only. On WSL the
# bare call only printed "command not found" to stderr and, being backgrounded,
# never tripped `set -e` — so the run appeared fine while having NO sleep
# protection at all. Dispatch on what the host actually provides.
#
# Run 12 (DEMO_RUN_2026-08-19 §4.2): the Mac still slept 12 times (15.3 h of a
# 27.9 h life) under the caffeinate assertion alone. `-w $$` ties it to the
# wrapper, the launch now proves the assertion is actually held, warns when on
# battery (where -s is ignored) or with the lid shut (a closed lid sleeps
# regardless of any assertion), and every relaunch re-checks it. In-life, Orrin
# credits any sleep that still happens (runtime_lifetime.detect_suspension)
# instead of living it.
start_sleep_inhibitor() {
    if command -v caffeinate >/dev/null 2>&1; then
        caffeinate -dimsu -w $$ &
        CAFF_PID=$!
        sleep 1
        # Captured first: under `set -o pipefail`, `pmset | grep -q` reports failure
        # whenever grep exits early (pmset dies of SIGPIPE → 141), i.e. on every match.
        local assertions
        assertions="$(pmset -g assertions 2>/dev/null || true)"
        if kill -0 "$CAFF_PID" 2>/dev/null && grep -q "caffeinate" <<<"$assertions"; then
            echo "[run] caffeinate pid $CAFF_PID holding sleep off (-dimsu)" | tee -a "$LOG"
        else
            echo "[run] WARNING: caffeinate is NOT holding sleep off — the Mac may sleep mid-life" | tee -a "$LOG"
        fi
        local power_src
        power_src="$(pmset -g batt 2>/dev/null || true)"
        if ! grep -q "AC Power" <<<"${power_src%%$'\n'*}"; then
            echo "[run] WARNING: on battery — caffeinate cannot hold system sleep off (-s needs AC). Plug in for a full life." | tee -a "$LOG"
        fi
        local clamshell
        clamshell="$(ioreg -r -k AppleClamshellState 2>/dev/null || true)"
        if grep -q '"AppleClamshellState" = Yes' <<<"$clamshell"; then
            echo "[run] WARNING: the lid is closed — macOS sleeps a closed laptop regardless of caffeinate (unless on an external display + power)." | tee -a "$LOG"
        fi
    elif command -v powershell.exe >/dev/null 2>&1 && command -v wslpath >/dev/null 2>&1; then
        # WSL: assert against the Windows power manager over interop. A Linux-side
        # systemd-inhibit holds nothing here — WSL2 is suspended when the HOST sleeps.
        powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -File "$(wslpath -w "$REPO/scripts/orrin_keep_awake.ps1")" &
        CAFF_PID=$!
        echo "[run] Sleep inhibitor: Windows SetThreadExecutionState (pid $CAFF_PID)" | tee -a "$LOG"
    elif command -v systemd-inhibit >/dev/null 2>&1; then
        systemd-inhibit --what=idle:sleep --who=orrin --why="unattended staging life" sleep infinity &
        CAFF_PID=$!
        echo "[run] Sleep inhibitor: systemd-inhibit (pid $CAFF_PID)" | tee -a "$LOG"
    else
        echo "[run] WARNING: no sleep inhibitor available on this host." >&2
        echo "[run]          A long run may be suspended mid-cycle and read as a fake stall." >&2
    fi
}
start_sleep_inhibitor
start_status_producer

RESTART_COUNT=0
while true; do
    if ! kill -0 "$CAFF_PID" 2>/dev/null; then
        echo "[run] sleep inhibitor (pid $CAFF_PID) died — restarting it" | tee -a "$LOG"
        start_sleep_inhibitor
    fi
    echo "[run] $(date '+%Y-%m-%d %H:%M:%S') — launch #$RESTART_COUNT (wrapper pid $$, build $ORRIN_BUILD_SHA)" | tee -a "$LOG"
    EXIT_CODE=0
    # pipefail is set, so the pipeline status is python's exit code (tee exits 0);
    # the `||` capture keeps `set -e` from killing the wrapper on a crash.
    ORRIN_CYCLE_SLEEP="$CYCLE_SLEEP" "$PYTHON" main.py 2>&1 | tee -a "$LOG" || EXIT_CODE=$?
    RESTART_COUNT=$((RESTART_COUNT + 1))
    if [ $EXIT_CODE -eq 0 ]; then
        echo "[run] clean exit — not restarting." | tee -a "$LOG"
        break
    fi
    # 130 = SIGINT (Ctrl-C / kill -2), 143 = SIGTERM (kill), 137 = SIGKILL (kill -9).
    # An intentional stop is not a crash: don't resurrect him. main.py turns the
    # catchable ones into a graceful exit 0, but a SIGKILL can't be trapped — the
    # child just dies with 137, and auto-respawning it re-creates the very second
    # process the single-instance lock exists to prevent (the corruption cascade in
    # final_audit_and_shutdown.md). Treat all three as intentional.
    if [ $EXIT_CODE -eq 130 ] || [ $EXIT_CODE -eq 143 ] || [ $EXIT_CODE -eq 137 ]; then
        echo "[run] stopped by signal (exit $EXIT_CODE) — intentional, not restarting." | tee -a "$LOG"
        break
    fi
    # 3 = single-instance lock refused (another Orrin already holds brain/data).
    # Restarting can never succeed while the holder lives — it would busy-respawn
    # forever — so stop and let the user deal with the running instance.
    if [ $EXIT_CODE -eq 3 ]; then
        echo "[run] another Orrin already holds the data lock (exit 3) — not restarting." | tee -a "$LOG"
        break
    fi
    echo "[run] crashed (exit $EXIT_CODE) — restarting in 10s…" | tee -a "$LOG"
    sleep 10
done

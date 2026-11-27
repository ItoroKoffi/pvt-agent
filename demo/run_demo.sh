#!/usr/bin/env bash
# run_demo.sh - the TA video demo, one section at a time.
#
#   bash demo/run_demo.sh                # pauses between sections (Enter = next, q = quit)
#   bash demo/run_demo.sh --step-pause   # also pause between agent steps inside each replay
#   bash demo/run_demo.sh --open         # also open each page image in Preview
#   bash demo/run_demo.sh --no-pause     # run straight through (to check it works)
#
# Sections: (1) check -> reread -> fix, (2) correlation check, (3) a clean
# test run's final table, (4) the official results, (5) the test suite.
# Replays read saved runs in demo/runs/: no model is called, nothing costs
# money, and the output is the same every time. Narration: demo/DEMO_SCRIPT.md,
# "TA video".

set -u
cd "$(dirname "$0")/.." || exit 1
if [ -f .venv/bin/activate ]; then
    # shellcheck disable=SC1091
    source .venv/bin/activate
fi

STEP_PAUSE="" OPEN=0 PAUSE=1
for arg in "$@"; do
    case "$arg" in
        --step-pause) STEP_PAUSE="--pause" ;;
        --open) OPEN=1 ;;
        --no-pause) PAUSE=0 ;;
        -h|--help) sed -n '2,15p' "$0"; exit 0 ;;
        *) echo "unknown option: $arg (try --help)"; exit 2 ;;
    esac
done

if [ -t 1 ]; then BOLD=$'\033[1m' CYAN=$'\033[1;36m' DIM=$'\033[2m' OFF=$'\033[0m'
else BOLD="" CYAN="" DIM="" OFF=""; fi

section() {   # section "1/5" "title"
    printf '\n%s══════ %s  %s ══════%s\n\n' "$CYAN" "$1" "$2" "$OFF"
}

page() {      # page <png path>: the image to open beside the terminal
    if [ -f "$1" ]; then
        printf '%sOpen beside the terminal:%s %s\n\n' "$BOLD" "$OFF" "$1"
        if [ "$OPEN" = 1 ]; then open "$1"; fi
    else
        printf '%sPage image (not rendered on this machine; python scripts/render_pages.py builds it):%s %s\n\n' \
            "$DIM" "$OFF" "$1"
    fi
}

next() {      # wait for Enter between sections
    if [ "$PAUSE" = 1 ] && [ -t 0 ]; then
        read -r -p "${DIM}  [Enter] next section, q quits: ${OFF}" answer
        if [ "$answer" = "q" ]; then exit 0; fi
    fi
}

run() {       # run a command; on failure point at the saved transcript
    "$@" || printf '\n%s(that command failed; the saved output is in demo/transcripts/)%s\n' "$DIM" "$OFF"
}

PAGES=data/pages
REPLAY="python demo/replay.py"

section "1/5" "Check -> reread -> fix: injected errors on 7/8-3"
page "$PAGES/28_04_7_8_3_Reservoir_Fluid_Study_DST1/page_8.png"
run $REPLAY perturb-agent-20261108-200059 --compact --steps 18-21 --rules R2,R3,R7 --no-table $STEP_PAUSE
next

section "2/5" "Correlation check: a bubble point of 59,900 psi on 2/4-3"
page "$PAGES/97_05_2_4_3(2X)_Reservoir_Fluid_Study_DST_6/page_7.png"
run $REPLAY perturb-agent-20261108-085212 --compact --steps 20-23 --rules R7 --no-table $STEP_PAUSE
printf '\n%s... nine steps later, the fix (with the unit respellings R1 asked for):%s\n\n' "$DIM" "$OFF"
run $REPLAY perturb-agent-20261108-085212 --compact --steps 32 --rules R7 --no-table
next

section "3/5" "A clean test run on 7/8-3: the submitted record, scored against the labels"
page "$PAGES/28_04_7_8_3_Reservoir_Fluid_Study_DST1/page_7.png"
run $REPLAY agent-20261108-051556-5999 --compact --steps 39 --score --max-values 15
next

section "4/5" "The official results (results/final)"
run python demo/results_table.py
next

section "5/5" "The test suite"
run python -m pytest -q
printf '\n%sEnd of demo.%s\n' "$BOLD" "$OFF"

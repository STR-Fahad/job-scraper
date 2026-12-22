#!/bin/bash
# Nightly server steps, run by cron (times are Pakistan time; cron on the VPS uses UTC):
#   collect   02:30  collection, screening, judging plan, CV batch, then export every waiting job
#   sync      05:45  import judge verdicts, dead-link sync, then the CV batch (queues the CV Writer)
#   cvimport  07:30  CV batch again: imports what the CV Writer wrote
#   watch     every 10 min: import cloud results soon after they are pushed (job_scraper.resultwatch)
# The cloud routines run in between: Judges A and B at 04:00, CV Writer at 06:00.
# One lock serialises the steps, so a slow step delays the next instead of fighting it;
# `watch` never waits: it skips its turn while another step holds the lock.
# Each step appends to work/nightly-<step>.log (`watch` only when something was imported).
set -u
step=${1:?usage: nightly.sh collect|sync|cvimport|watch}
cd "$(dirname "$0")/.."
py=.venv/bin/python
[ -x "$py" ] || py=.venv/Scripts/python.exe
repo=work/judging-repo
mkdir -p work
exec >>"work/nightly-$step.log" 2>&1
exec 9>work/nightly.lock
if [ "$step" = watch ]; then
  flock -n 9 || exit 0
  "$py" -c "from pathlib import Path; from job_scraper import resultwatch; from job_scraper.config import load_settings; resultwatch.run_and_log(load_settings(Path('config.toml')))"
  exit 0
fi
echo "===== $step start $(date '+%F %T %Z')"
if ! flock -w 21600 9; then
  echo "gave up waiting 6 h for the previous step"
  exit 1
fi

export_jobs() {
  git -C "$repo" pull -q --rebase --autostash origin main || { echo "judging repo pull failed"; return 1; }
  # Every waiting job goes out (re-judge queue first), 10 per chunk; the judges keep claiming
  # chunks until none is left (user decision 2026-12-21: no 200-job cap per night).
  "$py" -m job_scraper judging-export --repo "$repo" --count "${JUDGE_EXPORT_COUNT:-10000}" \
    --chunk-size "${JUDGE_EXPORT_CHUNK_SIZE:-10}" --queue work/rejudge_queue.txt 2>&1 | tail -15
  # verdicts too: a re-judge deletes the old verdict, and judges skip a job that still has one
  git -C "$repo" add -A jobs packets chunks verdicts profile.json tool README.md JUDGING_RULES.md
  if git -C "$repo" diff --cached --quiet; then
    echo "JUDGING EXPORT: nothing new for the judges"
  else
    git -C "$repo" commit -q -m "Nightly export $(date +%F)"
    for try in 1 2 3 4 5; do  # someone else may have pushed during the export
      git -C "$repo" pull -q --rebase --autostash origin main && git -C "$repo" push -q origin HEAD:main &&
        echo "JUDGING EXPORT: pushed" && break
      sleep 3
    done
  fi
}

sync_all() {
  "$py" - <<'EOF'
from job_scraper import judgesync, linksync
from pathlib import Path

from job_scraper.config import load_settings

settings = load_settings(Path("config.toml"))
judgesync.run_and_log(settings)
linksync.run_and_log(settings)
EOF
}

case "$step" in
  collect)  bash scripts/collect_all.sh; export_jobs ;;
  sync)     sync_all; bash scripts/cv_batch.sh ;;
  cvimport) bash scripts/cv_batch.sh ;;
  *) echo "unknown step $step"; exit 2 ;;
esac
echo "===== $step done $(date '+%F %T %Z')"

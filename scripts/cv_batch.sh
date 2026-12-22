#!/bin/bash
# After a collection: bring in the CVs the CV Writer finished, then queue the next batch for it.
# Order matters: import before export, because export clears out/ files for the jobs it re-queues.
# Pushes only the sanitized cv/ exchange files (AGENTS.md rule 5 exception). Firing the routine
# is a separate step (RemoteTrigger run of "CV Writer"); this script never fires it.
set -e
cd "$(dirname "$0")/.."
py=.venv/bin/python  # the server (Linux)
[ -x "$py" ] || py=.venv/Scripts/python.exe  # the Windows laptop
repo=work/judging-repo
git -C "$repo" pull -q --rebase --autostash origin main
echo "=== CV IMPORT $(date +%T)"
"$py" -m job_scraper cv import --apply
echo "=== CV EXPORT $(date +%T)"
# To review jobs too (user decision 2026-12-23); Eligible ones always come first in the queue.
"$py" -m job_scraper cv export --include-review
git -C "$repo" add cv tool .gitignore
if ! git -C "$repo" diff --cached --quiet; then
  git -C "$repo" commit -q -m "CV batch $(date +%F)"
fi
# The judges push while the export runs, so catch up first and try again when one was faster.
if [ -n "$(git -C "$repo" log --oneline origin/main..HEAD)" ]; then
  for try in 1 2 3 4 5; do
    git -C "$repo" pull -q --rebase --autostash origin main && git -C "$repo" push -q origin HEAD:main && break
    if [ "$try" = 5 ]; then echo "CV BATCH: push failed"; exit 1; fi
    sleep 3
  done
fi
waiting=$(wc -w < "$repo/cv/queue.txt")
if [ "$waiting" -gt 0 ]; then
  echo "CV BATCH READY: $waiting job(s) queued, fire CV Writer"
else
  echo "CV BATCH: nothing queued, no need to fire CV Writer"
fi

#!/bin/bash
# Fresh collection of every enabled source, Module 2 screening, the judging plan, then the CV batch.
# Run in the background and keep its output, e.g. on the server:
#   nohup bash scripts/collect_all.sh > work/collect_all.log 2>&1 &
cd "$(dirname "$0")/.."
py=.venv/bin/python  # the server (Linux)
[ -x "$py" ] || py=.venv/Scripts/python.exe  # the Windows laptop
busy="is using this database\|database is locked"  # locking.WriterLock and SQLite
for s in arbeitnow himalayas jobicy remotive workingnomads remoteok weworkremotely fourdayweek \
  remotefirstjobs realworkfromanywhere remotejobs railsjobs pythonjobs djangojobs remoteyeah \
  lever greenhouse ashby; do
  echo "=== $s $(date +%T)"
  for try in $(seq 1 30); do
    out=$("$py" -m job_scraper collect --source $s --json 2>&1); rc=$?
    echo "$out" | tail -c 700
    if [ $rc -eq 0 ] || ! echo "$out" | grep -qi "$busy"; then break; fi
    echo "writer busy, retry $try"; sleep 60
  done
done
echo "=== COLLECTION DONE $(date +%T)"
for i in $(seq 1 30); do
  out=$("$py" -m job_scraper process 2>&1); echo "$out" | tail -25
  if ! echo "$out" | grep -qi "$busy"; then break; fi
  sleep 60
done
echo "=== PROCESS DONE $(date +%T)"
"$py" -m job_scraper judging-plan 2>&1 | tail -20
echo "=== PLAN DONE $(date +%T)"
bash scripts/cv_batch.sh 2>&1 | tail -30
echo "=== CV BATCH DONE $(date +%T)"
echo "ALL DONE"

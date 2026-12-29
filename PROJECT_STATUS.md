# Job Scraper — Current Status Snapshot

**Observed 2026-11-01 (Asia/Karachi); updated through Module 4 on 2026-11-04.** Recheck before acting; this is a snapshot, not a permanent count. See `PROJECT_HANDBOOK.md` for the architecture and rules.

## 2026-12-30 — A posting's own refusal beats the visa label

| Item | Detail |
|---|---|
| Problem | A refusal in the text already cancelled Arbeitnow's sponsorship label, but many wordings were missed ("unable to provide employment sponsorship", "cannot sponsor", "can't" with either apostrophe). Found by Judge A on jobs 69328 and 69329. |
| Change | `screening.refuses_sponsorship`; screening version `pakistan-0-3-v3.21`. Partial refusals and other kinds of sponsor are left alone. No judgment is touched or repeated. |
| Effect | Read-only trial on the server's open jobs: 654 more refusals recognised; 22 jobs lose the offer mark, 19 of them go from Unverified to Ineligible in the screening. None was in Eligible or To review. |
| Commit | Tag `visa-refusal-wins`. A new screening version makes every stored screening stale, so run `process` on the server right after pulling. |
| Tests | Full suite run in parts, Ruff, `pip check` and `git diff --check` clean; 20 new cases. |

## 2026-12-30 — Newest jobs first on the main page

| Item | Detail |
|---|---|
| Change | Eligible, To review, Unverified, Too senior and Ineligible list the newest jobs first, by the Pakistan day a job was first found; within a day the highest fit score comes first. Each card shows "found YYYY-MM-DD". Applied keeps its own order (newest application first). Before, only the fit score decided. |
| Commit | Tag `newest-jobs-first`. |
| Tests | Full suite run in parts, Ruff, `pip check` and `git diff --check` clean; a new test covers both tabs, the day boundary and jobs without a date. |
| Limit | The day is when the tool found the job, not when the employer posted it. |

## 2026-12-28 — The nightly run collects all 18 enabled sources

| Item | Detail |
|---|---|
| Problem | `scripts/collect_all.sh` left out eight enabled sources (fourdayweek, remotefirstjobs, realworkfromanywhere, remotejobs, railsjobs, pythonjobs, djangojobs, remoteyeah; last scanned 2026-12-14). Its busy-database retry looked for words the lock message does not use. "Claude's CV comparison" escaped its quotes twice and showed raw `<blockquote>` tags. |
| Change | All 18 sources listed; the retry matches the messages of `locking.WriterLock` and SQLite; `render.judgment_panel` no longer escapes `_quote` output again. New `tests/test_scripts.py` fails when an enabled source is missing from the script. |
| Commit | `0db17aa` (2026-12-28), pushed 2026-12-30, tag `nightly-all-18-sources`. |
| Tests | 1,532 passed; `pip check` and `git diff --check` clean. Ruff not run: it is not installed on the server. |
| Limit | The first nightly run with the new list has not happened yet. The running dashboard shows the quote fix only after a restart. |

## 2026-12-27 — Tailored CVs only add to the user's own CV

| Item | Detail |
|---|---|
| Decision | The user's original CV is kept whole in every tailored CV: content may be added and reordered, never removed. Chosen after three trial CVs (`work/cv-addonly/`, git-ignored). |
| Change | New written format `cv-v2` (additions and an order only); `cvcheck.assemble` restores every original line; `cvbuild` prints the original LaTeX, always two pages; rules rewritten; room of 8 added lines a page, at most 6 new bullets and 10 new skills. Editing `main.tex` now makes CVs out of date. |
| Commit | `a2bc36a` (2026-12-27), tag `cv-add-only`. On the server since the same day: dashboard restarted, 95 CV tests pass there. |
| Tests | 1,530 passed (run in parts), Ruff, `pip check` and `git diff --check` clean. Three real jobs (41262, 45543, 34046) written by hand rendered on two pages with every original line found in the PDF. All 92 exported jobs can meet the posting-technology rule within the limits. |
| Effect | New `RULES_VERSION` and layout: every rendered CV becomes out of date and is queued again once this runs on the server. The routine prompt is unchanged. |
| Privacy | `cv/layout.json` now also holds the original experience, project and skill lines (no contact details, no education). Authorized by the user on 2026-12-27 and added to AGENTS.md rule 5. |
| Rewrite | All 89 waiting jobs (29 Eligible, 60 To review) rewritten the same day by the cloud CV Writer (Sonnet 5.6): 89 written, 0 failed; on the server all 89 are `ready`, two pages, current rules and layout. The 51 distinct added lines were compared with the profile evidence they cite and none added a fact. |
| Judges | At the user's request judges A to E moved from `claude-sonnet-5-5` to `claude-sonnet-5-6`; schedules, prompts and on/off state unchanged. No judging run on 5.6 has been checked yet. |
| Limit | The writer reuses the same bullets across similar jobs. Roles far from the profile (7607 chip verification, 39222 MuleSoft, 40762 hardware modeling) have only loosely related additions. The original still says Elasticsearch 7.x while the approved profile says 8. |

## 2026-12-27 — Himalayas is collected every night

| Item | Detail |
|---|---|
| Problem | Himalayas had a fixed 24-hour wait. The nightly run reached it a few minutes before the wait ended, so it was skipped every second night (2026-12-21, 23 and 25 UTC). |
| Change | `config.SourceConfig` no longer sets a minimum wait for Himalayas (user decision). The page size, the 2 seconds between requests and waits the site itself asks for (`Retry-After`) are unchanged. |
| Commit | Tag `himalayas-every-night`. |
| Tests | 1,526 passed and Ruff clean on a clean copy of the last commit plus this change; `pip check` clean. |
| Limit | A second collection on the same day now reads Himalayas again. Whether Himalayas publishes its own limit was not checked. Not on the server until pushed and pulled. |

## 2026-12-23 — New CV writing style, all CVs rewritten

| Item | Detail |
|---|---|
| Reason | The user compared five hand-written trial CVs (`work/cv-trial/compare/`, git-ignored) with the old ones and chose the new style. |
| Change | `cvrules`: a one-line overview, results first, one point per bullet in 1 or 2 lines, less-used profile work named, filler left out, skills and bullets under the right heading, no math signs, no own take-home test. `cvbuild.budget_guide` plans more, shorter bullets. Template, page rule and facts rules unchanged. |
| Commit | `3280cf9` (tag `cv-style-results-first`). |
| Effect | A new `RULES_VERSION`, so every rendered CV is out of date and queued again. |
| Tests | 1,525 passed, Ruff, `pip check` and `git diff --check` clean. |
| Limit | The cloud writer (Sonnet 5.6) may not match the trial CVs exactly. |

## 2026-12-23 — No stray math signs in CVs, and no company gets its own assessment back

| Item | Detail |
|---|---|
| Problem | 14 CVs copied note-style signs from the profile ("ResNet50 + LSTM", "≈ 0.88", "~950-line"). The Spotter Labs CV (18277) showed the freight project, which was Spotter's own take-home test. |
| Change | `cvcheck.odd_sign` rejects ×, ≈, ~, →, "5x" and a loose "+"; C++, FaceForensics++ and counts such as 100+ keep their plus. `cvcheck.own_assessment` rejects a take-home project on a CV for the company that set it. Rules text unchanged, so rendered CVs stay current. |
| CVs | 15 written CVs corrected in the private exchange repo (18277 now shows the Oil Hourly Brief instead) and all pass the new check. |
| Commit | `909e800` (tag `cv-check-odd-signs`), deployed to the server the same night. |
| Tests | 1,524 passed, Ruff, `pip check` and `git diff --check` clean. |
| Limit | The freight project still appears on other companies' CVs without saying it was a take-home test. |

## 2026-12-23 — The CV checker tells Spring the season from Spring the framework

| Item | Result |
|---|---|
| Problem | Jobs 202, 35717 and 35718 ask for Java Spring. The profile only has "Spring 2024/2025" as dates, but `cvcheck` read that as the framework and demanded it; the writer refused to claim it and wrote `failed.txt`. The same reading would have let a CV claim Spring with that line as its source. |
| Change | `_one_term_in`: "Spring" before a year, "semester", "term", "intake" or "break" is not the framework. Rules text unchanged, so rendered CVs stay current. |
| Tests | New `test_spring_the_season_is_not_the_framework`. Full suite, Ruff, `pip check` and `git diff --check` clean. |

## 2026-12-23 — No cap on tailored CVs, old-profile verdicts no longer block a job

| Item | Result |
|---|---|
| CVs | User decision: no limit of 10. `cv export` queues every waiting job (`--limit N` still caps it by hand) and `ROUTINE_PROMPT` writes the whole queue in one run, stopping only after 3 hours. The rules text is unchanged, so rendered CVs stay current. |
| Judging | 174 active jobs were never judged under v5: they had been exported before and their `verdicts/N.json` was made for v3/v4, so the import refused it and the export skipped the job. `export_batch` now sends an unsaved job again when its verdict file is for another profile. Jobs with a saved verdict are not affected. |
| Push | The CV batch and the nightly export pull with rebase and retry before pushing: a judge pushed during the 2-minute export of 2026-12-23 and the CV queue push was refused. |
| Tests | New: more than 10 CVs in one batch without a limit, an old-profile verdict is sent again once. Full suite, Ruff, `pip check` and `git diff --check` clean. |

## 2026-12-23 — To review jobs get tailored CVs too

| Item | Result |
|---|---|
| Change | User decision: `scripts/cv_batch.sh` exports with `--include-review`. Eligible jobs are picked first and stand first in `cv/queue.txt`; To review jobs fill the room left (up to 10 new jobs per batch, 10 CVs per writer run). "Not for me", applied, duplicate and senior-titled jobs stay out. Briefs carry `tab`. |
| Speed | With about 70 more jobs to look at, the first export on the server took 9 minutes: the 2-second expiry scan ran several times per job. `export_cv_batch` and `import_cvs` now use `Store.expiry_checked()` (one scan per batch). |
| Tests | New: To review jobs come after every Eligible one, the script passes the option, one expiry scan per batch (fails without the fix). 1507 passed (run in 4 parts), Ruff, `pip check` and `git diff --check` clean. |

## 2026-12-23 — CV Writer on Sonnet 5.6, two checker gaps closed, writer turned on

| Item | Result |
|---|---|
| Model test | The same 10 Eligible jobs (v5 profile, one run each) written by Sonnet 5.5 and Sonnet 5.6 on branches `claude/cv-test-sonnet-5-5` / `-5-6` of the judging repo. Both passed the checker; 8 of 10 (5.5) and 10 of 10 (5.6) built as PDFs. 5.5 wrote pull request counts in 5 CVs and longer bullets (28 against 22 words). User decision: the CV Writer uses `claude-sonnet-5-6`; the judges stay on 5.5. |
| Checker | `cvcheck`: a heading over an older job counts 2.3 lines on a one-page CV (measured; it was 1.4, so two 5.5 CVs overflowed onto page 2). Counts of pull requests, PRs, teammates and contributors are now an `internal_note` error (the rule existed, the check did not). Rules also say `tech` and skill `items` are lists. |
| Checked | The two overflowing CVs and every CV with a count are now refused; the other test CVs still pass. `pytest -q` 1504 passed, Ruff clean. |
| Writer | Unpaused at the user's request (v5 is final): nightly 06:00 PKT. |

## 2026-12-23 — Dashboard refreshes by itself and uses far less memory

| Item | Result |
|---|---|
| Problem | The page data was rebuilt only when someone opened a page, so the first view after an import was old (Unverified and Ineligible showed 0 after the v5 profile change). A rebuild loaded every job's full text and every screening result several times: about 100 s and up to 4 GB on the VPS. |
| Change | `Cache.keep_fresh`: a background check every 60 s rebuilds once stored data changed and then stayed the same for a minute. `build_snapshot` reads the source records once instead of four times (`processing.iter_results`, `ranking.build(screened=, prints=)`), job lists leave the text out (`list_jobs(brief=True)`), Ineligible results are reduced to their row facts at once, and freed memory is returned to Linux. |
| Checked | Old and new code on the laptop database copy: identical rows (46,106), ranking population (6,693), counts and copies; peak memory 2,458 MB -> 686 MB, 115 s -> 88 s. Three new tests; Ruff clean. |

## 2026-12-22 — Verdict import about 10x faster

| Item | Result |
|---|---|
| Problem | On the VPS each verdict took about 12 s to save (about 5 a minute, behind the judges): the 2-second expiry scan of `job_sources` ran several times per verdict, and the CV skill catalog (about 1.3 s) was rebuilt twice per verdict. |
| Change | `Store.expiry_checked()`: one expiry scan per `import_verdicts` run. `judge.skill_catalog`: the catalog is built once per profile and reused. |
| Tests | New `test_an_import_scans_for_expired_jobs_once`; `pytest -q` 1496 passed, Ruff clean. |

## 2026-12-22 — One copy per country of a repeated posting

| Item | Result |
|---|---|
| Problem | RemoteJobs listed one Bluelight Consulting DevOps role for almost every Latin American city: 198 of the 2,002 jobs sent on 2026-12-21 were that role. |
| Change | `judgeplan.fold_repeats`: same company, same title (word order ignored), 90%+ shared description words, same countries and workplace type -> only the first is planned; a new copy of a judged posting is not planned either. Unclear, worldwide and Pakistan locations, changed jobs and My Links jobs are never folded. Nothing is stored or deleted: copies stay in the database as not judged. |
| Tried | On the 2,002 jobs, read-only: 212 dropped (178 Bluelight). 88 of them had a verdict to compare with the kept copy's; 0 differed. `pytest -q` 1495 passed, Ruff clean. |
| Limit | Applies to new exports only; a re-judge queue or `--jobs` list is sent as given. |

## 2026-12-22 — Re-judge exports push the removed verdicts

| Item | Result |
|---|---|
| Problem | A re-judge deletes the job's old `verdicts/N.json`, but `nightly.sh` did not stage `verdicts`, so the test run of 2026-12-21 (2,002 jobs, all v5 packets) left 1,470 old v3/v4 verdicts on GitHub and judges would skip those jobs. |
| Change | `nightly.sh` stages `verdicts` and pulls with `--autostash`; a test checks the staged paths. |

## 2026-12-21 — Nightly export limit fixed (commit `1d11e2e`, tag `nightly-export-limit-fix`)

| Item | Result |
|---|---|
| Problem | `8c2903f` made `nightly.sh` ask for `--count 100000`, but `judging-export` accepts at most 10000. The hand-started export on 2026-12-20 failed for this reason, so Judges A and B had nothing to judge. |
| Change | `nightly.sh` default is now `--count 10000`; a test checks the script's default against the command's limit. If more than 10000 jobs ever wait, the rest go the next night. |
| Tests | `pytest -q` 1490 passed, Ruff clean. On the VPS: `1d11e2e` pulled, script executable, count accepted, `tests/test_judgecloud.py` 20 passed. |
| Not verified | The first real export with this default is the 02:30 PKT `collect` on 2026-12-22. |

## 2026-12-21 — Every waiting job goes to the judges; nightly.sh executable again

| Item | Result |
|---|---|
| Problem | Pulling `ddae49b` rewrote `scripts/nightly.sh` as mode 644 (Git stored 100644), so cron could not run it: the 21:30 UTC `collect` and the `*/10` watcher failed silently (no MTA). Fixed on the server with `chmod +x` and in Git as mode 100755. |
| Change | `judging-export --chunk-size N` (fixed jobs per chunk, chunk count derived). `nightly.sh collect` exports every waiting job (`--count 100000 --chunk-size 10 --queue work/rejudge_queue.txt`), re-judge queue first; the judges' claiming loop keeps taking chunks until none is left. User decision: no 200-job cap per night. |
| Tonight | Collect started by hand at 21:38 UTC with `JUDGE_EXPORT_COUNT=100000 JUDGE_EXPORT_CHUNKS=200` (code before this change), to send everything before the judges' 23:07 UTC run. |
| Tests | New `test_chunk_size_sets_jobs_per_chunk_and_the_chunk_count_follows`. `pytest -q` 1489 passed; Ruff check and format clean; `pip check` clean; `bash -n scripts/nightly.sh` OK; `git diff --check` clean. |
| Limit | The judges still work about 55 minutes per run each, so a large export is judged over several nights; nothing is dropped. |

## 2026-12-21 — v5 deployed, Eligible/To review carried over, re-judge queue

| Item | Result |
|---|---|
| Deployed | Commit `f85b8c3` (tag `profile-v5-cap`) pulled on the VPS; v5 profile copied to `data/candidate-profile.json` (v4 kept as `data/candidate-profile-v4-before-v5.json`); dashboard restarted, HTTP 200. |
| Carry-over | v4 tabs rebuilt from a private DB copy with the v4 profile (`work/v4snap/`, scripts `work/v4tabs.py`, `work/carry_over.py`). Of 45 judged Eligible/To review jobs, 34 carried over with `judge.import_judgment(carry_over=True)`; 11 failed because their cited CV segment ids changed in v5 (4132, 4982, 7098, 10853, 17653, 18277, 19633, 20390, 34045, 35391, 36339) and are queued for re-judging. |
| Re-judge queue | New `judging-export --queue FILE`: up to `--count` queued ids are exported first (old verdict removed, like `--jobs`), new jobs fill only the room left; exported and refused ids leave the file. `nightly.sh collect` passes `--queue work/rejudge_queue.txt`. Server queue: 1,605 jobs (11 failed carry-overs, 442 Unverified, 238 poor fit, 16 cannot reach a suitable fit, 898 judge-Ineligible; user choice). Not queued: 534 experience gap and 335 out of scope (v5 cannot change them), user "not for me" picks, 42 Too senior. About 8 nights at 200; new jobs wait meanwhile. |
| Tests | `tests/test_judgecloud.py::test_rejudge_queue_goes_first_and_leaves_the_file_as_it_is_exported`. `pytest -q` 1488 passed; Ruff check and format clean; `pip check` clean; `git diff --check` clean. |
| Not verified | The first real queued export runs at the 02:30 `collect`; the 05:45 sync re-checks all ~3,260 old verdicts against v5 once (they are refused with `profile_hash_mismatch`, expected) and may run long. |

## 2026-12-21 — Approved profile v5 and a 30,000-character profile cap

| Item | Result |
|---|---|
| Profile | v5 approved 2026-12-21 (hash `b48348106469…`; `previous_hashes` keep v1–v4, including server v4 `8773a216a9ad…`). Added five Dubizzle sections (Space PMS, PropOne, Jarvis, Torpedo, AI developer tooling) from the user's GitHub work-history files (`data/work-experience/`, Git-ignored), Elasticsearch 7.x corrected to 8, GitHub review counts, 41 skills (175 total) and 22 technologies (95 total). Experience stays 24 months. User confirmed the files are correct; team-built "platform" sections were not used. |
| Code | `candidate.MAX_PROFILE_CHARS = 30_000` (was a hard-coded 20,000); v5 serializes to about 24,200 characters. |
| Tests | New `tests/test_profile_size_limit.py` (2 tests). `pytest -q` 1487 passed; `ruff check .` and `ruff format --check` clean; `git diff --check` clean. |
| Effect | Every assessment under v4 is stale until carried over (`judge-import --carry-over`) or re-judged against v5. |

## 2026-12-21 — Result watcher: cloud results imported within 10 minutes (commit `c903366`, tag `result-watcher`)

| Item | Result |
|---|---|
| Code | New `job_scraper/resultwatch.py` (`incoming`, `classify`, `watch`, `run_and_log`); `scripts/nightly.sh watch` step with a non-blocking lock. Fix: `nightly.sh` passed `load_settings` a string, so the `sync` step would have failed; now `Path("config.toml")`. |
| Tests | New `tests/test_resultwatch.py` (4 tests with a real bare repo and clones). `pytest -q` 1485 passed; `ruff check .` and `ruff format --check .` clean; `pip check` clean; `bash -n` and `git diff --check` clean. |
| Server | Files copied ahead of this commit; one real run took 5 s and found nothing new (nothing logged); cron `*/10 * * * *`. `sync` settings load verified on the server. Server checkout still differs from GitHub until this commit is pushed and pulled there. |
| Not verified | A real import by the watcher (no judge, CV Writer or link checker had pushed since); the 02:30 `collect` and 05:45 `sync` first runs are tonight. The dashboard's My Links button also uses the judging clone, so a simultaneous git pull can fail once and is retried on the next run. |

## 2026-12-21 — My Links tab, deployed and tested (commits `37ba955`, `e46f667`; tags `my-links-tab`, `my-links-fast-check`)

| Item | Result |
|---|---|
| Behaviour | New `/links` tab: paste links, the server reads them and sends them to the judges first; see handbook "My Links". |
| Deployed | VPS pulled `e46f667`, dashboard restarted. 91 related tests passed there at `37ba955`; 1481 passed on the laptop at `e46f667`, Ruff clean. |
| End to end | 5 links added on the server: 46204 (HR Ways) INELIGIBLE, 46205 (SmartRecruiters "Dev") INELIGIBLE, 46206 (Placements24) UNVERIFIED, 5181 already judged (ELIGIBLE), one Workable page Needs text. Judge A judged the three new jobs within about 2 minutes of being fired. These test rows remain in the database. |
| Fixed in testing | A full verdict import ran past 9 minutes on the server, so **Check for results** now imports only link jobs (36 s). A list-of-jobs page and a redirected page are refused. |
| Known limits | Pages without structured job data can show a wrong company name; login, bot-blocked and script-only pages need pasted text. The nightly full `sync` speed was not changed. |

## 2026-12-21 — Nightly schedule: collection, judges, CV Writer (commit `4f06e6f`, tag `vps-nightly-pipeline`)

| Item | Result |
|---|---|
| Server cron (UTC) | `30 21` `nightly.sh collect`, `45 0` `nightly.sh sync`, `30 2` `nightly.sh cvimport` (02:30 / 05:45 / 07:30 PKT); weekly backup `0 7 * * 0`. |
| Cloud routines | Judge A `trig_01L9DbTpXcGxoUC63QjZ1xVh` and Judge B `trig_01VCu3PjExtg5NgSL6A1ihzw` enabled, `0 23 * * *` (first run 2026-12-20 23:07 UTC); CV Writer `trig_01QNr9jSeFeiQ7f3bwvwKtA7` enabled, `0 1 * * *` (first run 2026-12-21 01:05 UTC). C, D, E disabled. |
| Tested | `nightly.sh cvimport` on the server: pull, import, export, commit and push work. First run exposed the missing `lmodern` font; after the fix 4 CVs imported OK, 2919 rejected for its own heading width, 4 new jobs queued (45095, 45543, 45804, 45805). `judging-plan` on the server: 210 jobs to judge (29 changed since judged). |
| Paused | CV Writer disabled at the user's request (more data to upload first); its `0 1 * * *` schedule is kept. Judges A and B and the server steps stay on. |
| Not yet run | `nightly.sh collect` and `sync` (first run tonight). The first `sync` re-checks ~3,000 verdicts whose cache entries expired (about 5 h at ~6 s each), holding the lock past 07:30, so tonight's `cvimport` runs late. |

## 2026-12-20 — Main database and workflow moved to the VPS (scripts in commit `4f06e6f`)

| Item | Result |
|---|---|
| Database | Laptop DB (unchanged since 2026-12-17) copied with `VACUUM INTO`, integrity ok, 46,106 jobs; 545 MB gzip, sha256 matched after upload; on the server integrity ok, 46,106 jobs, 13 applications. Laptop copy kept as a frozen snapshot; `data/backups`, `loc-test`, `aggregator-trial` not moved. |
| Private files | Approved profile, review profile, `main.tex`, `cvs/`, `answers/`, `calibration/`, sync logs and verdict cache copied to `data/` (700/600). |
| CV PDFs | TeX Live 2025 installed; `main.tex` builds (119 KB PDF). |
| GitHub | Read-write deploy keys on `job-scraper-judging` and `job-scraper-links` (title "VPS vps-b1e06271 (job scraper)"); clones in `work/`; `push --dry-run` ok on both. Code folder is a checkout of `origin/main` at `3acb7cc`. |
| Scripts | `scripts/cv_batch.sh` finds the repo and Python on Linux or Windows; new `scripts/collect_all.sh` (from the ignored `work/collect_all.sh`). Copied to the server ahead of a commit. |
| Schedules | Server crontab Sunday 07:00 UTC `scripts/weekly_backup.py`; Windows task "Job Scraper weekly backup" disabled. Dashboard unit now syncs on start; the first sync re-checks ~3,000 verdicts because cache entries older than 7 days expired. |
| Not done | Full collection and CV batch not yet run on the server. |

## 2026-12-20 — Dashboard on the VPS behind Caddy :8443 with a login (commit `96fc2d4`, tag `cv-review-rules-server-dashboard`)

| Item | Result |
|---|---|
| Code | `dashboard --public-host NAME:PORT` accepts one reverse-proxy Host/Origin; binding stays loopback-only. Files: `dashboard/app.py`, `cli.py`, `tests/test_dashboard.py` (3 new tests). |
| Server | OVH VPS, Ubuntu 26.04, Python 3.14. Code from commit `e357c07` plus these two files in `~/job-scraper` (`.venv`); 1443 tests passed there before the change. Unit `job-scraper-dashboard` (with `--no-sync`); host Caddy on :8443 (`tls internal`, `basicauth`); ufw allows 8443/tcp. |
| Verified | All six pages return 200 on the server with the proxy Host; from the laptop the public URL returns 401 without or with a wrong login; port 8765 is not reachable from outside; dmdealer.xyz unchanged (302). |
| Not done | Login with the user's own password not yet tested (set with `sudo set-dashboard-password`). Server database is empty; the 4 GB laptop database, collection, judge imports (`--no-sync`), CV batches and the weekly backup have not moved. |
| Checks | `pytest -q` 1462 passed; `ruff check .` clean; `ruff format --check .` clean; `pip check` clean; `git diff --check` clean. |

## 2026-12-17 — 7 CVs rewritten under the new rules (commit `96fc2d4`; judging repo `3d28172`, `1b2d04c`)

| Item | Result |
|---|---|
| Run | CV Writer, 194 s, 25 turns: 7 written, 0 failed; Refractal 15414, Carrot 19427, Hey Lieu 35908 on 2 pages (strong match), the rest on 1. The writer exceeded the 2-correction limit on 4132 (4) and 33275 (3). |
| Import | 7 ready, 0 open warnings, 1 min 38 s. |
| Fact check | 101 bullets compared with their cited profile lines, every tech item with its project, every skills item with the profile lists: nothing fabricated. One reworded README remark on 33275 ("The project documents a shared workflow for AI coding assistants") was removed by hand and the CV re-rendered; `INTERNAL_NOTES` now catches that wording (test added). A rules-text fix was reverted because changing `RULES_VERSION` would have made the 7 new CVs out of date. |
| Re-judge | Tether 2919 and Canonical 5008 (the only Eligible-pool jobs with verdicts from an older profile) handed to judge session `rejudge-2919-5008` (Judge A, one run). |

## 2026-12-17 — All 10 review changes applied to the CV writer (commit `96fc2d4`)

| Item | Result |
|---|---|
| Changes | Two pages for strong matches; overview line on every CV; functional headings, bold and merged bullets; tailored project tech lists; project opening line; posting technologies must appear (checker ERROR); "built with Claude" only when the posting asks for AI coding tools; "(team project)" in the name; spelling field removed (American); jobs without a current verdict skipped. Details in the handbook's Tailored CVs section. |
| Tried on real data | A new-style CV for Hey Lieu (35908) built from the real profile passed the checker with no errors or warnings and rendered with headings, bold and the overview line; it showed that page 1 holds about 40 counted lines, hence the 60-line two-page minimum. The 8 existing CVs are out of date (new rules version `22b2c305b4dd`) and are rewritten in the next batch; Tether 2919 is now skipped (no current verdict). |
| Checks | `pytest -q` 1452 passed; `ruff check .` clean; `ruff format --check .` clean; `pip check` clean; `git diff --check` clean. |

## 2026-12-17 — CV review fixes: schema limits in the rules, project heading width (commit `96fc2d4`)

| Item | Result |
|---|---|
| Rules | `CV_WRITING_RULES` now states every schema limit (tech at most 9, bullet 420 characters, 1-6 sources, 8 bullets a group, 5 groups, 4 project bullets, 6 projects, 10 skills rows, 20 items a row) and the one-line project heading. Test keeps the text in step with the schema. `RULES_VERSION` changed, so all 8 rendered CVs show as out of date until rewritten. |
| Heading width | `cvcheck.heading_width` / `PROJECT_HEADING_WIDTH` = 116 (bold name 1.1x + " | " + tech list): the user's own longest heading measures 114.6 and fits; 125.6 ran off the right edge in 3 of 8 PDFs (2919, 33275, 34046: Instagram project with 9 tech items). Now an ERROR. Test added. |
| Review | All 8 CVs read against profile v4, briefs and PDFs: no fabricated fact found; findings and proposals in the conversation of 2026-12-17 (one page vs the user's two-page original, Dubizzle overview line never used, no headings, sparse bold, untailored tech lists, project bullets without a "what it is" line, spelling field unused). |
| Checks | `pytest -q` 1446 passed; `ruff check .` clean; `ruff format --check .` clean; `git diff --check` clean. |

## 2026-12-17 — CVs after every collection, Good fit picks, Applications link (commit `485512e`, 2026-12-17, tag `tailored-cvs-cv-writer`)

| Item | Result |
|---|---|
| Good fit | A job marked Good fit on the dashboard is exported in the next CV batch without naming it, even from To review or with a senior title (`cvcloud._picked_good_fit`). Test added. |
| After collection | `scripts/cv_batch.sh` (new, tracked): pull judging repo → `cv import --apply` → `cv export` → commit/push sanitized `cv/`, `tool/`, `.gitignore` → prints READY or nothing queued. `work/collect_all.sh` calls it at the end. The assistant fires CV Writer on READY; the routine itself stays disabled with no schedule. Not yet run for real. |
| Import | Skips out/ files already imported unchanged (`unchanged`), so repeat runs re-render nothing. Test added. |
| Applications page | "CV you applied with" link when a kept copy exists. Test added. |
| Routine prompt | Compared with `cvrules.ROUTINE_PROMPT`: identical, no update needed. The checker in the judging repo's `tool/` predates the `$` fix; the next batch push replaces it. |
| GitHub login | STR-Fahad added to the GitHub CLI (active account; the other saved account kept, inactive). `git pull` of `work/judging-repo` now works from a non-interactive shell (checked: up to date at `48ef4ee`). |
| Checks | `pytest -q` 1444 passed; `ruff check .` clean; `ruff format --check .` 129 formatted; `pip check` clean; `git diff --check` clean. |

## 2026-12-16 — Tailored CVs end to end, CV Writer routine, cloud test (committed in `485512e`, 2026-12-17)

| Item | Result |
|---|---|
| Change | New `cvrules.py`, `cvcheck.py`, `cvcloud.py`, `cvstatus.py`; rewritten `cvbuild.py`; CLI `cv export|import|render|prompt`; dashboard CV line, `/jobs/<id>/cv`, `/jobs/<id>/cv/applied`, CV copy kept on Mark applied; `duplicates._relisted`; judging-repo `.gitignore` adds `*.pdf`, `*.tex`; AGENTS.md rule 5 CV exception. Tests `test_cvcheck.py`, `test_cvbuild.py`, `test_cvcloud.py`, `test_cvstatus.py`, one dashboard test, one duplicates test |
| Number rules | `100+` = at least 100; "more than"/"over" = strictly above; "up to" ≠ "under"; approximate kept. Regression tests added. `$` before a figure no longer counts as markup (found by the cloud run) |
| Review lines | Kept only with a quote from the bullet's own cited text; errors cannot be confirmed; states `ready` / `writer_confirmed` / `needs_review`; warnings stay in `status.json` and on the dashboard card, never in the PDF |
| Duplicates | Canibuild 33276 and 33275: same aggregator (Remote First Jobs), identical text and location, posted 16 s apart; the detector skipped all same-source pairs. Now linked when on an aggregator and posted within an hour: 132 links added, 0 removed, after `duplicates --apply` (2,157 links; `quick_check` ok) |
| Routine | "CV Writer" `trig_01QNr9jSeFeiQ7f3bwvwKtA7`: disabled, no schedule, manual, Sonnet 5.5, platform default effort (no effort field exists), no connectors. Judges A–E untouched |
| Cloud test | Exported 15414 (integrations), 4132 (AI engineer), 35908 (full stack) to the judging repo (`25e6d8d`, sanitized files only); run `cse_01EQWMvyHH1uYgegtffZDS3p`: 68 s, 11 turns, 3 written, 0 failed, 5 checks (4132: 2 corrections caused by the `$` rule), 0 REVIEW lines, 0 overflows; pushed `48ef4ee`. Local import re-checked all 3 and rendered them `ready`, one page each (estimated 34.8, 34.8, 35.8 lines). Import 4 min 18 s, almost all of it the ranking rebuild; one PDF compile about 5 s. Tokens are not exposed by the run log (3 rate-limit notices, none blocking) |
| Privacy check | Remote tree has no `.pdf`/`.tex`; no candidate name, email, phone or LinkedIn link in `cv/` (matches elsewhere are tracking links inside public postings) |
| Judging | Offline `judgecheck` on a current verdict (10011): OK; `judge.py` in `tool/` unchanged apart from line endings |
| Checks | `pytest -q` 1443 passed; `ruff check .` and `ruff format --check .` clean; `pip check` clean; `git diff --check` clean, new files checked too |
| Access note | `work/judging-repo` origin is now `https://STR-Fahad@github.com/STR-Fahad/job-scraper-judging.git`: without the user name git used another saved GitHub login, which cannot see the private repo. Network git works from the user's terminal, not from a non-interactive shell |
| Not done | Token measurement; Haiku comparison; Applications page link to the kept copy; nothing committed in the main repo |

## 2026-12-14 — Full collection, profile v4 carry-over and cloud re-judging (database and judging repo only; no code change)

| Item | Result |
|---|---|
| Collection | `collect --all`: 57 sources, 17,787 fetched, 7,884 new, 952 updated, 0 errors; exit code 1 only because 4 Day Week had 9 invalid records. `process`: 9,088 processed, 2,025 copies linked. First real collection of the four new job sites (307 new jobs) and the new boards |
| Carry-over to profile v4 | 1,623 verdicts made under profile v3 saved with `carry_over` (user decision: keep Eligible, To review and Ineligible, re-judge Unverified). Where v4 had only moved a CV line, the citation was pointed at the line in the same section holding the same exact quote; no quote or verdict was changed. Senior-titled Unverified jobs were carried over, not re-judged |
| Not carried over | 394 verdicts (8 Eligible, 5 To review, 252 Ineligible, 5 Too senior, 124 never shown): most quote CV lines reworded in v4. Old rows are kept; the user chose not to re-judge them for now |
| Judging | 1,021 jobs exported (317 Unverified re-judged, 704 new or changed; judging repo `93465b1`): 970 judged and imported with 0 rejected, 16 skipped, 35 left in 5 groups cut off by the usage limit and released again on 2026-12-15 |
| Result of the 970 | 12 Eligible, 27 To review, 450 Unverified, 481 Ineligible (`final-v4` tags at read time) |
| Dashboard after import | To review 28, Eligible 12, Unverified 451, Too senior 43, Ineligible 2,039, Applied 12 |
| Database | `PRAGMA quick_check` ok after the carry-over and after each import; 2,593 assessments under profile v4 |
| Cloud judges | A and B run every 2 hours. C, D and E (copies made 2026-12-14) are disabled and run only when the user says so; five at once reached the 5-hour usage limit in about 11 minutes |
| Limits | Himalayas stops at its 100-page cap (2,000 jobs), so older listings are missing. Some new jobs hold only about 300 characters of text: judges marked most Unverified or skipped them. A judge was seen cutting long posting lines to about 300 to 500 characters, so a condition deep in a line can be missed. The start-up verdict sync takes about 5 seconds per unchecked verdict. Scripts for the carry-over and fast import were one-off and are not in the repo |

## 2026-12-14 — Four job sites and seven company boards added (commit `0f0d27c`, tag `job-sites-and-boards-dec14`)

| Item | Result |
|---|---|
| Change | Collectors `railsjobs`, `pythonjobs`, `djangojobs`, `remoteyeah` (public RSS; details and the list of refused sites in the handbook). Boards: Smart Working (lever), Clipboard, Buffer, Kit, Consensys, Nethermind (ashby), Sourcegraph (greenhouse) |
| How the boards were chosen | 158 public boards (6,361 jobs) screened in a throwaway database; kept only those whose postings say Pakistan, APAC or worldwide. Large boards tied to a country or city were left out |
| Checks | Re-run before the commit on 2026-12-15: `pytest -q` 1385 passed; `ruff check .` and `ruff format --check .` clean (120 files); `pip check` clean; `git diff --check` clean |
| Live trial | Throwaway database, real config entries: 365 jobs, 0 invalid, 0 errors; Module 2: 231 Ineligible, 134 Unverified, 0 Eligible |
| Collected | Into `data/jobs.sqlite3` on 2026-12-14, 0 errors: Rails 8, Python.org 20, DjangoJobs 100, RemoteYeah 179; Clipboard 32, Kit 8, Smart Working 5, Consensys 4, Buffer 2, Nethermind 1, Sourcegraph 9. See the entry above for judging |
| Limits | Few of these companies' current jobs are non-senior engineering roles; the boards are mostly for future openings. The sites' feeds hold only the newest jobs, and Python.org and Rails are small |

## 2026-12-11 — Score-v7, judge-decided year lines, profile v4 draft (commit `cb2a3c9`)

Committed 2026-12-14 at the user's request (commit `cb2a3c9`, tag `score-v7-judge-year-lines`). Checks on the committed files: `pytest -q` 1362 passed; `ruff check .` and `ruff format --check .` clean (116 files); `pip check` clean; `git diff --check` clean. Not run again: a live collection, a judging run or a dashboard check. The limits below still apply.

| Item | Result |
|---|---|
| Change | Score-v7 (see handbook): judge-backed duty credit (MATCHED for met + work quote, else PARTIAL), skills-only or duties-only postings scored, employer-history years leave the score, job-board/heading lines excluded, more non-software titles filtered. Judges now decide year-line dismissals (`yearlines.clearly_asks_candidate`). Cloud rules gained a Duties section and no longer hard-code 15 months. |
| Checks | Full pytest 1362 passed; Ruff check and format clean; pip check clean; `git diff --check` clean |
| Offline re-check | 1,035 repo verdicts with exported files (no DB writes): credited duties about 82 to 705; scores 40+ from 15 to 76, 60+ from 8 to 27; 303 unscored now scored; 5 refused (nonreq verdict format). The other 1,006 verdicts have no exported job file and were not re-checked. |
| Database | Untouched. Every saved verdict is stale under score-v7 until re-imported (`judging-import`). |
| Profile | Version 4 approved by the user (hash `8773a216a9ad`, 24 months = Dubizzle 17 + Faradini internship 7) and saved as `data/candidate-profile.json` (git-ignored). The `candidate_profiles` table was dropped at the user's request (integrity ok); v2/v3 hashes kept in `previous_hashes` for carry-over, older profile texts only in the weekly backup. Every verdict is now stale (new profile hash); a full re-judge is needed, and the judging repo still holds the v3 `profile.json` until the next export. |
| Eligible rule | Cloud rules allow ELIGIBLE when the core stack is shown by real use in a project and the posting asks for no professional/production experience in it (`core_stack_project_evidence`, for a human to check). |
| Found | Judges said Eligible on only 8 of 2,041 jobs. Of the 76 jobs now scoring 40+ but judged Unverified, most carry a real location or office blocker; the rest are held back by "core stack only in projects" (project evidence never makes a core skill Eligible). |

## 2026-12-10 — Dec 8 to 10 work committed (commit `946f7db`, tag `screening-v320-remotejobs-weekly-backup`)

At the user's request, all pending work was committed: screening rules to `pakistan-0-3-v3.20`, the 4-year experience limit, the RemoteJobs.org collector and new boards, parallel collect workers, shared-database safety, the weekly backup script, the faster judging export and the dashboard applied-card buttons. Checks on the committed files: `pytest -q` 1305 passed; `ruff check .` and `ruff format --check .` clean (116 files); `pip check` clean. Not run again: a live collection, a judging run or a dashboard check. `.claude/` and `.handoffs/` stay local and untracked. The "Known limits" in the entries below still apply.

## 2026-12-10 — Faster judging export; waiting jobs sent to the cloud judges (commit `946f7db`)

`judgecloud.export_batch` now reads inside one `Store.snapshot()`: the expired-job scan ran four times per job (about 6.4 s per job, 0.24 s without it, identical output on three jobs). Full pytest 1305 passed, Ruff check clean (format checked on the two changed files), pip check and git whitespace check clean. About 1,287 waiting jobs exported in batches of 100 by the one-off `work/export_batches.py` (git-ignored) and both cloud judge routines re-enabled; verdicts are saved when the dashboard starts. Known limit: a push can collide with a judge's push; the one-off script retries, `judging-export` itself does not push.

## 2026-12-09 — One weekly backup replaces all other backups (commit `946f7db`)

User decision. Removed the built-in backups before migrations, new tables, the first judge import and link-check closures, and the written back-up-first rules. A Windows scheduled task runs `scripts/weekly_backup.py` every Sunday 12:00, replacing `data/backups/weekly-backup.sqlite3`; the first run succeeded. The old `jobs-*` backups (about 34 GB) were deleted at the user's request. Full pytest 1292 passed, Ruff check and format and pip check clean. Limit: the one copy is on the same disk and can be up to a week old.

## 2026-12-09 — Worldwide wording, sub-headings, look-back years (`pakistan-0-3-v3.18`); 24 jobs re-judged (commit `946f7db`)

| Item | Result |
|---|---|
| Change | On job-site sources, "we hire globally / welcome applications globally / work from anywhere in the world" sends a country-field block to a judge (`screening.worldwide_hiring`); sub-heading lines ("Web Fundamentals:") are not mandatory items in `decision._policy`; "3 years within the past 5 years" no longer reads 5 |
| Checks | Full pytest 1293 passed, Ruff check and format, pip check clean |
| Database | Backup `jobs-pre-screening-v318-*`; all jobs reprocessed; 41 Ineligible to Unverified, 1,163 current verdicts before and after |
| Re-judging | 24 flagged jobs sent to the cloud judges (judging repo `cdce065`), one manual run of A and B with schedules still disabled; 24 saved: 0 Eligible, 13 Unverified, 11 Ineligible |
| List | `work/flagged-jobs-2026-12-09.csv` (git-ignored): 511 flagged jobs with groups and before/after results; the other judgeable 114 not yet sent |
| Found, not fixed | Interview steps and application instructions inside a requirements block are forced to `req` and counted by the poor-fit rule (e.g. Senseon #28665: 4 of 22, really 4 of 7); up to about 70 open verdicts affected. Counterpart passes Module 2 because a "Work from Anywhere" perk cancels the US field; Xayn's CTO biography still counts. `judging-export` can reuse existing chunk names |

## 2026-12-09 — Misread rejections fixed (`pakistan-0-3-v3.20`, commit `946f7db`)

Found by auditing the 2,814 rejected jobs that would otherwise have been judged (warning-sign searches plus reading samples; not every job). Fixed: a company board that says "We hire globally" is no longer rejected by its own region label (Supabase, 22 jobs; the judge rules already say the same); a person's biography is not a requirement; "Preferably 5+ years" and "Around 5 years" are not strict; "In lieu of a degree, 5+ years" is not asked of the candidate; a wrongly decoded dash ("3â\x80\x935") no longer reads as 5; an office rule for employees in office locations or named cities does not reject; "students or graduates" is not students-only; "Anywhere, USA" means inside the USA. Checks: full pytest 1304 passed, Ruff check and format, pip check, git whitespace check clean. Database reprocessed (38,222 jobs, integrity ok): 45 Ineligible to Unverified (37 open), nothing the other way; judging queue 1,269 to 1,287; two judged jobs (#5191, #5199) have outdated verdicts. Known limits: pattern based; "work from anywhere" perks beside one country are still rejected; hybrid rules for some employees are matched by a few wordings only.

## 2026-12-09 — Required experience limit raised to 4 years (`pakistan-0-3-v3.19`, commit `946f7db`)

The user's choice. `screening.MAX_REQUIRED_YEARS = 4`: a required minimum over 4 years blocks. Full pytest 1293 passed, Ruff check and format, pip check, git whitespace check clean. Backup `jobs-pre-screening-v319-*`; 38,222 jobs reprocessed; integrity ok; 568 Ineligible to Unverified (456 open, 100 entered the judging queue), nothing else changed. Not changed: the judge rules and Module 3 still treat a total-experience minimum 12+ months above the approved 15 months as Ineligible. No judging run.

## 2026-12-08 — Module 2 experience reader fixed (`pakistan-0-3-v3.17`, commit `946f7db`)

| Item | Result |
|---|---|
| Change | Company history, biographies, benefit schedules and ages are not requirements (shared `yearlines.py`, used by Module 2 and the judge checker); a line opening with the years counts without a keyword; a bracketed aside no longer makes the years optional (a bare "(preferred)" still does) |
| Checks | Full pytest 1276 passed, Ruff check and format, pip check, git whitespace check clean |
| Database | Backup `jobs-pre-screening-v317-*`; 38,222 jobs reprocessed; integrity ok. Against v3.16: 295 Unverified to Ineligible, 45 Ineligible to Unverified. 26 saved verdicts no longer current (all were final Ineligible; none answered or applied to) |
| Limits | Pattern based; some company lines still count (for example a "PhD-level ... within the next 10 years" line). No re-judging done |

## 2026-12-08 — Judge can dismiss non-requirement year lines; Global location lines; relocation refusals (commit `946f7db`)

| Item | Result |
|---|---|
| Change | `not_a_requirement` verdict flag with a strict guard (`judge.py`, rules in `judgecloud.py` and `work/judgments/JUDGING_RULES.md`); "Location: Global" override and more relocation refusals (`screening.py`, `pakistan-0-3-v3.16`); tests in `tests/test_dismissed_years.py` |
| Checks | Full pytest 1257 passed, Ruff check and format clean; `pip check` clean before the last pattern edits |
| Real data | Guard allows dismissal on about 109 of 17,000 stored year lines (read by hand during tightening). Measured effect of the location edits: 32 Ineligible to Unverified, 30 relocation "No" postings back to blocked |
| End to end (database copy) | #22640, #20175, #15644 with their bad lines dismissed import as Unverified |
| Database | Backup `jobs-pre-screening-v313-*` (taken after a concurrent collection had already screened with an early draft); all 38,222 jobs reprocessed; 1,163 current verdicts before and after, none lost or changed |
| Not done | No re-judging or export. Module 2's own company-history misreads are unchanged. The running dashboard must be restarted before it imports verdicts using the new flag |

## 2026-12-08 — New sources and parallel collection (commit `946f7db`; full pytest 1209 passed, Ruff clean)

Added the `remotejobs` collector (RemoteJobs.org API, software categories) and boards Careem, Motive, Educative, Metabase and Mercor; Canonical disabled at the user's request (slow). `collect` now runs 4 workers: two on Greenhouse boards (one extra request per job), two on other sources, never two of those on one source (`runner.WORKERS`, `SLOW_SOURCE`). Each worker paces itself, so Greenhouse gets two paced streams. Greenhouse pay ranges are still fetched for every job (not changed, user's choice).

## 2026-12-08 — Arbeitnow visa sponsorship list; company and remotejobs.org search (commit `946f7db`; full pytest 1202 passed, Ruff clean)

`visa_sponsorship = true` on the Arbeitnow source also reads `?visa_sponsorship=true` and records `restrictions.visaSponsorship` (kept once seen); Module 2 and the judge treat it like a sponsorship offer unless the text refuses. Module 2 version unchanged (unmarked jobs behave as before). Live check of 2 pages of each list: 672 jobs, 468 marked, 0 errors; nothing saved, no collection run yet. Read-only search (ignored `work/profile-search-2026-12-08.md`, not judged): 83 company boards, 5,630 jobs, 44 new shortlisted; remotejobs.org 4,303 listings in four categories, 91 new shortlisted. remotejobs.org terms: free API without a key, 200 requests/hour, visible link back. No boards or remotejobs.org collector added.

## 2026-12-08 — Title-filter audit and source research (read-only; nothing added to the collectors)

| Item | Result |
|---|---|
| Title filter, before the keyword change | Open jobs not ruled out by Module 2 (copies, senior titles, non-English excluded): 1,122 passed, 1,024 dropped. Judges called 311 of 1,689 engineer/developer/programmer titles and 207 of 337 other-keyword titles not software engineering. Few real drops found (search by technical words only) |
| Suggested, not decided | Excluding sales, marketing, recruiter, lawyer, accountant, video editor and AI evaluator/trainer titles (keeping coding ones) |
| Motive (`greenhouse/gomotive`) | 182 jobs, 39 in Pakistan, 3 non-senior technical-type titles; suggested, not added |
| Other boards | About 35 checked by location field only; no non-senior technical role open worldwide or to Pakistan |
| Hacker News "Who is hiring" | Oct-Dec 2026 threads: 248 / 233 / 193 posts, 14 / 17 / 9 worldwide or anywhere. No collector built: free text, few fits; only the official API would be appropriate |
| Companies from the November thread | MixRank Junior Software Engineer (0-3 years, Python/PostgreSQL, global, $12K-24K, period not stated; listing online, openness unconfirmed). Evaboot Agentic Python Engineer (no years stated, worldwide, $60-120K; form not readable). ALBERT new graduates (website did not load; unverified). None is in the database |

## 2026-12-08 — Enveritas board enabled (local database setting; no code change)

`sources enable --source greenhouse --board enveritas`, then that board alone was collected (4 new jobs, 0 errors) and `process` ran (87 processed, 26,831 unchanged); integrity ok. #27012 Backend Software Engineer (Python/Postgres, remote/global) is Module 2 Ineligible (asks seven years); #27013 Junior Data Analyst is Unverified but its text limits it to Latin America; the other two are senior titles. Nothing was judged.

## 2026-12-08 — Several programs can use the database at once (commit `946f7db`; full pytest 1194 passed, Ruff and pip check clean, on a tree that also holds the title-keyword change)

The database file lock now covers only opening (setup and migration); SQLite makes saves take turns (60 s wait). Task locks refuse a second collect, `process` or saving link check; judging export/import waits its turn. Module 2 saves in batches of 100 with a 0.15 s gap, so an interrupted run keeps finished batches. Tried on a copy of the database: reprocessing all 26,914 jobs, three dashboard builds and a small save every 0.5 s ran together, longest save wait 2.1 s, no errors, integrity ok (without the gap the small saver failed with `database is locked`). Not run: a real collection alongside a judging import on the live database.

## 2026-12-08 — More job-title keywords (commit `946f7db`; full pytest 1194 passed, Ruff check and format, pip check clean; `git diff --check` only line-ending warnings)

`matching.ENGINEERING_TITLE` also accepts java, javascript, typescript, react, node.js, golang, ruby, php, django, fullstack, swe, dev (not "business/biz dev") and coding (not "medical/clinical coding"). QA, systems administrator and technical support were left out at the user's choice; "go" would match Go-To-Market titles. On stored open jobs not ruled out by Module 2 (copies excluded), 26 more pass the title filter, 3 of them English and not senior (#7452 Java Graduate program, #17562 ServiceNow Dev & BA, #21436 Super SWE). Not run: `judging-plan`, judging, a dashboard restart. (All of that work is now in commit `946f7db`.)

## 2026-12-07 — Relocation / visa sponsorship exception (code commit `a5e19b6`, tag `relocation-exception-gemini-removal`; full pytest 1172 passed, Ruff, pip check and git whitespace check clean)

The user would relocate for a sponsored job. `screening.relocation_offer` (Module 2 `pakistan-0-3-v3.12`) turns a country or remote-only block into UNVERIFIED when the posting offers visa sponsorship or relocation help; a refusal cancels it. The judge rules and a dashboard chip say the same. All jobs were reprocessed (backup `jobs-pre-relocation-*`): 127 unblocked, 78 software, no verdict lost. Known limit: bounded English wording; the dashboard has not been restarted on this code.

## 2026-12-07 — Gemini removed (commit `a5e19b6`; full pytest 1172 passed, Ruff clean)

Removed `gemini.py`, `gemini-check`, `match analyze/rescore/results`, the key setup script, the `google-genai` dependency and the `[matching]` request settings. Saved assessments are untouched. All 26,914 job fingerprints and the rule hash are identical before and after, so saved verdicts stay valid. Gemini-only tests were deleted; scoring tests now save through `tests/assessing.py`. Older entries below that mention Gemini are history.

## 2026-12-07 — Judges get long descriptions too (commit `a5e19b6`; 1205 tests passed before the Gemini-only tests were deleted)

Judge exports and `judging-plan` no longer refuse or leave out descriptions over 12,000 characters. Job fingerprints are unchanged, so saved verdicts stay valid. 306 stored jobs are over the old limit (279 active, longest 21,811 characters). Not yet run: a real export or cloud judging of one of them.

## 2026-12-05 — Full audit; rolling-feed closures and outdated verdicts fixed; data repaired (code commit `5774e07`, tag `rolling-feed-closure-outdated-verdicts-audit`; tests 1186 passed, Ruff clean)

| Item | Result |
|---|---|
| Audit | 1168 tests passed in normal order and three shuffled orders; line coverage 93.2% (stdlib `sys.monitoring`; lowest `cli.py` 73%, `http.py` 72%: link-probe Retry-After untested); broader Ruff rules: every string-built SQL statement uses fixed table/column names only; database integrity ok, no orphans except 2 answers for deleted job #5381; dashboard probes: foreign Host 403, missing/bad CSRF 403, foreign Origin 403, oversized body 400, path traversal 404, loopback only, strict CSP; no secrets or private files in tracked files or history; ~3,100 real postings parse with no errors (max 43 ms); malformed payloads give only `CollectionError` for every collector. Known: a 100k-character pathological text takes 28 s in `screening.experience` (quadratic regex search; real postings under 45 ms); a test leaves read-only connections open (ResourceWarning); backups use ~17 GB |
| Bug: rolling feeds closed live jobs | `finish_scan` closed every job missing from a complete scan, but aggregator feeds are rolling windows (Jobicy about 4 hours, Arbeitnow 7 days, Remote OK newest 100). 5,902 Arbeitnow and 200 Jobicy jobs had been closed this way, incl. 278 judged Eligible/Unverified (10 of 17 sampled pages still live). Fix: `storage.FULL_LIST_SOURCES` (greenhouse, ashby, lever) alone close on absence; other sources close via the link check or `_close_unseen` (nothing confirmed for `UNSEEN_DAYS` = 45: feed sighting or live link check); `linksync._reconfirm` re-checks up to 60 open feed jobs unconfirmed for 30 days at each dashboard start (the nightly cloud link check normally confirms them) |
| Bug: verdicts lost to a footer flip | Arbeitnow alternates two versions of its own footer; each flip changed the stored description, so the job's fingerprint and 126 judged Arbeitnow jobs' verdicts went stale, and the plan never queued them again (any old assessment counted as judged). Fix: `normalization.keep_known_footer` in `upsert`; `judgeplan.build_plan` counts a job as judged only for its current fingerprint (outdated ones are planned again, even if an old hand-made plan lists them); `judging-export` re-sends an outdated job once per text version |
| Data repair 2026-12-05 | Backup `jobs-pre-reopen-20261204T200508Z.sqlite3`. Live pages of the 313 wrongly closed jobs worth having (relevant, not senior-unjudged, not judged Ineligible): 234 live and reopened, 75 removed, 4 unknown (Jobicy 403). 123 of 126 outdated Arbeitnow verdicts restored by putting the judged footer back (only when the saved fingerprint then matches exactly). Current verdicts 1,014 to 1,343; Eligible + To review 14 to 18 (incl. #2919 Tether, a Good fit answer that had vanished); plan: 34 to judge (17 changed since their verdict) |
| Location rules | `decision.LOCATION_OPEN` covers `region` (`remote_region_condition_unclear` no longer reaches To review). Judge rule: a posting's own "Remote - United States" / "U.S.-based" wording beats an aggregator's anywhere field. Re-judged #6043, #19413, #21287, #21911, #15114: Reddit #19413 Ineligible, GitLab India #6043 and #15114 Unverified, Appsilon #21287 and Ravelin #21911 still To review (no stated region condition). A broader "unclear eligibility line" gate was tried and reverted (it would have demoted 9 jobs incl. your chosen #5040/#5106/#5122) |
| Duplicates | A copy is not hidden while its kept job has no active posting (`read_links`). Copies naming different countries (exact names; only UK/US/USA/UAE as short codes, so "CA" is not Canada) stay apart even against a company board: 47 unfolded, 549 links remain |
| Known limits | Re-confirmation depends on starting the dashboard (it imports the nightly cloud results and runs `_reconfirm`). Module 2 still trusts aggregator location fields. 4dayweek.io's licence excludes bulk reproduction; about 2,475 jobs were pulled (user's call). The 5,800 other wrongly closed jobs stay closed (Module 2 Ineligible, not software, senior, not English) |

## 2026-12-04 — Duplicate folding, contract rule, Arbeitnow footer fix (code commit `6c6a70c`, tag `duplicate-folding-contract-rule-footer-fix`; tests 1166 passed, Ruff clean)

| Item | Result |
|---|---|
| Duplicate folding | New `job_scraper/duplicates.py` and table `job_duplicates(job_id, canonical_id, similarity, reason, linked_at)` (additive; backed up as `jobs-pre-duplicates-*.sqlite3` before first use). Copies: same normalized company and title, different sources (a repeat inside one source is another office), descriptions at least 70% alike (word-set overlap). Kept job: one you answered or applied on (never folded away), else a company board (greenhouse/ashby/lever), else an already judged one, else the longer description. Two aggregator-only copies that disagree on "worldwide" stay apart (76 such pairs). Never merged or deleted: a copy keeps its row, assessments and history. `process` now links new copies (Module 2 step; `output["duplicates"]`), `judging-plan` leaves them out ("copy of another source's job"), the dashboard folds them under the kept card ("also on ...") and refreshes when links change (`signature` includes the table). `duplicates [--apply]` is a dry run by default. Applied 2026-12-04: 436 links in 1,204 candidate groups, 0 of your answered or applied jobs folded, no chains, integrity ok; e.g. Reddit #20390 folds under #19413. Judging plan after linking: 67 copies left out, 4 to judge |
| Contract rule | The judge rules (`judgecloud.CLOUD_RULES`, `work/judgments/JUDGING_RULES.md`) no longer cap contract/freelance/temporary roles at UNVERIFIED; they are judged like any other role. Module 2 never had a contract rule (1,339 of 1,832 contract-like jobs were Module 2 Ineligible for geography). Re-judged the 29 contract jobs held for fit or unclear location (chunks `20261204-01..03`, judging repo `f3a83db`): 28 saved with `replace` (the cache made the import take 2 minutes), 1 skipped (#16743, footer problem below). Judge decisions: 25 Unverified, 2 Ineligible (on-site), 1 Eligible (#17653 SME Careers Ruby Engineer; Himalayas lists Pakistan among 15 allowed countries; an expert-network sign-up with no live project). Final decisions after the tool's rules: 1 Eligible, 1 To review, 4 Unverified, 22 Ineligible |
| Arbeitnow footer | Every Arbeitnow posting ends with "Find / Jobs in <country> / on Arbeitnow"; when Requirements was the last section the checker required findings for those lines (`missing_explicit_requirement_segment`: #16743, #10251, #8756). `evidence._site_footer_ids` now skips the trailing footer segments only; a real requirement line is still required. Stored text and item ids are unchanged, so no saved judgment goes stale |
| Verdict cache check | Live: after the first full sync built `data/verdict_sync_cache.json`, a manual import skipped 892 of 920 files and took 2 minutes (the first pass took about 38 minutes) |
| Arbeitnow footer jobs re-judged | #16743, #10251 and #8756 (chunk `20261204-04`, judging repo `69ee23e`) judged without a checker error and saved (#16743 needed `replace`, because an older judgment of it existed): all three Unverified (#8756 not software scope; the other two office location unverified or insufficient evidence). None eligible |
| Himalayas depth trial (failed, reverted) | A side session suggested `max_pages` 100 to 200 for Himalayas. Run 2026-12-04: 4,000 fetched, 3,936 new (run stopped at the page limit, so it closed nothing). Module 2: 3,889 Ineligible (3,877 for geography: country lists without Pakistan), 47 Unverified (13 with software-style titles), 133 folded as copies of other sources, 150 more links in total (586). Only about 10 of the 3,936 (0.25%) reached the judging pool; judged in round 4 (chunks `20261204-05..06`, judging repo `60c89db`, 10 jobs exported, all 10 saved): 0 Eligible, 0 To review, 1 Unverified (#23251 Invisible Technologies, Python Coding Specialist, AI Trainer), 9 Ineligible. Result: 0 of 3,936, far under the 1-in-100 bar, so `max_pages` is back at 100 in `config.toml` (a comment records the trial). The 3,936 jobs stay in the database, all Module 2 Ineligible or Unverified |
| Contract-only boards (side session, 2026-12-04) | Arc.dev: terms ban scraping, not allowed. Dice, Jobspresso, Authentic Jobs: skipped (robots.txt blocks feeds or no feed or API). Company boards (Mercor, Labelbox, Turing, Invisible, SuperAnnotate): real but almost only full-time, US-based. Alignerr, micro1 and SME Careers: no public board. Remotive and Jobicy already carry a job type field that could be filtered client-side. Nothing was added |
| Known limits | Duplicate detection needs the same normalized company and title, so a renamed title is not caught. The link sync's import, pull and publish steps show their name but no count in the progress box (the re-check step shows one). The Himalayas page for #17653 returns 403 to automated requests, so the posting was checked from stored data only. Cloud routines stay enabled and fire every 2 hours |

## 2026-12-03 (evening) — Sync progress box, verdict cache, new-source collection and third judging round (code commit `6bbde62`, tag `sync-progress-box-verdict-cache-rss-ampersand`; tests 1152 passed, Ruff check and format clean)

| Item | Result |
|---|---|
| New sources collected | `realworkfromanywhere` first failed ("Invalid XML": a bare `&` in an image URL of its feed); `feedxml.rss_items` now escapes bare ampersands (test added), its cooldown row was cleared after a DB backup and it collected 125 jobs. `remotefirstjobs` 514 new (8 feeds), `fourdayweek` 2,475 new of 2,482 (7 records dropped: no company object). 3,114 new jobs in total; database integrity ok |
| Judging round 3 | Plan after the new sources: population 2,507, to judge 227; exported 223 jobs in 25 chunks (`chunk-20261203-36..60`, judging repo `5618a65`), both routines judged all 223 in about 20 minutes. Saved by the dashboard start-up sync (not by hand): all 223. Final tabs: 0 Eligible, 3 To review (#21287 Appsilon, #21911 Ravelin, #20390 Reddit Signals — the same job as the already rejected #19413 from another source), 23 Unverified, 197 Ineligible. Main judge reasons: location or residency condition (91), on-site (38), remote region unclear (33), not software scope (33) |
| Sync progress box | New `job_scraper/syncstatus.py` (`SyncStatus`). While the dashboard's start-up sync runs, every page shows a box with the current step, a progress bar for counted steps (verdict check, link re-check) and the elapsed time; `/sync` shows it larger and reloads every 5 seconds (meta refresh only while running; no script, the CSP is unchanged). Progress hooks: `judgecloud.import_verdicts(progress=)`, `linkcheck.check_links(progress=)`, `judgesync`/`linksync` `progress=`. Reporting only; sync logic unchanged |
| Verdict cache | New `job_scraper/verdictcache.py`: `data/verdict_sync_cache.json` (ignored by Git). `import_verdicts(cache_path=)` skips a verdict whose file hash, job payload hash, approved profile hash and judgment rule hash are unchanged since the last check; cached rejections are still reported; entries expire after 7 days; a cached "already saved" is confirmed against `ai_assessments` first; `replace` jobs and dry-run accepts bypass it. Only `judgesync` passes `cache_path`: `judging-import` (manual) always does the full check. The sync log entry gains `not_rechecked`. Delete the file to force a full check. Reason: every start re-validated all ~920 verdict files (about 30 minutes holding the DB lock) |
| Known limits | The cache is not yet proven on a live sync: the first sync after the restart builds it (still slow once). The link sync is unchanged (re-checks up to 300 unknown links each start). The same job on two aggregators is still not merged (Reddit Signals #19413 and #20390); exact dedup only (source key and canonical URL). The progress box has not been looked at in a browser, only through tests and one HTTP fetch of `/sync` |

## 2026-12-03 — New free sources, We Work Remotely size cap, second judging round (code commit `7919447`, tag `new-sources-4dayweek-remotefirstjobs-rwfa`; tests 1132 passed, Ruff check and format clean)

| Item | Result |
|---|---|
| New sources (code only, NOT yet collected) | `fourdayweek` (4dayweek.io public v2 JSON API, no key; only `category=engineering&work_arrangement=remote`, 100 per page, `max_pages = 30`; plain-text description, salary in cents converted, apply link is the 4dayweek.io job page), `remotefirstjobs` (8 skill RSS feeds under `/rss/jobs/<skill>.rss`, jobs deduped by guid; its JSON API is disallowed by robots.txt and is not used; no location field) and `realworkfromanywhere` (one RSS feed; no location field). New shared helper `collectors/feedxml.py` (DTD refused, `rss_items`, `split_company`). All three are enabled in `config.toml`, paced with the aggregator rules (5 s interval, 6 h cooldown) and store the source credit and link back |
| Terms read 2026-12-03 | 4dayweek.io: API licence needs credit and a link back, 60 requests/min per IP, no competing job board; scraping its HTML is banned. Remote First Jobs: credit the site, do not republish. Real Work From Anywhere: no terms page found, robots.txt allows the feed. NoDesk (no feed; terms forbid scraping) and Recruitee (token required from 10 Feb 2027) were dropped; Workable, SmartRecruiters, Personio and RemoteJobs.org (unreachable) were not verified |
| We Work Remotely | `HttpClient.get(..., max_bytes=2_000_000)` and `MAX_FEED_BYTES = 8_000_000` in its collector: the category feeds now exceed 2 MB. Re-collected after clearing its cooldown row (database backed up first): 561 fetched, 554 new. `remoteok` and `weworkremotely` are enabled again (user, 2026-12-03) |
| Collection | Full run 2026-12-03: about 5,183 new jobs (Arbeitnow 2,429, Himalayas 1,998, Jobicy 100, Remote OK 100, We Work Remotely 554, Working Nomads 2); database 19,864 jobs, integrity ok. 13 new company boards (from the remoteintech list) were enabled earlier the same day |
| Judging round | Plan: population 2,046, to judge 315 (313 exported in 35 chunks, profile hash `10af4f2518e9`). Both cloud routines judged all 313; 311 verdicts imported (0 rejected from the batch, 2 skipped by the judges: #16305 checker deadlock on a Go requirement, #17475 Portuguese posting). Final decisions: 4 Eligible (3 are `good_enough_fit` and sit in To review, 1 judge-eligible in Eligible), 56 Unverified, 251 Ineligible. The import also reported 232 older verdicts rejected for `job_fingerprint_mismatch` (job text changed since judging); they were left as they were |
| Known limits | The three new sources have not been run against the live sites (tests use mocked transport). A dashboard started with sync holds the database writer lock for a long time, so `collect` and `judging-import` cannot run until it stops. The routines stay enabled and fire every 2 hours |

## 2026-12-01 to 2026-12-02 — Cloud judging, verdict sync, senior set-aside, backup prune, parser fix (committed `b520977`, tag `cloud-judging-verdict-sync`, 2026-12-02; tests 1112 passed, Ruff clean; not yet tested: `dashboard` start with the new verdict sync, a night routine schedule)

| Item | Result |
|---|---|
| Senior set-aside | Unjudged jobs with a senior-type title (`decision.SENIOR_TITLE`) are no longer queued for judging: `work/judgments/next_jobs.py` (ignored helper) skips them (196 of the 381 remaining) and the Focus page counts them separately ("set aside without judging", `counts.final.not_judged_senior`). Display and queue only; no tag, assessment or database change |
| Backups | New `job_scraper/backups.py` and command `backups-prune [--keep-days 14] [--keep-newest 3] [--apply]`: lists (dry run by default) database backups older than the limits; only `jobs-*.sqlite3` files and their `-wal`/`-shm` leftovers are ever listed. Dry run on 2026-12-01 listed 30 files (3,560 MB); nothing deleted yet (awaiting the user's approval) |
| Freshness line | The Focus page shows last collection, the oldest source's last-seen date (with a warning at 7 days or more), last judged and last link sync (`focus.freshness`, read-only) |
| Status doc | Entries from 2026-11-16 and earlier moved to `PROJECT_STATUS_ARCHIVE.md` (status file 62 KB to 33 KB); the handbook was not changed beyond new bullets |
| Collection | A fresh collection of every enabled source was started on 2026-12-01 with `work/collect_all.sh` (ignored): the first source, Arbeitnow, fetched 6,010 jobs, inserted 5,321, updated 404 and closed 4,113 old jobs the feed no longer lists (closed, not deleted). Himalayas, Jobicy, Remotive, Working Nomads, Greenhouse and Ashby follow, then `process` (Module 2) |
| Collection result | Finished 2026-12-01 with no errors: about 7,440 new jobs (Arbeitnow 5,321, Himalayas 2,000, others small) and 4,224 closed (Arbeitnow 4,113); active listed jobs 6,406 to 9,894, closed 173 to 4,539. `process` screened 12,742 jobs: Ineligible 6,203, Unverified 8,252, Eligible 0. Himalayas fetched exactly 2,000 (100 pages) and closed none, so it may be capped. Greenhouse takes about 5 minutes per board |
| Judging plan | `work/judgments/NEW_COLLECTION_PLAN.md` (ignored): 696 unjudged, active, non-senior jobs with descriptions of 12,000 characters or fewer, in three tiers (252 profile-matching titles, 373 other, 71 profile-gap titles); `next_jobs.py` reads it after `NEW_POOL_PLAN.md`. At about 30 verdicts per hour the whole backlog (881) is about 29 hours |
| Language filter | New `job_scraper/language.py` (`foreign_language`): a conservative function-word check that names a posting as German, French, Dutch, Spanish or Italian only when it clearly is. `work/judgments/next_jobs.py` uses it to set such postings aside: 410 of the 862 remaining jobs (248 of the 696 in the new plan). Check on real data: all 16 postings the judge had skipped for language are caught and none of the 987 judged jobs is flagged. 4 tests in `tests/test_language.py` |
| Automatic judging plan | New `job_scraper/judgeplan.py` and command `judging-plan` (offline): rebuilds `work/judgments/NEW_COLLECTION_PLAN.md` from the current data with the cheap filters (already judged, logged skipped, in an older plan, not active, senior title, not English, description over 12,000 characters) and orders the rest in three tiers. `work/collect_all.sh` runs it after Module 2 screening, so every collection ends with a fresh plan. First real run: population 1,663, 435 to judge (147 / 245 / 43 by tier), 603 senior, 234 not English. 4 tests in `tests/test_judgeplan.py`; suite **1082 passed**. The dashboard note still counts non-English jobs under "not judged yet" (only senior titles are counted separately there) |
| Lean judge packets | `match judge-export --no-profile` (`export_packet(include_profile=False)`) leaves the CV segments and skills out of the packet and writes them once to `profile-<hash12>.json` beside it; the packet names that file. Measured on a real packet: 136 KB to 39 KB (29%), because the CV is 63 KB and identical for every job. Validation never reads the packet, so verdicts and fingerprints are unchanged. 2 tests in `tests/test_judge.py`; suite **1084 passed**. Cause of slow judging today: idle time (collection lock, stops, a session that ended its turn while waiting) and three parallel imports fighting over the single writer lock, not the per-job work (median 51 s between saves in a burst) |
| Postings with nothing to score | `judge.validate` now saves a session verdict WITHOUT a fit score when the only coverage failures are `missing_skill_requirements`, `missing_responsibilities` or `incomplete_job_requirements` (a prose-only posting) and the decision is UNVERIFIED or INELIGIBLE (`allow_unscored` through `evidence.resolve_job_requirements`, `requirements.resolve_classifications`, `matching.score_resolved`/`_assessment`). The result carries `unscored: true`, score 0, ceiling 100, interpretation `unscored_no_stated_requirements`. An ELIGIBLE verdict for such a posting is refused, and `decision.py` never turns an unscored job Eligible (score or `good_enough_fit`). The Focus card shows "no score". Rule hash unchanged: the 1,254 session verdicts under the current hash stay current; 37 others became stale because the 2026-12-01 collection changed their posting text. 4 tests in `tests/test_judge.py`; suite **1088 passed** |
| Parser: block headings end Nice to Have (committed `b8a094a`, tag `to-review-share-parser-headings-rejudge`, 2026-12-03) | `requirements.LEAVES_PREFERRED`: while the section is preferred, a heading such as `Your Profile`, `Who you are`, `What you bring` (requirements) or `What we offer`, `Perks` (benefits) starts a new section; before, an unrecognised heading kept `preferred`, which hid job 11130's `5-8 years` line (and perk lines) under Nice to Have. Item boundaries and ids are unchanged. Effect on stored data: 54 jobs change section labels (755 lines preferred to benefits, 45 preferred to requirements); of the 37 judged ones only #6544 and #11130 gain mandatory lines, and saved verdicts keep their old kinds, so those two need a re-judge to benefit. `REQUIREMENT_VERSION` was not bumped on purpose (it would make every saved assessment stale). 2 new tests; 1114 passed, Ruff clean. The cloud bundle needs a refresh before the next judging run. |
| Re-judge export and import (committed `b8a094a`, tag `to-review-share-parser-headings-rejudge`, 2026-12-03) | `judging-export --jobs 11130,6544,...` exports named jobs first even when already exported or judged and removes their old `verdicts/N.json` / `N.skipped.txt` in the judging repo so a cloud judge sees them as unjudged; `judging-import --replace IDS` saves the new verdict as a new revision (`claude-session-2`, old row kept) instead of skipping it as already saved. 2 new tests; 1116 passed, Ruff clean. First use: 12 jobs (#11130, #6544 and the 10 skipped ones) plus up to 24 unjudged, in 4 chunks. |
| To review threshold lowered (committed `b8a094a`, tag `to-review-share-parser-headings-rejudge`, 2026-12-03) | `decision.GOOD_ENOUGH_SHARE` 0.6 to 0.5 (user decision 2026-12-02: loosen the To review tab and tighten as picks accumulate). On the stored data it moves exactly #5040, #5106 and #5122 (all Canonical, Python) from Unverified to the To review tab (`good_enough_fit`); nothing else changes. Poor-fit settings are unchanged (4 mandatory lines, 25%). `tests/test_decision.py` updated (2 assertions at the old 50% line); 1112 passed, Ruff clean. The running dashboard needs a restart to show it. Earlier evidence for caution: 9 of 11 good-enough tags were rejected in the first calibration. |
| Cloud judging (live) | Routines `Job Judge A/B (cloud)` (no connectors) claim chunks with one fixed shell script (`git fetch`+`reset`, first chunk with no `claims/<chunk>` file and unjudged jobs, push the claim; a rejected push re-picks). First test: two judges claimed the same chunk because a judge reused its old chunk name after a rejected push; fixed with the script. Second test: no overlap, one judge finished 3 chunks (27 jobs, all OK) in about 5 minutes. No recurring schedule yet. |
| Experience parser: benefits | `experience.parse_requirement` no longer reads `sabbatical after 4 years`, `a raise every 2 years` (`SCHEDULE_BEFORE`) or `2.5 years after launch` in a posting that mentions `industry` elsewhere (the gap rule now looks only at the words after the quantity). Checked on 80,410 stored posting lines with digits or year/month words: 103 changed, all benefit, tenure or history lines (4 fragments `after 2+ years.` are ambiguous). Cloud rules (`CLOUD_RULES`) gained recipes for `mandatory_item_discarded`, `experience_minimum_misclassified`, `experience_verdict_contradicts_python`, `credit_without_cv_evidence`. |
| Verdict sync on dashboard start | New `job_scraper/judgesync.py`: when the dashboard starts (not with `--no-sync`) one background thread first pulls `work/judging-repo` (read-only, never pushes) and saves its accepted verdicts with the same validated import as `judging-import --apply`, logging to `data/judge_sync.log`, then runs the link sync. Rejected verdicts are listed in the log. Best-effort: a failed pull still imports what is local. |
| Cloud judging (pilot) | New `job_scraper/judgecloud.py` and commands `judging-export` / `judging-import` (dry run unless `--apply`), plus `python -m job_scraper.judgecheck` for the cloud judge: jobs, lean packets, the approved CV profile (11 KB, no contact details), a cloud rules file and a bundled copy of the code are exported to the private repo `STR-Fahad/job-scraper-judging` (local clone `work/judging-repo`, ignored); cloud routines (Claude Sonnet 5.5, no connectors) each take one chunk, write verdict files and check them offline with the importer's rules (`judge.check_with_context` / `check_offline`, same answers as the importer); verdicts are validated and saved locally. Offline checker equals importer on tests; every bad line of a verdict is now reported at once (`EvidenceError.all_errors`). Pilot on 2026-12-02: 2 routines, 5 jobs each, 106 s and 146 s, 8 verdicts accepted by a dry-run import (0 rejected), 2 skipped for checker false positives. Fixes after the pilot: `cffi` in the cloud requirements, `.gitignore`, a cloud rules file with a checker-problem guide, a separate packet folder per chunk. Not verified: a 5-judge night run, the cost per verdict (the 5-hour usage rose 30% to 36% with the author's own work included), the cloud run cap (unknown), saving the pilot verdicts (dry run only). The offline `judge.job_data`/`profile_data` exports carry public posting text and the CV profile; the repo is private |
| Experience parser: company history | `experience.parse_requirement` no longer reads company or people history as an experience minimum: a named or third-person subject (`Clay spent 18 years at Google`, `Fastned has spent nearly 15 years building ...`) via `HISTORY_BEFORE`, and a time gap (`a report that lands 2 years after the program ends`, `3 years later`) via `GAP_AFTER` when the text states no experience words. `You have spent 3 years ...` and `2 years of experience after your degree` still parse. Found by two cloud-judged jobs (#9678, #9770) that the checker forced out. Regression check against the old parser on 74,492 stored posting lines containing digits or year/month words: exactly 10 lines changed, all people or company history (none a real requirement). 2 new test groups in `tests/test_experience.py`; suite **1105 passed** |
| Backups | The dry run was applied on 2026-12-01 with the user's approval: 30 old backups deleted (3.5 GB freed); 12 database backups (6.0 GB) remain |
| Verification | Full suite **1074 passed**; Ruff clean |

## 2026-11-27 — "Too senior" tab on the dashboard (code commit `fc8b56d`; tag `too-senior-tab`)

| Item | Result |
|---|---|
| Change | `dashboard/focus.py`: an Unverified job whose title matches `decision.SENIOR_TITLE` (staff, principal, lead, head of, director, vp, manager, architect, senior, sr) is shown under a new **Too senior** tab instead of Unverified. Derived at read time: no tag, assessment or database change; a Good fit pick still moves it to Eligible; Eligible and Ineligible jobs are not moved |
| Why | Of 32 jobs the user marked Not for me on 2026-11-27 (all Unverified), 14 were senior or management titles |
| Verification | Full suite **1066 passed**; Ruff clean. On the live data the focus counts are Eligible 5, Unverified 51, Too senior 39, Ineligible 753, Applied 3 |
| Not verified | Not yet seen in a restarted dashboard; the title regex is the existing one used by the good-enough rule, so some non-seniority titles containing "lead" or "architect" will also move |

## 2026-11-27 — Link sync on dashboard start (code commit `8655988`; tag `judge-location-items-and-link-sync`)

| Item | Result |
|---|---|
| Change | New `job_scraper/linksync.py`: when the dashboard starts it runs in the background `git pull --rebase` in `work/links-repo`, `link-import --apply`, a laptop re-check of only the sources whose last link check was "unknown" (`check_links(only_unknown=True)`), then a refreshed `export.json` committed and pushed. Each step is best-effort and logged to `data/link_sync.log`; the dashboard banner shows a one-line result. `dashboard --no-sync` turns it off. Link-check backups are now made only when a source is about to close, and the newest 3 are kept (`BACKUPS_KEPT`) |
| Why | The cloud checker is blocked (HTTP 403) on `arbeitnow.co.uk`; the same pages return 410 from the laptop. Jobs the user marked "removed" in the dashboard sat in Unverified because the cloud only said "unknown" |
| Verification | Full suite **1064 passed**; Ruff and `git diff --check` clean. A start from the user's Terminal pulled correctly; an export committed but not pushed by an earlier start is now pushed on the next start. Tests use a real git repo with a local bare origin. Live start (run from the assistant's shell): re-check of unknowns checked 63, 41 live, 1 first removed check, **20 closed**; the pull and push failed there because that shell's GitHub login is a different account (the repo was not found), so the export is committed locally and unpushed |
| Not verified | A start from the user's own terminal (their GitHub login) pulling and pushing; the rebase pull was added after that live start and is covered only by the unit tests |

## 2026-11-25 — Judge can quote the location field (code commit `8655988`; tag `judge-location-items-and-link-sync`)

| Item | Result |
|---|---|
| Change | `judge.py` (`location_items`, packet and validation) and `requirements.py` (id pattern `[RL]\d{3,}` and the location exemption from `restriction_discarded`); 11 new tests in `tests/test_judge.py`. Built and tested in a scratch clone first, then copied in. Details in the handbook |
| Why | Aggregator and board feeds state the hiring region only in the location field ("Remote Canada", "USA - New York", "United Kingdom (Remote)"), so the judge could not quote it and returned Unverified (`remote_region_condition_unclear`) |
| Verification | Full suite **1055 passed**; Ruff, `pip check`, `git diff --check` clean. On a COPY of the database: 40 of the judge's existing verdict files still validate; real packets show `L001` for Arbeitnow cities, Greenhouse "Remote Canada" and a multi-city Ashby list; 8 real judged jobs imported with a location condition and became INELIGIBLE (`session_judgment_ineligible`); adding nonreq location items left the score, findings and ceiling of 8 real judged jobs (scores 9-25) unchanged. A first run showed "Remote UK" (9 characters) rejected by the 12-character quote rule, fixed by allowing 3 characters for location items |
| Effect on saved data | None: no saved verdict, fingerprint or rule hash changed; judged jobs are not re-judged automatically. 60 of the 130 current Unverified jobs have a location field and a location or region reason code from the judge and are candidates for a re-judge (the user decides) |
| Not verified | The judge session has only just been told to use the new items, so no real verdict with a location item has been saved in the live database yet; a re-judge of the 60 has not been run |

## 2026-11-25 — First cloud results applied: 149 dead postings closed (code commit `255e515`; tag `cloud-link-check-and-parser-windows`)

| Item | Result |
|---|---|
| Cloud runs | Two runs of the cloud routine (24 Nov 17:09 UTC test run and the scheduled 25 Nov 05:06 UTC run) each checked 767 links: 550 / 548 live, 149 / 151 removed (141-142 Arbeitnow HTTP 410, 5 Ashby 404, 2 Remotive 404, 1-2 Greenhouse redirect to the board page), 68 unknown (HTTP 403: 61 Arbeitnow, 6 Greenhouse, 1 Himalayas). No result flipped from removed to live |
| Import | `link-import work/links-repo/results --apply` after a dry run: 1,534 results recorded, **149 sources closed** (removed on both days), 0 invalid, 0 unknown jobs; verified backup `data/backups/jobs-pre-linkcheck-20261125T163248482422Z.sqlite3` (git-ignored); integrity ok, 0 foreign-key problems, 6,897 jobs kept; none of the user's applied or saved jobs was closed. Effect: judging pool 1,360 to 1,211 jobs, awaiting a verdict 575 to 438, tool Eligible tag 9 to 7 (Nexoya and ElevenLabs, both rejected by the user, are gone) |
| Schedule | The cloud routine now runs every second day at 04:00 Karachi (`0 23 */2 * *` UTC); the local daily scheduled task was deleted and its in-progress run stopped before it wrote anything |
| Numbers | Tool Eligible tag 7; dashboard Eligible (to apply to) 4: three Canonical roles and Tether; applied 3 (Wise Pelican, Supabase, GitLab) plus 1 saved (Canonical frontend) |
| Open | Importing the cloud results is a manual step; `export.json` must be refreshed with `link-export` after new collections; each `--apply` import saves a full backup (about 660 MB): the backup policy (only when something closes, or keep the newest 3) is undecided; 68 links stay unknown (403) |

## 2026-11-24 — Cloud link-check exchange and experience-parser fix

| Item | Result |
|---|---|
| Parser fix | `experience.py` `TIME_WINDOW_BEFORE`: a quantity right after "over/in/during/within/across the last/past/previous N years|months" is a look-back window, not an experience minimum. Extended the same day to forward-looking windows ("shaping the next 25 years of technology", "the coming / following N years"), which the judge found still parsed as a 25-year minimum (job 5502 was saved with that bogus item and showed INELIGIBLE experience_gap; it was sent back for a re-judge). Found when the judge had to skip about 55 Mozilla postings whose boilerplate says "...shaped the internet for the better over the last 25 years" (read as a 25-year requirement). Real requirements still parse ("3 years of experience over the last 5 years" = 36 months). 10 new tests; requirement and evidence version labels unchanged; `rank list` showed stale 0 after the change, so no saved verdict went stale. The judge helper `work/judgments/next_jobs.py` no longer counts "parser false positive" skips as done, so those jobs return to the plan |
| Cloud exchange | `link-export` (writes the open posting links to a JSON file, optional `--bundle-dir` copy of `http.py` and `linkcheck.py`), a database-free cloud checker (`python -m job_scraper.linkcheck EXPORT RESULTS_DIR`) and `link-import` (dry run by default; validates results, records them with the original check times, closes a source only after two removed results on different days, dedupes re-imports, backs up before writing). 14 new tests. The database stays on the laptop; only public posting links go to the private repo `STR-Fahad/job-scraper-links` (exchange folder `work/links-repo`, git-ignored here) |
| Cloud routine | "Job Scraper: daily link check (cloud)" (`trig_016uFCxxEoqDE8ChLuWdyQtv`), daily 05:00 UTC (10:00 Karachi); the Claude GitHub app was installed on the repo `job-scraper-links` only. The first test run was started 2026-11-24 17:09 UTC and its results had not been read when this was written; the local daily routine `job-scraper-link-check` is still enabled |
| Verification | Full suite **1044 passed**; Ruff check and format, `pip check` and `git diff --check` clean at the last full run |
| Not verified | The cloud run's reachability of the job sites and its push target; no `link-import` of real cloud results yet |

## 2026-11-24 — Link check for removed postings and 15 company boards (commit `f8dc528`; tag `link-check-and-company-boards`)

| Item | Result |
|---|---|
| Added | `job_scraper/linkcheck.py`, `HttpClient.probe` (returns a page response without raising for 404/redirects/5xx), the `check-links` command (dry run by default; `--apply`, `--limit`, `--source`, `--interval`, `--json`) and `tests/test_linkcheck.py` (47 tests). Rules are in the handbook |
| Behavior | Checks each open source's `source_url`; REMOVED only on 404/410, a redirect to a generic board page or a closed marker; closes a source only after two REMOVED checks on different days (12 hours apart minimum); every result is a `lifecycle_events` row with the evidence; nothing is deleted; Module 2/3 rules and the judge are untouched; `apply` takes a verified backup first |
| Real-data tests | Dry run on 150 real pages (nothing written): 114 live, 34 removed on the first check (30 Arbeitnow HTTP 410, 2 Remotive 404, 1 Ashby 404, 1 Greenhouse redirect to `?error=true`), 2 unknown (HTTP 403, Himalayas and Jobicy); four removed pages re-fetched by hand matched, and both postings the user had reported removed (ecosio, ElevenLabs) were found. Apply test on a COPY of the database with the clock moved 25 hours: day 1 recorded 11 removed first checks, day 2 closed those 11; integrity ok, 6,897 jobs kept. Each `--apply` run saves a full backup (about 500 MB), so the backup policy is still open |
| Earlier dry run | `check-links --limit 12` (read-only, nothing written, 12 pages fetched): 12 checked, 6 live, 6 removed on the first check (HTTP 404 on Remotive, 410 on Arbeitnow, including job 552 Lemon.io). Himalayas answered 403 to all 15 checked in an earlier run, so those are UNKNOWN (the project never bypasses a block) |
| Verification | Full suite **1016 passed** (also with `-W error::ResourceWarning`); Ruff check and format, `pip check` and `git diff --check` clean |
| Boards added | Greenhouse: Mozilla, Grafana Labs, GitLab, Fivetran, Coinbase, Customer.io, Bitwarden, PlanetScale, Wikimedia; Ashby: Temporal, 1Password, Render, Railway, PostHog, ClickHouse. Collected with 0 errors (about 1,512 new jobs; database 6,897 jobs; verified backup `data/backups/jobs-pre-boards-20261124T125705Z.sqlite3`). Module 2 and judging have NOT run on them yet (the user wants to change rules first) |
| Not verified | No `--apply` run on the real database yet (a collection run was holding the writer lock); the closed-marker phrases are not checked against live closed pages; Himalayas cannot be checked (403); no scheduled run |

## 2026-11-24 — Remote OK and We Work Remotely removed; answers copy; override approved (commit `ffa2d1d`; tag `disable-remoteok-weworkremotely`)

| Item | Result |
|---|---|
| Sources | `remoteok` and `weworkremotely` set `enabled = false` in `config.toml`; they are no longer collected. The user's reason: the user works remotely and wanted those two aggregators gone |
| Deletion | 271 jobs deleted (Remote OK 97, We Work Remotely 174; none also from another source, none tracked as applied) with 271 sources/URLs/classifications/lifecycle events, 89 saved verdicts and 813 classification-history rows. Verified backup first: `data/backups/jobs-pre-delete-sites-20261124T124325653220Z.sqlite3` (git-ignored). After: integrity ok, 0 foreign-key problems, 0 orphan assessments, 5,385 jobs; pool 1,122; at that time Eligible 9 / Ineligible 555 / Unverified 139. Saved verdict files under `work/judgments` stay on disk. `fit_feedback` is append-only (trigger), so 5 answers now refer to deleted jobs; reports still work |
| Answers copy | `work/save_answers.py` (git-ignored) writes `data/answers/answers.sqlite3` (+ CSVs): every Good fit / Not for me answer with reasons, note, the tool's tag at the time and the job's title, company, source and URLs; also applications and their history; indexed by job, verdict, company, source and URL. 16 answer rows, 4 applications at the time. Re-run before any bulk deletion. `work/delete_sites.py` (git-ignored) was the one-off deletion script |
| User activity | The user applied to Supabase, GitLab and Wise Pelican jobs on 2026-11-24 and changed the Canonical frontend job from Applied to Saved; Not for me notes covered removed postings, a paid site, mobile/SQL/infra roles |
| Override | Judge proposal #1 for job 552 (company age read as a 10-year minimum) approved by the user as override #2; the job is now UNVERIFIED (leadership requirement not evidenced), not Eligible |
| Verification | 969 tests passed with this config change; main database integrity ok. A judge session (`judge-continuous-3`) was writing at the same time |
| Known limits | Deleted data is only recoverable from the backup; the answers copy is not synced automatically |

## 2026-11-20 — Wellness check and backup-connection fix (commit `2c19365`; tag `close-backup-connections`)

| Item | Result |
|---|---|
| Check | Full suite, Ruff check and format, `pip check`, `git diff --check`, main database integrity (ok, 0 foreign-key problems, no orphan assessments), offline CLI commands and every dashboard page (200, no server errors, POST without token refused 403) |
| Bug fixed | `with sqlite3.connect(backup) as target:` only commits; it never closes the connection. The eight backup helpers (`feedback`, `judge`, `matching`, `migrations`, `overrides`, `processing`, `reviews`, `tracking`) left each backup file open until garbage collection. They now use `contextlib.closing`. Eight test files had the same pattern; writers there use `closing(...) as db, db:` to keep the commit |
| Verification | **969 passed**, also with `-W error::ResourceWarning` (was about 178 unclosed-database warnings) |
| Docs | The earlier notes saying `fit_feedback` and `blocker_overrides` were not created are corrected: both exist (13 feedback log rows; 1 judge override proposal for job 552, not decided) |
| Not tested | Live collection and Gemini calls (network / billable) |

## 2026-11-20 — `good_enough_fit` tightened (commit `bf09f03`)

| Item | Result |
|---|---|
| Commit | `bf09f03` MODULE_3_GOOD_ENOUGH_FIT_TIGHTENED on `main` (`decision.py`, `tests/test_decision.py`). Tag `good-enough-fit-tightened` |
| Behavior | `good_enough_fit` is withheld from senior/management titles and profile-gap titles (SRE, DevOps, infrastructure, Linux, Kubernetes, containers, mobile, embedded, sustaining, data centre, DBA, SQL developer); those jobs stay UNVERIFIED, never Ineligible. Derived at read time: no database change, no saved verdict changes |
| Effect on the user's 11 answers | 4 of 5 jobs still tagged Eligible were confirmed Good fit; the 5 rejected infra/mobile/SQL jobs moved to Unverified. Remaining miss: Nexoya Node.js backend. Tags at the last re-rank: 727 judged, Eligible 11 / Ineligible 560 / Unverified 156, 461 awaiting |
| Verification | Full suite **969 passed**; Ruff check and format, `pip check` and `git diff --check` clean |
| Known limits | Title-based keywords can miss or over-block; restart the dashboard server to see the rule; judging is stopped |

## 2026-11-20 — Module 2 reads bare region locations, verdict cache decoupled (commit `718fc32`)

| Item | Result |
|---|---|
| Commit | `718fc32` MODULE_2_BARE_LOCATION_REGIONS_AND_VERDICT_CACHE on `main` (`screening.py`, `processing.py`, `matching.py` and two test files; documentation follows) |
| Module 2 (`pakistan-0-3-v3.11`) | A location that is only a region or country list, as aggregator feeds write it ("USA Only", "Canada", "LATAM", "Europe", "Switzerland, Australia, Germany"), counts as a region restriction when EVERY label is a known region or country; a list without Pakistan makes the job INELIGIBLE. Cities, unknown text, APAC/Asia and time-zone text ("CET (+/- 3 hours)") stay UNVERIFIED. A posting that itself says the role can be done from anywhere ("work remotely from anywhere in the world", "hiring worldwide", "open to candidates in any country") overrides a bare country (`OPEN_HIRING`), while "anywhere in Europe" is a limit |
| Found by a test | A separate test database (`data/loc-test/`, git-ignored) built from about 1,800 real jobs showed the first version wrongly excluded 16 jobs whose posting opens the role to anywhere; fixed before the final apply |
| Module 3 cache | The verdict cache key now uses a fixed screening basis (`matching.SCREENING_VERSION` = `pakistan-0-3-v3.9`) instead of `processing.VERSION`; a job's own Module 2 status is already in its fingerprint, so a Module 2 rules change no longer stales every saved verdict |
| Effect on the real data | Backups taken before each run (`data/backups/jobs-pre-module2-v3.10b-*`, `jobs-pre-module2-v3.11-*`, git-ignored). 191 jobs moved from Unverified to Ineligible at Module 2 (about half Arbeitnow bare countries, the rest Jobicy, We Work Remotely and others); 54 of the first-version 207 had already been judged and leave the pool; all saved verdicts stayed current (stale 0); pool 1,188 jobs, 556 awaiting a verdict at that time; tags at that time Eligible 18 / Ineligible 477 / Unverified 137 (632 current). Judging continued afterwards: the plan counter showed 780 judged jobs and 430 plan jobs left |
| Verification | Full suite **952 passed** (25 new tests: bare-location cases, the anywhere-posting override, the fixed cache key); Ruff, `pip check` and `git diff --check` clean; main database integrity ok, 0 foreign-key violations |
| Known limits / next | Time-zone locations and APAC/Asia stay Unverified; "work from anywhere with the setup that suits you" style benefit text counts as open (cautious: the job stays Unverified); the judge still cannot quote the location field itself (the remaining part of the planned location-field change); `good_enough_fit` still lets weak core-stack matches through (7 of 11 answered tags were rejected) |

## 2026-11-20 — Reasons and a note on Good fit / Not for me (commit `aa26edc`)

| Item | Result |
|---|---|
| Commit | `aa26edc` DASHBOARD_FIT_REASONS_AND_NOTE on `main` (`feedback.py`, the dashboard `app.py`, `focus.py`, `render.py`, `tests/test_feedback.py`; documentation follows) |
| Behavior | An opened job card has a "Your answer (optional reason)" form: tick one or more reasons (too senior, location or timezone, language, not my stack, not a software role, on-site or hybrid, company or pay, other), add an optional note (300 characters) and press Good fit or Not for me; the quick buttons still answer without a reason. The card shows the reasons and note and keeps the boxes ticked. The Calibration page and `feedback report` add a "Why you said Not for me" table split by the tool's tag at the time |
| Storage | `fit_feedback` has a `reasons` column (comma-separated keys in a fixed order, validated); an earlier table without it is migrated by `ALTER TABLE` after a verified backup. The table now exists in the real database (created on the first click; 13 log rows at 2026-11-20). A pick never changes a tag |
| Verification | Full suite **927 passed** (3 new); Ruff check and format, `pip check` and `git diff --check` clean; checked in the running dashboard (To review tab, opened card form) |
| Known limits | No answers exist yet, so the report is empty; an error rate needs about 50 answers. The dashboard must be restarted after code changes (a stale process kept old code once) |

## 2026-11-20 — Aggregators, blocker overrides and Good fit / Not for me (commit `bc38242`)

| Item | Result |
|---|---|
| Commit | `bc38242` MODULE_1_AGGREGATORS_BLOCKER_OVERRIDES_FIT_FEEDBACK on `main` (code, tests and `config.toml`; documentation follows in the next commit) |
| Module 1 | Four public aggregator collectors: Jobicy (JSON API), Remote OK (JSON; first array entry is a legal notice and is skipped), Working Nomads (JSON) and We Work Remotely (four RSS category feeds; DTD/entity feeds are refused). Each waits 5 s between requests and 6 h between runs; the source name and link are stored on every job (Remote OK and Jobicy ask for credit). 406 jobs were collected into the main database (5,656 jobs in total); Module 2 ran on them (168 Ineligible, 238 Unverified); 110 were software roles in the Module 3 pool |
| Module 3 overrides | `overrides.py` and `override propose / approve / reject / list`: the judge or the user proposes lifting ONE hard blocker (`experience_gap` or `judgment_blocker`) for ONE job with a verbatim quote and a reason; a proposal changes nothing; only the user's approval for the CURRENT assessment lifts that blocker (it goes outdated if the job is judged again) and the tag is derived again from the other rules (never set to Eligible directly). Append-only table `blocker_overrides`, created after a verified backup on the first proposal (now exists in the real database: 1 judge proposal, job 552, awaiting the user's decision at 2026-11-20) |
| Dashboard | New **To review** tab (jobs tagged only `good_enough_fit`), **Good fit** / **Not for me** buttons on every card (Good fit moves a job into Eligible, Not for me into Ineligible, Undo returns it to the tool's tag), an append-only `fit_feedback` record that stores the tag the user saw, a **Calibration** page (More menu) and `feedback report` / `feedback list`. A pick never changes a tag, assessment or tracker status. The table is created after a verified backup on the first click (no answers yet) |
| Judging | In the main database 481 jobs are judged (110 aggregator jobs and 48 more from the plan, plus the earlier 323); final tags at 2026-11-19: Eligible 15 / Ineligible 358 / Unverified 108; 769 pool jobs still await a verdict. Batch 15 (50 jobs) was started in its own judge session on 2026-11-20. The three aggregator Eligible jobs all came from the `good_enough_fit` policy rule, not from the judge's own verdict |
| Aggregator findings | About 49% of the 406 aggregator titles read senior or lead and about 3% junior; 23 of the first 50 verdicts were Unverified with `remote_region_condition_unclear` because the region sits in the feed's location field, which the judge cannot quote |
| Verification | Full suite **924 passed**; Ruff check and format, `pip check` and `git diff --check` clean; main database integrity ok, 0 foreign-key violations; verified backup `data/backups/jobs-pre-aggregators-20261118-112745.sqlite3` (git-ignored) |
| Known limits / next | (1) Planned: let the judge quote a job's location field as an eligibility item (needs care: a Module 2 version bump or changed requirement ids make saved verdicts stale). (2) The next collection should use a different source type (company boards via Greenhouse/Ashby/Lever need no new code). (3) Answer the To review jobs to start collecting calibration evidence; an error rate needs about 50 answers. (4) The Module 2 version label is still `pakistan-0-3-v3.9`; a bump needs a planned re-import of the saved verdict files |

## 2026-11-18 — Calibration fixes `b102413` and more judging (committed 2026-11-18)

| Item | Result |
|---|---|
| Commit | `b102413` MODULE_2_3_CALIBRATION_FIXES on `main` (6 files: `evidence.py`, `experience.py`, `screening.py` and three test files). Tag `module-2-3-calibration-fixes` |
| Fixes | (1) `evidence.py`: a bare "Qualifications" line inside a requirements list is a sub-heading, so postings with "Requirements / Qualifications:" no longer fail `judge-import` with `missing_explicit_requirement_segment`. (2) `screening.py` (Module 2): "Remote in EU, Europe, North America" style lists count as a region restriction when every label is a known region or country; "EU" and "European Union" are known regions. (3) `experience.py`: years tied to a named specialist area ("3+ years in SRE, platform or infrastructure roles") are scoped, not total-experience minimums; generic software wording stays a total minimum |
| Version note | The Module 2 rules version stays `pakistan-0-3-v3.9` on purpose. A first attempt to bump it to v3.10 made all 324 saved verdicts stale (the verdict cache key includes the screening version), so it was reverted and Module 2 re-run; verdicts are current again. Consequence: job 3576 ("Remote in Germany") is now Module 2 INELIGIBLE under the v3.9 label. The clean fix is a version bump plus re-import of the saved verdict files, ideally together with the next Module 2 change |
| Verification | Full suite **885 passed** (8 new tests); Ruff check and format, `pip check`, `git diff --check` clean; main database `integrity_check` ok, 0 foreign-key violations, 5,250 jobs; verified backup `data/backups/jobs-pre-module2-v3.10-20261118-110614.sqlite3` (git-ignored) |
| Judging this session | Judging moved to a rule: it happens in a separate judge session, never in the main chat. In this session 86 more jobs were judged (324 total, 797 plan jobs left, 22 logged skipped). Final tags now Eligible 12 / Ineligible 235 / Unverified 77; none of the new jobs became Eligible |
| Calibration | The user's Google Sheet "Remote Jobs" (jobs tab: green applied, red not hiring; Applied tab: red rejected; Not hiring tab: remote companies with no applicable job at the time, not a blocklist) was compared with the database. Only Canonical, ElevenLabs, Supabase and GitLab overlap. 12 of 27 applied postings were readable and were run through a **separate calibration database** (`data/calibration/calibration.sqlite3`, config `data/calibration/config.toml`, import script `data/calibration/import_postings.py`; all git-ignored under `data/`). Result: the tool tags the user's kind of job (junior full-stack, Python, data) Eligible (5 of 9 judged); weak points were the region text in a header (fix 2), area-scoped years (fix 3) and the heading bug (fix 1) |
| Known limits | 15 of 27 applied postings were unreadable (LinkedIn login, expired links), including 6 of 7 rejections, so tag versus outcome could not be compared; the calibration set is too small for an error rate. Calibration jobs are imported as source `remotive`, board `calibration` only because the tool accepts six sources; the label exists only in the calibration database. Module 2 for those jobs only reads the text given |

## Older entries

Entries from 2026-11-16 and earlier (Module 3 judgment, Focus view, profile v3, Module 4, scoring calibration, ...) are in `PROJECT_STATUS_ARCHIVE.md`.

## Repository and verification

| Item | Observed value |
|---|---|
| Local project | `C:\job scraper` |
| GitHub origin | `https://github.com/STR-Fahad/job-scraper.git` |
| Branch / HEAD before documentation | `main` / `ae97cf7 MODULE_3B1_SCORING` |
| Recent commits | `ae97cf7`, `5dcb7ea`, `be9846e`, `2eef508`, `28b54d2` |
| Working tree before documentation | Clean (`git status --short` empty) |
| Documentation changes this task | New `PROJECT_HANDBOOK.md`, `AGENTS.md`, `PROJECT_STATUS.md`; uncommitted, unpushed |
| Automated tests | `366 passed` via `.\.venv\Scripts\python.exe -m pytest -q` |
| Lint / format / dependencies | Ruff check passed; Ruff format check: 45 files formatted; `pip check`: no broken requirements |
| Local database | `data/jobs.sqlite3`, schema `user_version=2`, `PRAGMA integrity_check=ok` |

The documentation task made **no application code or configuration changes**. Tests are mocked for ordinary Gemini assessment paths; they do not imply live ranking accuracy.

## Implemented versus planned

| Component | Status and execution evidence |
|---|---|
| Module 1 collection | Six collectors implemented. Earlier live feed checks are documented in `HARDENING_REPORT.md`; current live freshness was not reverified during this documentation task. Lifecycle, source registry/discovery and safe migrations exist. |
| Module 2 screening | Implemented in `screening.py`/`processing.py`, with extensive regressions. Current rule version `pakistan-0-3-v3.9`. |
| Module 3A Gemini | Official `google-genai` integration and synthetic connectivity probe implemented. No connectivity probe run in this documentation task. |
| Module 3B.1 | CV review/profile versioning, numbered requirements, role-only Gemini classification, Python evidence and deterministic score, SQLite cache implemented. One real job-22 assessment succeeded on 2026-10-29 (report in ignored `work/MODULE_3B1_FINAL_LIVE_TEST.md`). |
| Module 3B.2 | Implemented offline and uncommitted (see the 2026-11-02 sections): local ranking, assessment queue, explanations, append-only manual eligibility review, restricted-job separation and outdated-review detection. |
| Module 4 / Module 5 | Dashboard/tracking and scheduling/notifications not implemented. |

## Local SQLite snapshot

Read-only query on 2026-11-01: **350** logical jobs; **350** source observations; **30 active**, **320 unknown** source lifecycles; **2** scans; **30** lifecycle events; **350** current classifications (**118 INELIGIBLE**, **232 UNVERIFIED**, **0 ELIGIBLE**); **2,010** classification history rows; **2** candidate profile versions; **1** AI assessment. `PRAGMA integrity_check=ok`. These figures reflect this laptop's current database, not a repository fixture or live market total. The single real assessment is for job 22; its Module 2 Pakistan eligibility remained UNVERIFIED.

## Confirmed limitations and questions

- **Confirmed:** the real job-22 assessment validated all 30 numbered items and saved score **0/100** (all four components zero), with 1 UNMATCHED 2+ year minimum versus approved 1.25 years (now shown as 15 months, 1 year 3 months) and 33 UNVERIFIED findings. Cache lookup used zero further SDK calls. This confirms the pipeline, not calibration.
- **Confirmed:** alternative language clauses remain unverified; listed-only Docker/Linux/Git do not prove proficiency. Current duty alignment found no supported credit in that one job. Scores are not hiring probabilities or eligibility decisions.
- **Confirmed design bounds:** English rule parsing and finite technology aliases can miss unusual or multilingual terms; CV redaction is heuristic; descriptions over 12,000 characters fail before matching. Source-observation active status is not guaranteed employer availability.
- **Unverified here:** current live state of all six external APIs, Gemini billing/model access today, ranking accuracy across a representative set, and whether other agents changed this tree after the snapshot.
- **Potential improvement, not a confirmed defect:** calibrate transferable-duty scoring and alternative qualifications using reviewed examples before ranking. Do not change rules solely to raise job 22's score.

## Next bounded tasks

1. Scoring calibration and offline rescore are done (see the 2026-11-02 sections). Job 22 needs no new live call for the rule change. Next: Module 3B.2 ranking and manual eligibility review (scope in the handbook roadmap).
2. Assess more relevant jobs so rankings become informative: `rank queue` lists them; `match analyze --live` is billable and needs your explicit authorization per batch. Then review real rankings by hand before Module 4.
3. Later, consider a local dashboard/application tracker; then opt-in scheduling/notifications. Neither is currently implemented or authorized by this document.

Historical notes under ignored `work/` and `HARDENING_REPORT.md` provide evidence for earlier iterations. Current source and tests are authoritative when they differ. Before new work, run `git status --short`, inspect recent commits and the relevant code, and update this dated snapshot only with executed evidence.

**Post-commit upkeep:** After every project commit, the next AI agent must review that commit and update this snapshot and `PROJECT_HANDBOOK.md` with its hash, date, implementation impact, test evidence, and remaining limitations. If a documentation commit is needed, obtain the user's authorization before committing or pushing it.

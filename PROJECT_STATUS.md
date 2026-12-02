# Job Scraper — Current Status Snapshot

**Observed 2026-11-01 (Asia/Karachi); updated through Module 4 on 2026-11-04.** Recheck before acting; this is a snapshot, not a permanent count. See `PROJECT_HANDBOOK.md` for the architecture and rules.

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

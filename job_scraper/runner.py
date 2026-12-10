import logging
import threading
import time
from collections import deque

import httpx

from .collectors import COLLECTORS
from .config import Settings
from .http import CollectionError, HttpClient
from .locking import WriterLock
from .models import Statistics
from .registry import effective_sources
from .storage import Store

logger = logging.getLogger(__name__)

WORKERS = 4
SLOW_SOURCE = "greenhouse"  # one extra request per job, so its boards get half the workers


def collect(
    settings: Settings,
    *,
    source=None,
    board=None,
    max_pages=None,
    client=None,
    sleep=None,
    workers=WORKERS,
) -> list[Statistics]:
    configs = [
        c
        for c in settings.sources
        if c.enabled
        and (source is None or c.source == source)
        and (board is None or c.board == board)
    ]
    if not configs and not settings.database.exists():
        raise ValueError("No enabled sources match; configure employer boards in the registry")
    kwargs = {"sleep": sleep} if sleep is not None else {}
    stop = threading.Event()

    def new_client():
        return client or httpx.Client(
            timeout=httpx.Timeout(settings.timeout_seconds),
            follow_redirects=False,
            headers={"User-Agent": "personal-job-scraper/0.1", "Accept": "application/json"},
        )

    def work(plan, store):
        """Collect configs from `plan` with one connection and one paced client of its own."""
        own = new_client()
        http = HttpClient(
            own, retries=settings.retries, max_retry_delay=settings.max_retry_delay, **kwargs
        )
        http.cooldown_store = store
        try:
            for position, config in plan:
                if stop.is_set():
                    return
                if max_pages is not None:
                    config = config.model_copy(update={"max_pages": max_pages})
                results[position] = _collect_one(store, http, config, stop)
        finally:
            if client is None:
                own.close()

    with WriterLock(settings.database, "collect"):
        with Store(settings.database) as store:
            configs = [
                c
                for c in effective_sources(store, settings.sources)
                if c.enabled
                and (source is None or c.source == source)
                and (board is None or c.board == board)
            ]
            if not configs:
                raise ValueError(
                    "No enabled sources match; configure employer boards in the registry"
                )
            results = [None] * len(configs)
            if workers <= 1 or len(configs) == 1:
                work(enumerate(configs), store)
                return results
        _run_parallel(settings.database, configs, workers, work, stop)
    return [r for r in results if r is not None]


def _lanes(configs, workers):
    """One job list per worker. Half the workers share the slow source's boards; each of the
    others takes whole sources, so two of them never ask the same site at once. A worker that
    runs out of its own kind helps with the other."""
    slow, groups = deque(), {}
    for position, config in enumerate(configs):
        if config.source == SLOW_SOURCE:
            slow.append([(position, config)])
        else:
            groups.setdefault(config.source, []).append((position, config))
    others = deque(groups.values())
    guard = threading.Lock()

    def lane(first, second):
        while True:
            with guard:
                queue = first or second
                if not queue:
                    return
                batch = queue.popleft()
            yield from batch

    on_slow = workers // 2
    return [lane(slow, others) if n < on_slow else lane(others, slow) for n in range(workers)]


def _run_parallel(database, configs, workers, work, stop):
    failures = []

    def run(plan):
        try:
            with Store(database) as store:
                work(plan, store)
        except BaseException as exc:  # re-raised in the caller; the others stop after their job
            failures.append(exc)
            stop.set()

    threads = [threading.Thread(target=run, args=(plan,)) for plan in _lanes(configs, workers)]
    for thread in threads:
        thread.start()
    try:
        for thread in threads:
            while thread.is_alive():
                thread.join(0.5)
    except BaseException:  # Ctrl+C: let every worker finish the job it is saving
        stop.set()
        for thread in threads:
            thread.join()
        raise
    if failures:
        raise failures[0]


class _Stopped(Exception):
    """Another worker failed or the user interrupted; leave this scan unfinished."""


def _collect_one(store, http, config, stop) -> Statistics:
    started = time.monotonic()
    stats = Statistics(source=config.source, board=config.scope)
    if not store.claim_run(config.source, config.scope, config.cooldown_seconds):
        stats.skipped = True
        logger.info("Cooldown: skipping source=%s board=%s", config.source, config.scope)
        store.save_statistics(stats)
        return stats
    logger.info("Collecting source=%s board=%s", config.source, config.scope)
    collector = COLLECTORS[config.source](config, http, stats)
    scan_id = store.begin_scan(config.source, config.scope)
    try:
        for job in collector.collect():
            if stop.is_set():
                raise _Stopped
            result = store.upsert(job, scan_id=scan_id)
            setattr(stats, result.action, getattr(stats, result.action) + 1)
            stats.duplicates += int(result.duplicate)
            stats.merged += result.merged
            stats.expired += int(result.expired)
            stats.hidden += int(not job.is_listed)
    except _Stopped:
        return stats
    except CollectionError as exc:
        stats.errors += 1
        logger.error("Collection failed source=%s board=%s: %s", config.source, config.scope, exc)
    except (ValueError, TypeError, KeyError, AttributeError) as exc:
        stats.errors += 1
        logger.error(
            "Unexpected response source=%s board=%s type=%s",
            config.source,
            config.scope,
            type(exc).__name__,
        )
    if stats.truncated:
        logger.warning(
            "Page limit reached source=%s board=%s; results incomplete",
            config.source,
            config.scope,
        )
    store.finish_scan(scan_id, stats, empty_confirmation_seconds=config.empty_confirmation_seconds)
    store.save_statistics(stats)
    logger.info(
        "Finished source=%s board=%s fetched=%s new=%s errors=%s seconds=%.0f",
        config.source,
        config.scope,
        stats.fetched,
        stats.inserted,
        stats.errors,
        time.monotonic() - started,
    )
    return stats

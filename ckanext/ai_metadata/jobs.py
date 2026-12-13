"""AI requests as background jobs, so a web worker never waits for the AI.

The page starts a job (``ai_metadata_job_start``) and asks how it is going
(``ai_metadata_job_status``). The web request does the quick part: access, the request for the AI
(``actions.prepare_*``), the caches and the user's quota. A worker process (``ckan ai-metadata worker``)
does the slow part (``actions.execute_*``) within the limits in :mod:`limits`.

``ckanext.ai_metadata.jobs``: ``auto`` (default) queues a request when a worker is listening and
otherwise runs it in the web request, exactly as before; ``on`` always queues; ``off`` never does.

Two queues: ``ai_metadata`` for editors who are waiting and ``ai_metadata_bulk`` for
``review-all``, listed second by the worker so an editor's request is taken before any waiting bulk request (one
already running is not interrupted).
"""

from __future__ import annotations

import contextlib
import datetime
import logging
import time

import ckan.plugins.toolkit as toolkit

from ckanext.ai_metadata import actions, cache, limits
from ckanext.ai_metadata.llm import ProviderError
from ckanext.ai_metadata.localization import _

log = logging.getLogger(__name__)

QUEUE = "ai_metadata"
BULK_QUEUE = "ai_metadata_bulk"
KINDS = ("landing", "review")
JOB_TIMEOUT = 300  # seconds a job may run (a landing page read can take minutes)
RESULT_TTL = 900  # seconds the answer waits to be fetched


# -- running a spec (in the web request without a worker, else in the worker) ----------------------------------

def _landing(url, language, fresh=False, inline=False, ahead=False, page_kind="landing", own_only=False):
    """A page read: ``{"extract", "fetched_at"}``, from the cache, else read (within the limits) and remembered.

    ``ahead``: read when the edit form opens, which nobody asked for: only the portal's own fetch and a short limit (see ``execute_landing_page``).
    """
    if not fresh:
        hit = cache.landing_get(url, language, page_kind=page_kind)
        if hit:
            return hit
    extract = limits.guarded(lambda: actions.execute_landing_page(
        {"kind": "landing", "url": url, "language": language, "ahead": ahead, "page_kind": page_kind, "own_only": own_only}),
        breaker=False, pauses=() if inline else None, inline=inline)
    return cache.landing_put(url, language, extract, page_kind=page_kind)


def _the_page_failed(error):
    """True only when a failed read says something about the page (it does not exist, is not public https, is not a web
    page, has no text): then the next page may do. Any other failure (a limit, the AI service down or answering badly) would
    meet the next page too, and each try may be a paid call, so it ends the reading."""
    from ckanext.ai_metadata import page_fetch

    if limits.service_asked_to_wait(error):
        return False
    seen, cause = 0, error
    while cause is not None and seen < 6:
        if isinstance(cause, limits.LimitError):
            return False
        if isinstance(cause, (page_fetch.PageFetchError, actions._PortalFetchFailed)):
            return True
        cause, seen = cause.__cause__ or cause.__context__, seen + 1
    return False


PAGES_SECONDS = 120   # all the pages of one reading together (a job may run JOB_TIMEOUT)
PAGES_SECONDS_IN_REQUEST = 40   # in a web request, or read ahead of time (below AHEAD_LOCK_SECONDS)


def _first_page(pages, language, fresh=False, inline=False, ahead=False, clock=time.monotonic):
    """The first of ``pages`` (``[{"url", "kind"}]``, in order) that can be read: ``{"extract", "fetched_at", "page"}``.
    A page that cannot be read gives way to the next; if none can, the first page's error is raised. Only the first page
    may be handed to the AI service's fetch (a paid call that can take minutes); the others are read by the portal's own
    fetch, and no further page is begun once the time for all of them is up."""
    first_error = None
    started = clock()
    limit = PAGES_SECONDS_IN_REQUEST if (inline or ahead) else PAGES_SECONDS
    for index, page in enumerate(pages):
        if index and clock() - started > limit:
            log.info("No time left for more pages after %d", index)
            break
        try:
            result = _landing(page["url"], language, fresh=fresh, inline=inline, ahead=ahead,
                              page_kind=page.get("kind") or "landing", own_only=index > 0)
        except (ProviderError, toolkit.ValidationError) as error:
            if not _the_page_failed(error):
                raise
            log.info("Page not read (%s), trying the next: %s", page.get("kind"), error)
            first_error = first_error or error
            continue
        return dict(result, page={"url": page["url"], "kind": page.get("kind") or "landing"})
    raise first_error


# A page read ahead of time (when an edit form opens) runs in the web request when no worker listens, and there are only a few web processes:
# one such read at a time, and a page that failed is not tried again for a while, so that opening forms cannot take the site's processes.
AHEAD_LOCK = "ai_metadata:landing_ahead"
AHEAD_LOCK_SECONDS = 70
AHEAD_FAIL_SECONDS = 600


def _read_ahead_inline(spec):
    """Read a page ahead of time in the web request, if it is allowed now: ``{"state": "none"}`` when another is going or this page failed lately."""
    redis = limits.connection()
    first_kind = ((spec.get("pages") or [{}])[0]).get("kind") or "landing"
    failed_key = "ai_metadata:landing_failed:" + cache._landing_key(spec["url"], spec["language"], page_kind=first_kind)
    if redis is not None:
        try:
            if redis.get(failed_key) or not redis.set(AHEAD_LOCK, "1", nx=True, ex=AHEAD_LOCK_SECONDS):
                return {"state": "none"}
        except Exception as error:   # Redis away: the read is allowed (the limits are not there either)
            log.warning("Read-ahead gate unavailable: %s", type(error).__name__)
            redis = None
    try:
        return _done(run_spec(spec))
    except limits.LimitError as error:
        raise toolkit.ValidationError({"ai": [str(error)]}) from error
    except (ProviderError, toolkit.ValidationError):
        if redis is not None:
            try:
                redis.set(failed_key, "1", ex=AHEAD_FAIL_SECONDS)
            except Exception:
                pass
        raise
    finally:
        if redis is not None:
            try:
                redis.delete(AHEAD_LOCK)
            except Exception:
                pass


def _pauses(spec):
    """No waiting between tries inside a web request (the server would kill it); a worker may wait."""
    return () if spec.get("inline") else None


def run_spec(spec):
    """The slow part of a request; returns the same data as the synchronous action would."""
    kind = spec["kind"]
    if kind == "landing":
        pages = spec.get("pages") or [{"url": spec["url"], "kind": "landing"}]
        if spec.get("ahead"):
            pages = pages[:1]   # read when the form opens, which nobody asked for: the first page only, quickly
        return _first_page(pages, spec["language"], fresh=bool(spec.get("fresh")), inline=bool(spec.get("inline")),
                           ahead=bool(spec.get("ahead")))
    request = dict(spec["request"])
    pages = spec.get("pages") or ([{"url": request["landing_page_url"], "kind": "landing"}]
                                  if request.get("landing_page_url") else [])
    if spec.get("read_landing") and pages and not request.get("landing_page_extract"):
        try:  # prepared in advance: without the page rather than not at all
            read = _first_page(pages, request["language"])
            request["landing_page_extract"] = read["extract"]
            request["landing_page_url"] = read["page"]["url"]
            request["landing_page_kind"] = read["page"]["kind"]
        except (ProviderError, toolkit.ValidationError) as error:
            log.info("Review prepared without the landing page: %s", error)
    spec = dict(spec, request=request)
    result = limits.guarded(lambda: actions.execute_review(spec), pauses=_pauses(spec), inline=bool(spec.get('inline')))
    if spec.get("digest") and spec.get("package_id"):
        cache.review_put(spec["digest"], spec["package_id"], result)
    return result


def _message(error):
    if isinstance(error, toolkit.ValidationError):
        for messages in error.error_dict.values():
            if messages:
                return str(messages[0])
    return str(error) or _("The AI request failed.")


def run_job(spec, user=""):
    """The job function the worker runs. Returns ``{"ok": True, "result": ...}`` or ``{"ok": False, "error": ...}``."""
    redis = limits.connection()
    try:
        return {"ok": True, "result": run_spec(spec)}
    except (ProviderError, toolkit.ValidationError) as error:
        return {"ok": False, "error": _message(error)}
    except Exception:  # never a stack trace for the editor; the log has it
        log.exception("Metadata assistant job failed")
        return {"ok": False, "error": _("The AI request failed.")}
    finally:
        if redis is not None and user:
            limits.finish_job(redis, user)


# -- queue ----------------------------------------------------------------------------------------------------

def mode():
    value = str(toolkit.config.get("ckanext.ai_metadata.jobs", "auto") or "auto").strip().lower()
    return value if value in ("auto", "on", "off") else "auto"


ALIVE_SECONDS = 90  # our worker beats every ~45 s (worker_ttl=60); one silent for longer has died
STALE_SECONDS = 60  # one silent for longer has missed a beat: probably stopped, though still counted


def worker_silences(queue_name=QUEUE):
    """Seconds since each listening job worker last showed a sign of life ([] without Redis).

    A worker silent for more than ``ALIVE_SECONDS`` has died and is left out. One that died less than that ago (its
    container was replaced, say) still counts until then: nothing else tells it from a live one on another host.
    Workers must be started with ``ckan ai-metadata worker``: a worker started otherwise beats too rarely
    to be counted.
    """
    try:
        from ckan.lib.jobs import get_queue
        from rq import Worker

        now = datetime.datetime.now(datetime.timezone.utc)
        silences = []
        for worker in Worker.all(queue=get_queue(queue_name)):
            beat = worker.last_heartbeat
            if beat is None:
                continue
            if beat.tzinfo is None:
                beat = beat.replace(tzinfo=datetime.timezone.utc)
            silent = (now - beat).total_seconds()
            if silent <= ALIVE_SECONDS:
                silences.append(max(0, int(silent)))
        return silences
    except Exception as error:
        log.warning("Cannot count job workers: %s", type(error).__name__)
        return []


def workers_listening(queue_name=QUEUE):
    """How many job workers listen on the queue and have shown a sign of life lately (0 without Redis)."""
    return len(worker_silences(queue_name))


def queueing():
    setting = mode()
    return setting == "on" or (setting == "auto" and workers_listening() > 0)


def enqueue(spec, user, queue_name=QUEUE, title=""):
    from ckan.lib import jobs as ckan_jobs

    return ckan_jobs.enqueue(
        run_job, kwargs={"spec": spec, "user": user}, title=title or "metadata assistant %s" % spec["kind"],
        queue=queue_name, rq_kwargs={"timeout": JOB_TIMEOUT, "result_ttl": RESULT_TTL, "failure_ttl": RESULT_TTL})


def _position(job):
    try:
        from ckan.lib.jobs import get_queue, remove_queue_name_prefix

        return get_queue(remove_queue_name_prefix(job.origin)).get_job_position(job)
    except Exception:
        return None


# -- actions --------------------------------------------------------------------------------------------------

def prepare(context, data_dict):
    kind = data_dict.get("kind")
    if kind not in KINDS:
        raise toolkit.ValidationError({"kind": [_("Unknown kind of AI request.")]})
    if kind == "landing":
        spec = actions.prepare_landing_page(context, data_dict)
    else:
        spec = actions.prepare_review(context, data_dict)
        from ckanext.ai_metadata import ai

        spec["model"] = ai.model(ai.REVIEW)
        spec["digest"] = cache.review_digest(_digest_request(spec), spec["model"], spec["package_id"])
    return spec


def _digest_request(spec):
    """What a review's digest is made of. A review prepared without the page reads the first of its pages that can be
    read, so the other addresses are part of it too: another documentation page is another review. With one page (or an
    extract already read) the request alone, as in 0.3; since 0.4.1 the digest of a review with a page also holds the
    page scope rule (cache.review_digest), so the reviews with a page prepared before it are made again."""
    request, pages = spec["request"], spec.get("pages") or []
    if len(pages) > 1 and not request.get("landing_page_extract"):
        return dict(request, page_candidates=[page["url"] for page in pages])
    return request


def _done(result, cached=False, prepared_at=None):
    return {"state": "done", "result": result, "cached": cached,
            "prepared_at": prepared_at.replace(microsecond=0).isoformat() + "Z" if prepared_at else None}


def ai_metadata_job_start(context, data_dict):
    """Start an AI request (``kind``: ``landing`` or ``review``; the other keys are those of the
    synchronous actions). Returns ``{"state": "done", "result": ...}`` when it was answered at once (from a cache, or
    run here when no worker listens), ``{"state": "queued", "job_id": ..., "position": ...}`` when a worker has it,
    or ``{"state": "none"}`` for ``cache_only`` without a prepared answer. ``fresh`` skips the caches.
    """
    from ckanext.ai_metadata import ai

    user = (context.get("user") or "") if context else ""
    kind = data_dict.get("kind")
    reason = ai.problem(ai.KIND_PURPOSES.get(kind) if isinstance(kind, str) else None)   # the AI cannot be used for it: say so, queue nothing
    quiet = bool(data_dict.get("cache_only") or data_dict.get("ahead"))
    if reason and quiet:
        return {"state": "none"}   # asked by the panel on its own (a prepared answer, a read nobody asked for): fail quietly
    try:
        spec = prepare(context, data_dict)  # access is checked here; nothing is spent before that
    except ProviderError as error:   # e.g. without ckanext-ai-connector the settings cannot be read
        raise toolkit.ValidationError({"ai": [reason or str(error)]}) from error
    fresh = bool(data_dict.get("fresh"))
    cache_only = bool(data_dict.get("cache_only"))
    kind = spec["kind"]
    if kind == "review" and not fresh:
        hit = cache.review_get(spec["digest"])
        if hit:
            # A review prepared by an older version is filtered as a new one is (a theme suggestion for a theme field
            # without choices, which 0.4.2 let through, could otherwise come back after an upgrade).
            result = actions._theme_as_the_field_takes_it(hit[0], actions.get_active_profile(),
                                                          (spec.get("request") or {}).get("current_theme_uris"))
            return _done(result, cached=True, prepared_at=hit[1])
    if kind == "landing" and not fresh:
        first = (spec.get("pages") or [{"url": spec["url"], "kind": "landing"}])[0]
        hit = cache.landing_get(spec["url"], spec["language"], page_kind=first.get("kind") or "landing")
        if hit:
            return _done(dict(hit, page=first), cached=True)
    if cache_only:
        return {"state": "none"}
    if reason:
        raise toolkit.ValidationError({"ai": [reason]})
    if kind == "landing":
        spec["fresh"] = fresh
        spec["ahead"] = bool(data_dict.get("ahead"))

    if not queueing():
        spec["inline"] = True
        if spec.get("ahead"):
            return _read_ahead_inline(spec)
        try:
            with user_limits(user):   # the same limits per person as a queued job
                return _done(run_spec(spec))
        except limits.LimitError as error:
            raise toolkit.ValidationError({"ai": [str(error)]}) from error
    redis = limits.connection()
    if redis is not None and user:
        try:
            limits.claim_job(redis, user, limits.setting("ai_max_jobs_per_user"),
                             limits.setting("ai_max_per_user_per_day"))
        except limits.LimitError as error:
            raise toolkit.ValidationError({"ai": [str(error)]}) from error
    try:
        job = enqueue(spec, user)
    except Exception:
        if redis is not None and user:
            limits.finish_job(redis, user)
        raise
    return {"state": "queued", "job_id": job.id, "position": _position(job)}


@contextlib.contextmanager
def user_limits(user):
    """Count a request run here, in the web request, against the person's limits (jobs at once, requests a day) as a
    queued job is counted; raises :class:`limits.LimitError` when one is reached. Without Redis or a user: no limits."""
    redis = limits.connection()
    if redis is None or not user:
        yield
        return
    limits.claim_job(redis, user, limits.setting("ai_max_jobs_per_user"), limits.setting("ai_max_per_user_per_day"))
    try:
        yield
    finally:
        limits.finish_job(redis, user)


@toolkit.side_effect_free
def ai_metadata_job_status(context, data_dict):
    """How a job is going: ``queued`` (with ``position``), ``running``, ``done`` (with ``result``) or ``failed``
    (with ``error``). ``queued`` and ``running`` carry ``retry_in`` (seconds) while the AI service has asked us to wait.
    Only for the person who started it, and sysadmins."""
    from ckan.authz import is_sysadmin
    from ckan.lib import jobs as ckan_jobs

    user = (context.get("user") or "") if context else ""
    if not user:
        raise toolkit.NotAuthorized()
    job_id = str(data_dict.get("job_id") or "")
    if not job_id:
        raise toolkit.ValidationError({"job_id": ["Missing value"]})
    try:
        job = ckan_jobs.job_from_id(job_id)
    except KeyError:
        raise toolkit.ObjectNotFound(_("The AI request is no longer there. Start it again."))
    if job.kwargs.get("user") != user and not is_sysadmin(user):
        raise toolkit.NotAuthorized()
    status = job.get_status()
    if status == "finished":
        outcome = _return_value(job) or {}
        if outcome.get("ok"):
            return {"state": "done", "result": outcome.get("result")}
        return {"state": "failed", "error": outcome.get("error") or _("The AI request failed.")}
    if status in ("failed", "stopped", "canceled"):
        return {"state": "failed", "error": _("The AI request did not finish. Try again.")}
    if status == "started":
        state = {"state": "running"}
        retry_in = limits.retrying_in(job)
    else:
        state = {"state": "queued", "position": _position(job)}
        retry_in = _ahead_retrying_in(job)
    if retry_in:  # the AI service asked us to wait: say so, rather than standing still
        state["retry_in"] = retry_in
    return state


def _return_value(job):
    """What the job returned: a method from rq 1.12 (CKAN 2.11 and later), a property in rq 1.11 (CKAN 2.10)."""
    value = job.return_value
    return value() if callable(value) else value


def _running_job_ids(job, queue_name):
    """The ids of the jobs that workers run now from the queue ``queue_name`` (rq 1 and 2 alike)."""
    from rq.registry import StartedJobRegistry

    return StartedJobRegistry(queue_name, connection=job.connection).get_job_ids()


def _ahead_retrying_in(job):
    """For a queued job: the soonest next try among the running jobs that the AI service asked to wait, or 0. A worker
    takes from both queues (``ckan ai-metadata worker``), so a bulk job that waits holds up an editor's request too."""
    try:
        from ckan.lib.jobs import get_queue
        from rq.job import Job

        names = {job.origin, get_queue(QUEUE).name, get_queue(BULK_QUEUE).name}
        ids = [found for name in sorted(names) for found in _running_job_ids(job, name)]
        running = Job.fetch_many(ids, connection=job.connection)
        waits = [w for w in (limits.retrying_in(other) for other in running if other) if w]
        return min(waits) if waits else 0
    except Exception:
        return 0


# -- bulk -----------------------------------------------------------------------------------------------------

def enqueue_prepared_review(context, dataset_id):
    """Queue a review of a saved dataset to be prepared in advance. Returns ``"queued"``, ``"prepared"`` (up to date) or ``"waiting"`` (queued by an earlier run, not served yet). Used by ``ckan ai-metadata review-all``."""
    spec = prepare(context, {"kind": "review", "id": dataset_id})
    if cache.review_get(spec["digest"]):
        return "prepared"
    redis = limits.connection()
    # Once per text: a run repeated before the first has been served would pay twice.
    if redis is not None and not redis.set("%squeued:%s" % (limits.KEY, spec["digest"]), "1", nx=True, ex=3600):
        return "waiting"
    spec["read_landing"] = True
    enqueue(spec, "", queue_name=BULK_QUEUE, title="prepare review %s" % dataset_id)
    return "queued"

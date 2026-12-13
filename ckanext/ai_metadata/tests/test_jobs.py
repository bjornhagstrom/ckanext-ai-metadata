"""AI requests as jobs: the caches, the quota, running without a worker, running through the queue, and who may
ask how a job went. The AI itself is replaced by a fake; Redis is the real one, database 3 with queues of their own."""

import pytest
from ckan import model as ckan_model
from ckan.plugins import toolkit
from ckan.tests import factories

from ckanext.ai_metadata import actions, cache, jobs, limits
from ckanext.ai_metadata.model import ReviewCache
from ckanext.ai_metadata.llm import MetadataReviewResponse, ProviderError

import os

TEST_REDIS = os.environ.get("CKAN_REDIS_URL", "redis://redis:6379/1").rsplit("/", 1)[0] + "/3"

pytestmark = [
    pytest.mark.ckan_config("ckan.site_id", "ai_metadata_test"),
    pytest.mark.integration,
    pytest.mark.ckan_config("ckan.plugins", "ai_metadata ai_connector"),
    pytest.mark.usefixtures("with_plugins", "ai_metadata_db", "clean_redis"),
]


@pytest.fixture
def ai_metadata_db(clean_db, migrate_db_for):
    migrate_db_for("ai_metadata")


@pytest.fixture
def clean_redis(monkeypatch):
    """Limits and caches go to database 3 and the queues get a site id of their own, so the real dev Redis (its
    keys, its queues, a running dev worker) is never touched."""
    import redis as redis_lib

    redis = redis_lib.Redis.from_url(TEST_REDIS)
    try:
        redis.ping()
    except Exception:
        pytest.skip("no Redis")
    monkeypatch.setattr(limits, "connection", lambda: redis)
    from ckan.plugins.toolkit import config

    monkeypatch.setitem(config, "ckan.site_id", "ai_metadata_test")
    def wipe():
        from ckan.lib.jobs import get_queue

        for key in redis.scan_iter(limits.KEY + "*"):
            redis.delete(key)
        for name in (jobs.QUEUE, jobs.BULK_QUEUE):
            get_queue(name).empty()  # test jobs must not wait for a real worker

    wipe()
    yield redis
    wipe()


class FakeProvider:
    def __init__(self):
        self.reviews = 0
        self.fail = None

    def review(self, request):
        self.reviews += 1
        if self.fail:
            raise self.fail
        return MetadataReviewResponse(summary="Review %d of %s" % (self.reviews, request.title))


@pytest.fixture
def provider(monkeypatch):
    fake = FakeProvider()

    monkeypatch.setattr("ckanext.ai_metadata.ai.assistant", lambda *a, **k: fake)
    monkeypatch.setattr("ckanext.ai_metadata.ai.model", lambda *a: "fake/model")
    monkeypatch.setattr("ckanext.ai_metadata.ai.problem", lambda *a: None)
    monkeypatch.setattr(jobs, "workers_listening", lambda queue_name=jobs.QUEUE: 0)
    return fake


def _editor_and_dataset():
    user = factories.User()
    org = factories.Organization(users=[{"name": user["name"], "capacity": "editor"}])
    dataset = factories.Dataset(owner_org=org["id"], title="Badplatser", notes="Kort.")
    return user, dataset


def _context(user):
    return {"user": user["name"], "model": ckan_model, "session": ckan_model.Session}


def _start(user, dataset, **extra):
    return jobs.ai_metadata_job_start(_context(user), dict({"kind": "review", "id": dataset["id"]}, **extra))


def test_without_a_worker_the_request_runs_at_once_and_is_remembered(provider):
    user, dataset = _editor_and_dataset()
    first = _start(user, dataset)
    assert first["state"] == "done" and not first["cached"]
    assert first["result"]["summary"] == "Review 1 of Badplatser"
    second = _start(user, dataset)
    assert second["cached"] and second["prepared_at"] and provider.reviews == 1
    fresh = _start(user, dataset, fresh=True)
    assert not fresh["cached"] and provider.reviews == 2


def test_a_prepared_review_is_filtered_as_a_new_one(provider, monkeypatch):
    # A review 2026-12-11: 0.4.2 let a free-text theme through for a theme field without choices; such a review in the
    # cache, with the same request, must not bring it back after the upgrade.
    from ckanext.ai_metadata.profiles import build_profile

    profile = build_profile({"dataset_fields": [{"field_name": "title"}, {"field_name": "notes"},
                                                {"field_name": "theme", "preset": "multiple_text"}]})
    monkeypatch.setattr(actions, "get_active_profile", lambda: profile)
    user, dataset = _editor_and_dataset()
    first = _start(user, dataset)
    old = dict(first["result"], suggestions=[{"field": "theme", "suggested_value": ["Miljö"], "reason": "r"}])
    monkeypatch.setattr(cache, "review_get", lambda digest: (old, __import__("datetime").datetime(2026, 12, 10)))
    again = _start(user, dataset)
    assert again["cached"] and again["result"]["suggestions"] == []


def test_an_edit_of_the_text_is_a_miss(provider):
    user, dataset = _editor_and_dataset()
    _start(user, dataset)
    toolkit.get_action("package_patch")(_context(user), {"id": dataset["id"], "notes": "Ny text om badplatser."})
    assert not _start(user, dataset)["cached"]
    assert provider.reviews == 2


def test_cache_only_answers_from_the_cache_or_says_none(provider):
    user, dataset = _editor_and_dataset()
    assert _start(user, dataset, cache_only=True) == {"state": "none"}
    assert provider.reviews == 0
    _start(user, dataset)
    assert _start(user, dataset, cache_only=True)["cached"]


def test_only_the_latest_review_of_a_dataset_is_kept(provider):
    user, dataset = _editor_and_dataset()
    _start(user, dataset)
    toolkit.get_action("package_patch")(_context(user), {"id": dataset["id"], "notes": "Ny text om badplatser."})
    _start(user, dataset)
    assert ckan_model.Session.query(ReviewCache).filter_by(package_id=dataset["id"]).count() == 1


def test_a_visitor_and_a_reader_may_not_start_a_request(provider):
    user, dataset = _editor_and_dataset()
    with pytest.raises(toolkit.NotAuthorized):
        jobs.ai_metadata_job_start({"user": "", "model": ckan_model}, {"kind": "review", "id": dataset["id"]})
    stranger = factories.User()
    with pytest.raises(toolkit.NotAuthorized):
        _start(stranger, dataset)
    assert provider.reviews == 0


@pytest.mark.ckan_config("ckan.auth.anon_create_dataset", "true")
@pytest.mark.ckan_config("ckan.auth.create_unowned_dataset", "true")
def test_an_anonymous_draft_never_reaches_the_ai_even_where_anyone_may_create_datasets(provider, monkeypatch):
    """A portal may let anyone create datasets; an AI request is still a paid call counted per user, so it needs one."""
    pages = []
    monkeypatch.setattr(actions, "execute_landing_page", lambda spec: pages.append(spec) or {"summary": "Read."})
    anonymous = {"user": "", "model": ckan_model}
    draft = {"title": "Badplatser", "notes": "Kort."}
    page = "https://example.org/badplatser"
    toolkit.check_access("package_create", dict(anonymous), {})   # the portal does let anyone create a dataset
    with pytest.raises(toolkit.NotAuthorized):
        jobs.ai_metadata_job_start(dict(anonymous), {"kind": "review", "dataset": draft})
    with pytest.raises(toolkit.NotAuthorized):
        jobs.ai_metadata_job_start(dict(anonymous), {"kind": "landing", "url": page})
    with pytest.raises(toolkit.NotAuthorized):
        toolkit.get_action("ai_metadata_ai_review_dataset")(dict(anonymous), {"dataset": draft})
    with pytest.raises(toolkit.NotAuthorized):
        toolkit.get_action("ai_metadata_read_landing_page")(dict(anonymous), {"url": page})
    assert provider.reviews == 0 and not pages
    # The rule check costs nothing and stays open to whoever may create the draft.
    assert toolkit.get_action("ai_metadata_review_dataset")(dict(anonymous), {"dataset": draft}) is not None
    user = factories.User()   # a signed-in user may, as before
    assert jobs.ai_metadata_job_start(_context(user), {"kind": "review", "dataset": draft})["state"] == "done"
    assert actions.prepare_landing_page(_context(user), {"url": page})["url"] == page
    site_user = toolkit.get_action("get_site_user")({"ignore_auth": True}, {})["name"]   # as the commands run
    assert actions.prepare_review({"user": site_user, "ignore_auth": True}, {"dataset": draft})["kind"] == "review"


def test_a_provider_error_is_an_error_message(provider):
    user, dataset = _editor_and_dataset()
    provider.fail = ProviderError("The AI is tired.")
    with pytest.raises(toolkit.ValidationError) as raised:
        _start(user, dataset)
    assert "The AI is tired." in str(raised.value)


def test_unknown_kind_is_refused(provider):
    user, dataset = _editor_and_dataset()
    with pytest.raises(toolkit.ValidationError):
        jobs.ai_metadata_job_start(_context(user), {"kind": "nonsense"})
    with pytest.raises(toolkit.ValidationError):   # not a string: refused the same way, not a 500
        jobs.ai_metadata_job_start(_context(user), {"kind": ["review"]})


def test_each_kind_asks_whether_the_ai_can_be_used_for_its_purpose(provider, monkeypatch):
    asked = []
    monkeypatch.setattr("ckanext.ai_metadata.ai.problem", lambda *a: asked.append(a) or "Not for this.")
    user, dataset = _editor_and_dataset()
    for kind in ("review", "landing"):
        with pytest.raises(toolkit.ValidationError):
            jobs.ai_metadata_job_start(_context(user), {"kind": kind, "id": dataset["id"],
                                                               "url": "https://example.org/d"})
    assert asked == [("review",), ("landing_page",)]


def test_translation_is_no_kind_of_the_assistants(provider):
    """Translation moved to ckanext-ai-translation (0.3.0): the assistant refuses it like any unknown kind."""
    user, dataset = _editor_and_dataset()
    with pytest.raises(toolkit.ValidationError) as error:
        jobs.prepare(_context(user), {"kind": "translate", "id": dataset["id"]})
    assert "kind" in error.value.error_dict


@pytest.mark.ckan_config("ckanext.ai_metadata.jobs", "on")
def test_through_the_queue_a_worker_answers_and_only_the_owner_may_ask(provider):
    from ckan.lib.jobs import get_queue
    from rq import SimpleWorker

    user, dataset = _editor_and_dataset()
    started = _start(user, dataset)
    assert started["state"] == "queued" and started["job_id"]
    status = jobs.ai_metadata_job_status(_context(user), {"job_id": started["job_id"]})
    assert status["state"] == "queued"
    assert provider.reviews == 0

    queue = get_queue(jobs.QUEUE)
    SimpleWorker([queue], connection=queue.connection).work(burst=True)

    done = jobs.ai_metadata_job_status(_context(user), {"job_id": started["job_id"]})
    assert done["state"] == "done" and done["result"]["summary"] == "Review 1 of Badplatser"
    # the answer is also what the next editor gets from the cache
    assert _start(user, dataset)["cached"]
    with pytest.raises(toolkit.NotAuthorized):
        jobs.ai_metadata_job_status(_context(factories.User()), {"job_id": started["job_id"]})
    sysadmin = factories.Sysadmin()
    assert jobs.ai_metadata_job_status(_context(sysadmin), {"job_id": started["job_id"]})["state"] == "done"
    redis = limits.connection()
    assert int(redis.get("%sactive:%s" % (limits.KEY, user["name"])) or 0) == 0  # the job's place is given back


@pytest.mark.ckan_config("ckanext.ai_metadata.jobs", "on")
def test_the_status_says_when_the_ai_service_asked_a_job_to_wait(provider, monkeypatch):
    import time
    from ckan.lib.jobs import job_from_id

    user, dataset = _editor_and_dataset()
    other, theirs = _editor_and_dataset()
    ahead = _start(other, theirs, fresh=True)   # someone else's job, which a worker runs and which waits
    mine = _start(user, dataset, fresh=True)
    status = lambda who, started: jobs.ai_metadata_job_status(_context(who), {"job_id": started["job_id"]})
    assert "retry_in" not in status(user, mine)

    running = job_from_id(ahead["job_id"])
    assert jobs._running_job_ids(running, running.origin) == []   # rq's own registry: no worker runs anything here
    running.set_status("started")
    monkeypatch.setattr(jobs, "_running_job_ids",   # a worker has it
                        lambda job, queue_name: [running.id] if queue_name == running.origin else [])
    assert "retry_in" not in status(user, mine)   # running, but not waiting
    running.meta["retry_at"] = time.time() + 30
    running.save_meta()
    waiting = status(other, ahead)
    assert waiting["state"] == "running" and 28 <= waiting["retry_in"] <= 30
    behind = status(user, mine)
    assert behind["state"] == "queued" and 28 <= behind["retry_in"] <= 30


@pytest.mark.ckan_config("ckanext.ai_metadata.jobs", "on")
def test_a_bulk_job_that_waits_shows_on_an_editors_queued_request(provider, monkeypatch):
    import time
    from ckan.lib.jobs import get_queue, job_from_id

    user, dataset = _editor_and_dataset()
    bulk = job_from_id(jobs.enqueue({"kind": "landing", "url": "https://example.org/", "language": "en"}, "",
                                    queue_name=jobs.BULK_QUEUE).id)
    bulk.meta["retry_at"] = time.time() + 40
    bulk.save_meta()
    bulk_queue = get_queue(jobs.BULK_QUEUE).name
    monkeypatch.setattr(jobs, "_running_job_ids", lambda job, queue_name: [bulk.id] if queue_name == bulk_queue else [])
    mine = _start(user, dataset, fresh=True)
    status = jobs.ai_metadata_job_status(_context(user), {"job_id": mine["job_id"]})
    assert status["state"] == "queued" and 38 <= status["retry_in"] <= 40


@pytest.mark.ckan_config("ckanext.ai_metadata.jobs", "on")
@pytest.mark.ckan_config("ckanext.ai_metadata.ai_retry_pauses", "1")
def test_a_real_worker_notes_the_wait_on_its_own_running_job(provider):
    """With rq's own worker and registry (rq 1 on CKAN 2.11, rq 2 on 2.12): nothing replaced but the AI."""
    from ckan.lib.jobs import get_queue
    from rq import SimpleWorker, get_current_job

    class Limited(Exception):
        status_code = 429

    seen = {}
    real = provider.review

    def review(request):
        job = get_current_job()
        if "first" not in seen:
            seen["first"] = True
            error = ProviderError("limited")
            error.__cause__ = Limited()
            raise error
        seen["retry_in_meta"] = job.meta.get("retry_at")
        seen["running"] = jobs._running_job_ids(job, job.origin)
        seen["id"] = job.id
        return real(request)

    provider.review = review
    user, dataset = _editor_and_dataset()
    started = _start(user, dataset, fresh=True)
    queue = get_queue(jobs.QUEUE)
    SimpleWorker([queue], connection=queue.connection).work(burst=True)
    assert seen["retry_in_meta"], "the wait was not noted on the job"
    assert seen["id"] in seen["running"], seen["running"]
    done = jobs.ai_metadata_job_status(_context(user), {"job_id": started["job_id"]})
    assert done["state"] == "done"


@pytest.mark.ckan_config("ckanext.ai_metadata.jobs", "on")
def test_a_failed_job_says_why_without_a_stack_trace(provider):
    from ckan.lib.jobs import get_queue
    from rq import SimpleWorker

    user, dataset = _editor_and_dataset()
    provider.fail = ProviderError("The AI is tired.")
    started = _start(user, dataset)
    queue = get_queue(jobs.QUEUE)
    SimpleWorker([queue], connection=queue.connection).work(burst=True)
    status = jobs.ai_metadata_job_status(_context(user), {"job_id": started["job_id"]})
    assert status == {"state": "failed", "error": "The AI is tired."}


@pytest.mark.ckan_config("ckanext.ai_metadata.jobs", "on")
@pytest.mark.ckan_config("ckanext.ai_metadata.ai_max_jobs_per_user", "2")
def test_a_user_cannot_have_more_jobs_than_the_quota(provider):
    user, dataset = _editor_and_dataset()
    _start(user, dataset)
    _start(user, dataset)
    with pytest.raises(toolkit.ValidationError) as raised:
        _start(user, dataset)
    assert "2 AI requests" in str(raised.value)


def test_prepared_reviews_are_queued_once_and_skipped_when_current(provider, monkeypatch):
    queued = []
    monkeypatch.setattr(jobs, "enqueue", lambda spec, user, queue_name=jobs.QUEUE, title="": queued.append(
        (queue_name, spec)))
    user, dataset = _editor_and_dataset()
    context = {"user": factories.Sysadmin()["name"], "ignore_auth": True, "model": ckan_model}
    assert jobs.enqueue_prepared_review(context, dataset["id"]) == "queued"
    assert queued[0][0] == jobs.BULK_QUEUE and queued[0][1]["read_landing"]
    jobs.run_job(queued[0][1])
    assert jobs.enqueue_prepared_review(context, dataset["id"]) == "prepared"
    assert len(queued) == 1


def test_a_review_is_not_shared_between_datasets_or_with_and_without_the_page():
    request = {"title": "A", "landing_page_url": "https://example.org/"}
    base = cache.review_digest(request, "m", "d1")
    assert cache.review_digest(request, "m", "d2") != base
    assert cache.review_digest(dict(request, landing_page_extract={"summary": "x"}), "m", "d1") != base
    assert cache.review_digest(dict(request, landing_page_extract={"summary": "y"}), "m", "d1") == \
        cache.review_digest(dict(request, landing_page_extract={"summary": "x"}), "m", "d1")


def test_a_review_made_with_a_page_before_the_scope_rule_is_not_reused():
    # 0.4.1: such a review may have widened the dataset on the page's word. Without a page, the digest is as before.
    import hashlib
    import json

    def before(request):   # the digest of 0.4.0
        body = {k: v for k, v in request.items() if k != "landing_page_extract"}
        body["with_landing_page_extract"] = bool(request.get("landing_page_extract"))
        text = json.dumps({"request": body, "model": "m", "package": "d1"}, sort_keys=True, ensure_ascii=False)
        return hashlib.sha256(text.encode("utf-8")).hexdigest()

    with_page = {"title": "A", "landing_page_url": "https://example.org/"}
    extract_only = {"title": "A", "landing_page_url": "", "landing_page_extract": {"summary": "x"}}
    without = {"title": "A", "landing_page_url": ""}
    assert cache.review_digest(with_page, "m", "d1") != before(with_page)
    assert cache.review_digest(extract_only, "m", "d1") != before(extract_only)
    assert cache.review_digest(without, "m", "d1") == before(without)


def test_a_new_wording_of_the_scope_rule_makes_page_reviews_again(monkeypatch):
    from ckanext.ai_metadata.llm import prompts

    with_page = {"title": "A", "landing_page_url": "https://example.org/"}
    without = {"title": "A", "landing_page_url": ""}
    first = cache.review_digest(with_page, "m", "d1"), cache.review_digest(without, "m", "d1")
    monkeypatch.setattr(prompts, "PAGE_SCOPE_RULE", prompts.PAGE_SCOPE_RULE + " ")
    assert cache.review_digest(with_page, "m", "d1") != first[0]
    assert cache.review_digest(without, "m", "d1") == first[1]


def test_a_review_is_tried_again_after_a_rate_limit(monkeypatch):
    class Limited(Exception):
        status_code = 429

    calls = []

    def execute(spec):
        calls.append(1)
        error = ProviderError("limited")
        error.__cause__ = Limited()
        raise toolkit.ValidationError({"ai": ["limited"]}) from error

    monkeypatch.setattr(jobs.actions, "execute_review", execute)
    monkeypatch.setattr(limits, "retry_pauses", lambda config=None: (0.0, 0.0))
    outcome = jobs.run_job({"kind": "review", "request": {}}, "")
    assert outcome["ok"] is False and len(calls) == 3
    calls.clear()
    jobs.run_job({"kind": "review", "request": {}, "inline": True}, "")
    assert len(calls) == 1  # inside a web request nobody waits for a new try


def test_a_worker_that_stopped_beating_is_not_counted(monkeypatch):
    import datetime
    from types import SimpleNamespace

    now = datetime.datetime.now(datetime.timezone.utc)
    beats = [now - datetime.timedelta(seconds=20), now - datetime.timedelta(minutes=5), None]
    import rq

    monkeypatch.setattr(rq.Worker, "all", classmethod(
        lambda cls, queue=None: [SimpleNamespace(last_heartbeat=b) for b in beats]))
    assert jobs.workers_listening() == 1
    assert jobs.worker_silences() == [20]


def test_the_mode_follows_the_workers_without_a_restart(provider, monkeypatch):
    user, dataset = _editor_and_dataset()
    assert _start(user, dataset, fresh=True)["state"] == "done"      # no worker: in the page
    monkeypatch.setattr(jobs, "workers_listening", lambda queue_name=jobs.QUEUE: 1)
    assert _start(user, dataset, fresh=True)["state"] == "queued"    # a worker appears: queued
    monkeypatch.setattr(jobs, "workers_listening", lambda queue_name=jobs.QUEUE: 0)
    assert _start(user, dataset, fresh=True)["state"] == "done"      # it goes away: in the page again


def test_review_all_does_not_queue_the_same_text_twice(provider, monkeypatch):
    queued = []
    monkeypatch.setattr(jobs, "enqueue", lambda spec, user, queue_name=jobs.QUEUE, title="": queued.append(spec))
    user, dataset = _editor_and_dataset()
    context = {"user": factories.Sysadmin()["name"], "ignore_auth": True, "model": ckan_model}
    assert jobs.enqueue_prepared_review(context, dataset["id"]) == "queued"
    assert jobs.enqueue_prepared_review(context, dataset["id"]) == "waiting"
    assert len(queued) == 1


def test_inside_a_web_request_a_busy_service_is_an_error_not_a_wait(provider):
    user, dataset = _editor_and_dataset()
    redis = limits.connection()
    for n in range(4):
        limits.try_acquire(redis, 4, "taken%d" % n)
    with pytest.raises(toolkit.ValidationError) as raised:
        _start(user, dataset, fresh=True)
    assert "busy" in str(raised.value)
    assert provider.reviews == 0


def test_without_redis_the_review_still_runs(provider, monkeypatch):
    monkeypatch.setattr(limits, "connection", lambda: None)
    user, dataset = _editor_and_dataset()
    assert _start(user, dataset, fresh=True)["state"] == "done"


def test_a_landing_page_read_is_kept_with_the_time_it_was_fetched(provider, monkeypatch):
    reads = []
    monkeypatch.setattr(jobs.actions, "execute_landing_page", lambda spec: reads.append(1) or {"summary": "x"})
    user, dataset = _editor_and_dataset()
    first = jobs.ai_metadata_job_start(_context(user), {"kind": "landing", "url": "https://example.org/a"})
    assert first["result"]["extract"] == {"summary": "x"} and first["result"]["fetched_at"]
    again = jobs.ai_metadata_job_start(_context(user), {"kind": "landing", "url": "https://example.org/a"})
    assert again["cached"] and again["result"]["fetched_at"] == first["result"]["fetched_at"] and len(reads) == 1
    fresh = jobs.ai_metadata_job_start(_context(user), {"kind": "landing", "url": "https://example.org/a", "fresh": True})
    assert not fresh["cached"] and len(reads) == 2


def test_the_completeness_findings_go_to_the_ai_as_codes(provider):
    seen = []
    original = provider.review

    def review(request):
        seen.append(list(request.rule_findings))
        return original(request)

    provider.review = review
    user, dataset = _editor_and_dataset()   # a one-word description
    _start(user, dataset, fresh=True)
    assert "description_too_short (notes)" in seen[0]
    assert all("(" in item and " " in item for item in seen[0])  # code (field): no language, no sentence


def test_the_help_page_is_served_in_both_languages(app):
    for lang in ("en", "sv"):
        response = app.get("/%s/ai-metadata/help" % lang)
        assert response.status_code == 200
        assert ("Så fungerar metadataassistenten" if lang == "sv" else "How the metadata assistant works") in response.get_data(as_text=True)



def test_the_worker_command_starts_a_real_worker_with_a_one_minute_time_to_live(monkeypatch):
    """rq 1.16 (CKAN 2.11) refuses ``worker_ttl`` and calls it ``default_worker_ttl``; rq 2 (CKAN 2.12) has
    ``worker_ttl``. The command must start on all of them (install test 2026-12-01: it crashed on 2.11). rq 1.11
    (CKAN 2.10) keeps the value only as ``default_worker_ttl``. CKAN's real Worker is made; only its work loop is
    replaced."""
    from click.testing import CliRunner

    from ckanext.ai_metadata.cli import worker

    seen = {}
    monkeypatch.setattr("ckan.lib.jobs.Worker.work",
                        lambda self, burst=False: seen.update(ttl=getattr(self, "worker_ttl", None) or self.default_worker_ttl, burst=burst,
                                                              queues=[q.name.split(":")[-1] for q in self.queues]))
    result = CliRunner().invoke(worker, ["--burst"])
    assert result.exit_code == 0, result.output
    assert seen["ttl"] == 60 and seen["burst"] is True
    assert sorted(seen["queues"]) == sorted(["ai_metadata", "ai_metadata_bulk"])


def test_queue_shows_how_long_the_worker_silent_longest_has_been(monkeypatch):
    from click.testing import CliRunner

    from ckanext.ai_metadata.cli import queue_status

    monkeypatch.setattr(jobs, "worker_silences", lambda queue_name=jobs.QUEUE: [12, 70] if queue_name == jobs.QUEUE else [])
    result = CliRunner().invoke(queue_status, [])
    assert result.exit_code == 0, result.output
    lines = result.output.splitlines()
    assert "2 worker(s) (silent longest: 70 s)" in lines[0]
    assert lines[1].rstrip().endswith("0 worker(s)")


def test_the_result_of_a_job_is_read_as_a_method_or_a_property():
    """rq 1.12 and later (CKAN 2.11, 2.12) have ``return_value()``; rq 1.11 (CKAN 2.10) a property of the same name."""
    from types import SimpleNamespace

    assert jobs._return_value(SimpleNamespace(return_value=lambda: {"ok": True})) == {"ok": True}
    assert jobs._return_value(SimpleNamespace(return_value={"ok": True})) == {"ok": True}
    assert jobs._return_value(SimpleNamespace(return_value=None)) is None


@pytest.mark.ckan_config("ckanext.ai_metadata.ai_max_per_user_per_day", "2")
def test_the_daily_limit_per_person_holds_also_without_a_worker_and_for_the_synchronous_action(provider):
    """From a review 2026-12-13: run in the web request, a request was not counted against the person's limits."""
    user, dataset = _editor_and_dataset()
    _start(user, dataset, fresh=True)
    toolkit.get_action("ai_metadata_ai_review_dataset")(_context(user), {"id": dataset["id"]})
    with pytest.raises(toolkit.ValidationError):
        _start(user, dataset, fresh=True)
    with pytest.raises(toolkit.ValidationError):
        toolkit.get_action("ai_metadata_ai_review_dataset")(_context(user), {"id": dataset["id"]})
    assert provider.reviews == 2


def test_the_actions_that_spend_are_not_side_effect_free():
    """A GET (a link, an image) must not start a paid call: CKAN checks CSRF only on a POST."""
    for name in ("ai_metadata_ai_review_dataset", "ai_metadata_read_landing_page"):
        assert not getattr(toolkit.get_action(name), "side_effect_free", False), name


def test_the_synchronous_actions_do_not_wait_between_tries(monkeypatch):
    """Inside a web request there is no pause between tries (review 2026-12-13): 5 + 15 + 45 s would hold the request."""
    from ckanext.ai_metadata import actions, limits

    seen = {}
    monkeypatch.setattr(limits, "guarded", lambda call, **kwargs: seen.update(kwargs) or call())
    assert actions._within_limits({"user": ""}, lambda: "done") == "done"
    assert seen["pauses"] == () and seen["inline"] is True

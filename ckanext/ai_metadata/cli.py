"""Command line: ``ckan -c $CKAN_INI ai-metadata ...`` (worker, review-all, queue, doctor)."""

import click
from ckan.plugins import toolkit


def worker_ttl(seconds):
    """The worker's time to live as the installed rq names it: ``worker_ttl`` from rq 2 (CKAN 2.12), else
    ``default_worker_ttl`` (rq 1.16, CKAN 2.11, which refuses ``worker_ttl``). CKAN's own Worker takes ``**kwargs``
    and hands them to rq's, so it is rq's constructor that is asked."""
    import inspect

    import rq

    names = inspect.signature(rq.Worker.__init__).parameters
    if "worker_ttl" in names or "default_worker_ttl" not in names:
        return {"worker_ttl": seconds}
    return {"default_worker_ttl": seconds}


@click.group("ai-metadata", short_help="Metadata assistant commands.")
def ai_metadata():
    pass


@ai_metadata.command(
    "worker", short_help="Run a worker that does the AI requests waiting in the queues.")
@click.option("--burst", is_flag=True, help="Stop when the queues are empty.")
def worker(burst):
    """Run the AI requests that editors (queue 'ai_metadata') and ``review-all`` (queue
    'ai_metadata_bulk') have queued. Editors' requests come first. Start as many as the AI service
    allows at a time; ``ai_max_concurrent`` keeps them all within that."""
    from ckan.lib.jobs import Worker

    from ckanext.ai_metadata import jobs

    # A short worker time to live: a worker that dies without saying so (a crash) is forgotten after a minute
    # instead of seven, and until then the page would queue requests nobody is going to run.
    Worker([jobs.QUEUE, jobs.BULK_QUEUE], **worker_ttl(60)).work(burst=burst)


@ai_metadata.command(
    "review-all", short_help="Queue AI reviews to have suggestions ready when an editor opens a dataset.")
@click.option("--limit", default=0, show_default=True, help="At most this many datasets (0 = all).")
@click.option("--organization", default="", help="Only this organization (name or id).")
@click.option("--dry-run", is_flag=True, help="Count the datasets, queue nothing.")
@click.option("--public-only", is_flag=True, help="Leave out private datasets: their texts are not sent to the AI service.")
def review_all(limit, organization, dry_run, public_only):
    """Queue a review for every dataset that has none ready for its current text. The reviews are
    made by the workers (``worker``), the landing page is read where the dataset has one, and the result
    is kept until the text changes. Nothing is saved to a dataset: an editor reads the suggestions and
    applies the ones they want. Every review is a paid AI call; start with a small --limit."""
    from ckanext.ai_metadata import cache, jobs

    user = toolkit.get_action("get_site_user")({"ignore_auth": True}, {})["name"]
    context = {"user": user, "ignore_auth": True}
    from ckanext.ai_metadata.actions import _NOT_HARVEST_SOURCES

    fq = _NOT_HARVEST_SOURCES
    if organization:
        fq += " +owner_org:%s" % toolkit.get_action("organization_show")(dict(context), {"id": organization})["id"]
    queued = prepared = start = 0
    while True:
        page = toolkit.get_action("package_search")(dict(context), {
            "fq": fq, "rows": 200, "start": start, "include_private": not public_only, "sort": "name asc"})
        for dataset in page["results"]:
            if limit and queued >= limit:
                break
            if public_only and toolkit.get_action("package_show")(dict(context), {"id": dataset["id"]}).get("private"):
                # Read from the database, not the search index the list came from: one made private since is left out.
                continue
            if dry_run:
                spec = jobs.prepare(dict(context), {"kind": "review", "id": dataset["id"]})
                outcome = "prepared" if cache.review_get(spec["digest"]) else "queued"
            else:
                outcome = jobs.enqueue_prepared_review(dict(context), dataset["id"])
            if outcome in ("prepared", "waiting"):
                prepared += 1
            else:
                queued += 1
        start += len(page["results"])   # the site's search.rows_max may give fewer than asked for
        if (limit and queued >= limit) or not page["results"] or start >= page["count"]:
            break
    click.echo("%s %d review(s), %d already up to date or waiting in the queue." % ("Would queue" if dry_run else "Queued", queued, prepared))
    if not dry_run and queued and not jobs.workers_listening(jobs.BULK_QUEUE):
        click.echo("No worker is running yet: start one with 'ckan ai-metadata worker'.")


@ai_metadata.command("queue", short_help="Show the AI queues, workers, limits and prepared reviews.")
def queue_status():
    from ckan.lib.jobs import get_queue

    from ckanext.ai_metadata import cache, jobs, limits

    for name in (jobs.QUEUE, jobs.BULK_QUEUE):
        silences = jobs.worker_silences(name)
        quiet = " (silent longest: %d s)" % max(silences) if silences else ""
        click.echo("%-26s %d waiting, %d worker(s)%s" % (name, len(get_queue(name)), len(silences), quiet))
    redis = limits.connection()
    if redis is not None:
        click.echo("calls in progress: %d of %s" % (limits.in_use(redis), limits.setting("ai_max_concurrent") or "unlimited"))
        open_for = limits.breaker_open_for(redis)
        click.echo("limits reached today: %s" % (limits.hits_today(redis) or "none"))
        click.echo("breaker: %s" % ("open for %d s" % open_for if open_for else "closed"))
    click.echo("prepared reviews: %d" % cache.prepared_count())
    click.echo("mode: %s" % jobs.mode())


@ai_metadata.command(
    "doctor", short_help="Check what the assistant needs and say what is missing.")
def doctor():
    """List the setup checks (database, AI connection, metadata schema, landing page, guidelines, background work)."""
    from ckanext.ai_metadata import checks

    marks = {checks.OK: "ok     ", checks.WARN: "warning", checks.ERROR: "ERROR  "}
    failed = False
    for check in checks.run_checks():
        click.echo("%s %s: %s" % (marks[check["status"]], check["title"], check["detail"]))
        if check["fix"]:
            click.echo("        -> %s" % check["fix"])
        failed = failed or check["status"] == checks.ERROR
    if failed:
        raise click.exceptions.Exit(1)


def get_commands():
    return [ai_metadata]

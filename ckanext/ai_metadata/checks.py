"""The setup check: what the assistant needs, and what is missing.

One list of checks for the metadata check settings page, the ``ai_metadata_status`` action and the
``ckan ai-metadata doctor`` command. Each check says whether it is fine and, when it is
not, what to do about it. Whether the AI connection can be used comes from ckanext-ai-connector (its own page lists its checks
and has a Test button). Nothing here calls the AI and no key is ever shown.
"""

from ckan import model as ckan_model
from ckan.plugins import toolkit

from ckanext.ai_metadata.localization import _, ungettext

OK, WARN, ERROR = "ok", "warning", "error"


def _check(key, status, title, detail="", fix=""):
    return {"key": key, "status": status, "title": title, "detail": detail, "fix": fix}


def _database():
    from ckanext.ai_metadata.model import ReviewCache

    try:
        from sqlalchemy import inspect

        inspector = inspect(ckan_model.meta.engine)
        present = inspector.has_table(ReviewCache.__tablename__)
    except Exception as error:  # the database itself is not reachable
        return _check("database", ERROR, _("Database"), str(error)[:200])
    if present:
        return _check("database", OK, _("Database"), _("The assistant's tables exist."))
    return _check("database", ERROR, _("Database"), _("The assistant's tables are missing or out of date."),
                  "ckan -c $CKAN_INI db upgrade -p ai_metadata")


def _ai():
    """The AI connection (ckanext-ai-connector): whether it can be used."""
    from ckanext.ai_metadata import ai

    reason = ai.problem()
    if reason:
        return [_check("ai_connector", WARN, _("AI"), reason + " " + _("Only the rule-based review works."))]
    described = ai.api.describe()
    return [_check("ai_connector", OK, _("AI"), _("The shared AI connection is ready ({model}).").format(model=described["model"]))]


def _profile():
    from ckanext.ai_metadata import profiles

    try:
        mode, detail = profiles.profile_source()
        profile = profiles.get_active_profile()
    except toolkit.ValidationError as error:
        message = next(iter(error.error_dict.values()))[0]
        return None, [_check("profile", ERROR, _("Metadata schema"), message)]
    except Exception as error:  # a schema file that cannot be read
        return None, [_check("profile", ERROR, _("Metadata schema"), str(error)[:200])]
    where = {
        "schema_file": _("the schema file %s") % detail,
        "scheming": _("the schema loaded by ckanext-scheming"),
        "ckan_core": _("CKAN's own fields (no schema)"),
    }[mode]
    checks = [_check("profile", OK, _("Metadata schema"),
                     "%s: %s" % (profile.name, where))]
    return profile, checks


LANDING_PAGE_FIELD = "url"


def _schema_field(field_name):
    """The field as the dataset schema has it (ckanext-scheming), else just its name."""
    try:
        schema = toolkit.h.scheming_get_dataset_schema("dataset") or {}
        for field in schema.get("dataset_fields") or []:
            if field.get("field_name") == field_name:
                return field
    except Exception:
        pass
    return {"field_name": field_name}


def _requirement_levels_helper():
    return toolkit.h.requirement_levels_field


def _form_level(field_name):
    """The field's level and whether it is hidden, from ckanext-requirement-levels when its plugin is on; else None."""
    from ckan.plugins import plugin_loaded

    if not plugin_loaded("requirement_levels"):
        return None
    try:
        # The helper takes the schema's field (a dict), not its name: with a name it always failed, quietly.
        return _requirement_levels_helper()(_schema_field(field_name))
    except Exception:   # a level file that cannot be read is requirement-levels' own check
        return None


def _dataset_field_names(part="dataset_fields"):
    """The dataset fields of the active schema (or, with ``part``, its resource fields). Not the profile's labels: those
    hold the resource fields' labels too, and a resource's url (the file's address) is not the dataset's landing page."""
    from ckanext.ai_metadata import profiles

    try:
        schema = profiles.active_schema() or {}
    except Exception:   # unreadable: the other checks say so; this one cannot tell
        return None
    return {f.get("field_name") for f in schema.get(part) or []}


def _pages(profile):
    """Where the AI looks for a page about the dataset (pages.py): the fields of the setting that the schema has, and a
    note for a field the portal named that it does not have."""
    from ckanext.ai_metadata import pages

    if profile is None:
        return []
    dataset_fields, resource_fields = _dataset_field_names(), _dataset_field_names("resource_fields")
    if dataset_fields is None:
        return []
    names = pages.configured()
    named = names != list(pages.DEFAULT)   # the portal chose them; the default's documentation may well be missing

    def present(name):
        return name in (resource_fields or set()) if name == pages.DISTRIBUTION else name in dataset_fields

    found = [n for n in names if present(n)]
    missing = [n for n in names if not present(n)]
    title = _("Pages for the AI")
    problem = pages.setting_problem()
    if problem:
        return [_check("pages", WARN, title,
                       _("The setting page_fields cannot be used (%s), so the default url documentation applies.") % problem,
                       _("Change the fields under \"Where the AI looks for a page about the dataset\" on the Settings page, "
                         "or ckanext.ai_metadata.page_fields."))]
    if named and missing:
        return [_check("pages", WARN, title,
                       _("The schema has no field %s, which the setting names.") % ", ".join(missing),
                       _("Change the fields under \"Where the AI looks for a page about the dataset\" on the Settings page, "
                         "or ckanext.ai_metadata.page_fields."))]
    if not found:
        return []   # the landing page check says what is missing
    shown = ", ".join("%s (%s)" % (profile.label(n) if n != pages.DISTRIBUTION else _("access address of a distribution"), n)
                      for n in found)
    return [_check("pages", OK, title,
                   _("The AI reads the first address in these fields that can be read: %s. One page per review.") % shown)]


def _landing_page(profile, dataset_fields=None):
    """The landing page is what the AI has most to go on: the field should be in the form, in sight, and asked for."""
    from ckanext.ai_metadata import pages

    if profile is None or LANDING_PAGE_FIELD not in pages.configured():
        return []   # a portal that keeps its landing page elsewhere: the pages check covers it
    title = _("Landing page")
    if dataset_fields is None:
        dataset_fields = _dataset_field_names()
        if dataset_fields is None:
            return []
    if LANDING_PAGE_FIELD not in dataset_fields:
        others = [name for name in pages.configured() if name != LANDING_PAGE_FIELD
                  and (name in dataset_fields or name == pages.DISTRIBUTION)]
        found = (_("The schema has no landing page field (url); the AI reads only the other fields named for pages.")
                 if others else
                 _("The schema has no landing page field (url), so the AI has only the texts in the form to go on."))
        return [_check("landing_page", WARN, title, found,
                       _("Add the field url (dcat:landingPage) to the dataset schema."))]
    level = _form_level(LANDING_PAGE_FIELD)
    fix = _("Make the landing page recommended: url: recommended in the file named by ckanext.requirement_levels.file.")
    if level and level.get("hidden"):
        return [_check("landing_page", WARN, title,
                       _("The landing page field is hidden in the form, so editors cannot give the AI the page to read."), fix)]
    if level and level.get("level") == "optional":
        return [_check("landing_page", WARN, title,
                       _("The landing page field is optional, so the form folds it away and editors may not fill it in. "
                         "The AI suggestions are much better with the page."), fix)]
    if LANDING_PAGE_FIELD not in profile.recommended_fields and LANDING_PAGE_FIELD not in profile.required_fields:
        return [_check("landing_page", WARN, title,
                       _("The rule check does not ask for a landing page, though the AI suggestions are much better with "
                         "the page."),
                       _("Mark the field url with field_level: recommended in the dataset schema."))]
    return [_check("landing_page", OK, title,
                   _("The form asks for a landing page, which the AI reads for its suggestions."))]


def _guidance(profile):
    if profile is None:
        return []
    count = len(profile.field_guidance)
    if not count:
        return [_check("guidance", WARN, _("Guidelines for the AI"),
                       _("The AI has no guidelines for any field, so it judges by its own taste."),
                       _("Add help texts to the schema's fields."))]
    return [_check("guidance", OK, _("Guidelines for the AI"),
                   _("%d fields have guidelines (the schema's help texts, else the built-in baseline).") % count)]


def _extra_fields(profile):
    """The further fields the AI gets (extra_fields.py): which, those turned on but left out, and those whose name suggests
    sensitive data. Only shown when the portal has turned some on."""
    from ckanext.ai_metadata import extra_fields, profiles

    if profile is None:
        return []
    try:
        selection = extra_fields.select(profiles.active_schema(), profile)
    except Exception as error:
        return [_check("extra_fields", WARN, _("More fields for the AI"), str(error)[:200])]
    if not selection.fields and not selection.skipped:
        return []
    title = _("More fields for the AI")
    reasons = extra_fields.reasons()
    out = []
    if selection.fields:
        out.append(_check("extra_fields", OK, title,
                          _("Also sent to the AI service, with label, help text, current value and choices: %s.")
                          % ", ".join(f.name for f in selection.fields)))
    if selection.skipped:
        out.append(_check("extra_fields_skipped", WARN, title,
                          _("Turned on but left out: %s.") % "; ".join(
                              "%s (%s)" % (name, reasons.get(reason, reason)) for name, reason in selection.skipped),
                          _("Untick them on the Settings page of the Metadata assistant, or change ckanext.ai_metadata.suggest_fields.")))
    if selection.sensitive:
        out.append(_check("extra_fields_sensitive", WARN, title,
                          _("The names of %s suggest personal data, confidentiality, rights, a licence or the law. The "
                            "portal decides whether their values may go to the AI service.")
                          % ", ".join(selection.sensitive),
                          _("To keep a field from the AI whatever is ticked: ckanext.ai_metadata.blocked_fields.")))
    return out


def _background():
    from ckanext.ai_metadata import cache, jobs, limits

    title = _("Background work")
    try:
        setting = jobs.mode()
        silences = jobs.worker_silences()
        workers = len(silences)
        redis = limits.connection()
        if redis is None:
            return [_check("background", WARN, title, _("Redis is not reachable, so AI requests run in the page."),
                           _("Check CKAN's Redis settings."))]
        from ckan.lib.jobs import get_queue

        waiting = len(get_queue(jobs.QUEUE))
        prepared = cache.prepared_count()
    except Exception as error:
        return [_check("background", WARN, title, str(error)[:200])]
    if setting == "off":
        return [_check("background", OK, title, _("Off: AI requests run in the page."))]
    if workers:
        # Three sentences, each with its own count (2026-12-04: "1 workers" read badly). {count}, not %d: Flask-Babel's
        # ngettext formats the text itself with % {"num": n}, which fails on %d and left the page in English.
        detail = " ".join([
            ungettext("{count} worker listening.", "{count} workers listening.", workers).format(count=workers),
            ungettext("{count} request waiting.", "{count} requests waiting.", waiting).format(count=waiting),
            ungettext("{count} prepared review.", "{count} prepared reviews.", prepared).format(count=prepared)])
        quietest = max(silences)
        detail += " " + (_("The worker that has been silent longest showed a sign of life %(seconds)d s ago; one silent "
                           "for more than %(limit)d s counts as gone, so a worker that died without saying so (with its "
                           "container, say) is still counted until then.")
                         % {"seconds": quietest, "limit": jobs.ALIVE_SECONDS})
        hits = limits.hits_today(redis)
        if hits:
            names = {"rate_limited": _("the AI service limited us"), "breaker_opened": _("the AI service stopped answering"),
                     "busy": _("requests waited too long for a free place"), "user_quota": _("a person reached their limit")}
            what = ", ".join("%s: %d" % (names.get(k, k), n) for k, n in sorted(hits.items()))
            detail += " " + _("Limits reached today (%s).") % what
        if quietest > jobs.STALE_SECONDS:   # with the limits in the line: one note does not hide the other
            return [_check("background", WARN, title, detail + " " + _("A worker beats about every 45 s, so one silent "
                                                                         "this long has probably stopped."),
                           _("If it has, start it again: ckan -c $CKAN_INI ai-metadata worker"))]
        if hits:
            return [_check("background", WARN, title, detail,
                           _("If this is common, use a stronger AI model or plan, or raise the limits."))]
        open_for = limits.breaker_open_for(redis)
        if open_for:
            return [_check("background", WARN, title, detail + " " + _("The AI service has failed repeatedly; requests wait %d seconds.") % open_for)]
        return [_check("background", OK, title, detail)]
    if setting == "on":
        return [_check("background", ERROR, title, _("Requests are queued but no worker is listening."),
                       "ckan -c $CKAN_INI ai-metadata worker")]
    return [_check("background", OK, title, _("No worker: AI requests run in the page, which is fine for a few editors. When several work at once "
                     "(a training session, a large organisation) a request holds a web worker for seconds to minutes; "
                     "start a worker and requests are queued automatically, with no other change."),
                   "ckan -c $CKAN_INI ai-metadata worker")]


def run_checks():
    """The checks, in the order a person sets things up."""
    profile, profile_checks = _profile()
    return ([_database()] + _ai() + profile_checks + _landing_page(profile) + _pages(profile) + _guidance(profile)
            + _extra_fields(profile) + _background())

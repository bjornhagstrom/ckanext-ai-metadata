"""CKAN actions exposed by the extension.

The deterministic action is locally verified. The semantic action remains
read-only and returns validated suggestions without saving them.
"""

from __future__ import annotations

import logging
import re

import ckan.plugins.toolkit as toolkit

from ckanext.ai_metadata import extra_fields, language_codes, markdown
from ckanext.ai_metadata.guidance import BASELINE_GUIDANCE
from ckanext.ai_metadata.profiles import get_active_profile, suggestion_fields
from ckanext.ai_metadata.localization import _
from ckanext.ai_metadata.rules import review_dataset as _review_dataset
from ckanext.ai_metadata.link_results import findings_from_link_check, live_findings
from ckanext.ai_metadata import translation_results


def run_rules(dataset, profile, context=None):
    """The rule findings, and what the link check has found about the addresses (when it is installed)."""
    findings = list(_review_dataset(dataset, profile))
    if context is not None:
        findings.extend(findings_from_link_check(dataset, profile, context))
    return findings
from ckanext.ai_metadata.llm import (
    LandingPageExtract,
    MetadataReviewRequest,
    ProviderError,
    ThemeChoice,
)

log = logging.getLogger(__name__)


def _provider(purpose=None):
    """The assistant's AI over the shared connection, for one of its purposes (``ai.REVIEW``, ``ai.LANDING_PAGE``). A connection that cannot be used (no model, no key, or
    ckanext-ai-connector's plugin missing) is a ValidationError with the reason, as for a failed call, never an uncaught
    error."""
    from ckanext.ai_metadata import ai

    try:
        return ai.assistant(purpose)
    except ProviderError as error:
        log.warning("Metadata assistant provider unavailable: %s", error)
        raise toolkit.ValidationError({"ai": [str(error)]}) from error


def _values(value):
    if value is None:
        return []
    if isinstance(value, str):
        return [part.strip() for part in value.split(",") if part.strip()]
    return [str(part.get("name") if isinstance(part, dict) else part).strip()
            for part in value
            if str(part.get("name") if isinstance(part, dict) else part).strip()]


def _keywords(dataset, profile):
    """The dataset's keywords, from the form's tag_string or a saved dataset's tags.

    package_show returns ``tags`` (a list of dicts), not ``tag_string``, so a
    review of a saved dataset used to see no keywords at all.
    """
    if not profile.keywords_field:
        return []
    return _values(dataset.get(profile.keywords_field)) or _values(dataset.get("tags"))


def _metadata_language(profile=None):
    """The language the metadata is written in: ckanext-ai-translation's source language when it is on, else the site's
    main language. Not the dataset's own ``language`` field, which is the language of the data. (``profile`` is not used;
    kept for the callers.)"""
    return translation_results.source_language()


def _explanation_language(metadata_language):
    """The language the editor reads the AI's reasons in: the page's (the API address carries it, /sv/api/...), or the
    portal's main language outside a web request (``ckan ai-metadata review-all``). Empty when it is the metadata
    language, so the request stays as before."""
    from ckanext.ai_metadata.localization import site_language, ui_language

    try:
        from flask import has_request_context

        language = ui_language() if has_request_context() else site_language()
    except Exception:
        language = site_language()
    # The base language: sv_SE and sv are one language, and one cached review (language_codes.py).
    language = language_codes.base(language)
    if not language or language == language_codes.base(metadata_language):
        return ""
    return language


def _landing_page_extract(data_dict):
    """Accept a previously read page from the caller, or nothing."""
    raw = data_dict.get("landing_page_extract")
    if not raw:
        return None
    try:
        return LandingPageExtract.model_validate(raw)
    except ValueError as error:
        raise toolkit.ValidationError(
            {"landing_page_extract": [_("Invalid page summary.")]}
        ) from error


def _signed_in(context):
    """Refuse an anonymous caller of the AI.

    An AI request is a paid call counted against the user's quota, and a portal that lets anyone create datasets
    (``ckan.auth.anon_create_dataset``) would otherwise let an anonymous draft reach the AI with no quota at all. (A command
    runs as the site user, with ``ignore_auth``.)"""
    if not (context or {}).get("user") and not (context or {}).get("ignore_auth"):
        raise toolkit.NotAuthorized(_("Sign in to use the AI."))


def _authorized_dataset(context, data_dict, require_edit=False):
    """Return saved metadata or an authorized unsaved form draft.

    ``require_edit`` makes a saved dataset need edit rights, not just read
    rights. Used by the AI review: it spends money on the caller's behalf,
    so only editors and sysadmins may start it (the same bar as reading a
    landing page).
    """
    dataset = data_dict.get("dataset")
    if dataset is None:
        dataset_id = data_dict.get("id")
        if not dataset_id:
            raise toolkit.ValidationError({"id": ["Missing value"]})
        toolkit.check_access(
            "package_update" if require_edit else "package_show",
            context, {"id": dataset_id})
        return toolkit.get_action("package_show")(dict(context), {"id": dataset_id})

    if not isinstance(dataset, dict):   # e.g. a JSON text or a list from an API client: a 400, not a crash
        raise toolkit.ValidationError({"dataset": ["Must be an object with the dataset's fields"]})
    dataset_id = dataset.get("id")
    if dataset_id:
        toolkit.check_access("package_update", context, {"id": dataset_id})
    else:
        toolkit.check_access("package_create", context, {})
    return normalize_fluent_form(dataset)


_FLUENT_FORM_KEY = re.compile(r"^(?P<base>.+)_translated-(?P<lang>[a-z]{2,3}(?:[_-][A-Za-z0-9]{2,8})*)$")


def normalize_fluent_form(dataset):
    """Give an unsaved ckanext-fluent form draft its plain field names.

    A fluent form posts e.g. ``title_translated-sv`` and
    ``title_translated-en`` instead of ``title``. The review works on the
    metadata language (see ``_metadata_language``), falling back to the first
    language posted, and reads it as ``title``. Without this, a form using
    fluent is reviewed as if title and description were empty.
    """
    main = _metadata_language()
    found = {}
    for key, value in dataset.items():
        match = _FLUENT_FORM_KEY.match(str(key))
        if match:
            found.setdefault(match["base"], {})[match["lang"]] = value
    if not found:
        return dataset
    normalized = dict(dataset)
    for base, values in found.items():
        if normalized.get(base):
            continue
        normalized[base] = language_codes.lookup(values, main) or next(iter(values.values()), "")
    return normalized


@toolkit.side_effect_free
def ai_metadata_review_dataset(context, data_dict):
    """Run the deterministic rule engine against a dataset. Read-only.

    Never modifies the dataset, and never calls any AI service -- this action only runs the deterministic checks in
    ``ckanext.ai_metadata.rules``. The AI-assisted review is the
    separate action ``ai_metadata_ai_review_dataset``.

    Accepts either:

    - ``id``: an existing dataset's id or name. The dataset is re-fetched
      via ``package_show``, so the review reflects the last *saved* state.
    - ``dataset``: an already-built dataset dict, e.g. unsaved form data
      from the edit page. The form's review panel uses this to review a
      draft before it is saved.

    With ``check_addresses`` (a list of at most three addresses) and the sysadmin's setting for it, the link check is also asked, from the server,
    about those addresses (see link_results.live_findings); a failure there never fails the review.

    Requires the same access ``package_show`` would (read access to the
    dataset), enforced via ``check_access`` below.
    """
    dataset = _authorized_dataset(context, data_dict)

    profile = get_active_profile()
    findings = run_rules(dataset, profile, context)

    return {
        "profile": profile.name,
        "findings": [
            {
                "field": finding.field,
                # The editor sees the field's label, not its internal name.
                "label": profile.label(finding.field) if finding.field else "",
                "severity": finding.severity,
                "code": finding.code,
                "message": finding.message,
                "source": finding.source,
            }
            for finding in findings
        ] + [
            # What the link check says about the addresses the editor has just typed; `address` lets the page keep it
            # while the address stays in the form.
            {"field": "", "label": "", "severity": finding.severity, "code": finding.code, "message": finding.message,
             "source": finding.source, "address": address, "suggestion": finding.suggestion}
            for address, finding in live_findings(data_dict.get("check_addresses") or [], profile, context)
        ] + translation_results.form_findings(context, data_dict),
    }



def ai_metadata_read_landing_page(context, data_dict):
    """Read a public landing page once and return reusable facts. Read-only.

    Split out from the review action on purpose: the managed page fetch is
    the slow, failure-prone half of the work (40-90s, and the provider's
    capacity is not always there). Reading once per URL and reusing the
    result turns every later review into a fast, reliable call. Nothing is
    saved -- the caller holds the extract for the duration of the edit.
    Reads the first page asked for; the job (``ai_metadata_job_start``)
    goes on to the next when one cannot be read.
    """
    spec = prepare_landing_page(context, data_dict)
    first = (spec.get("pages") or [{"url": spec["url"], "kind": "landing"}])[0]
    # POST only (it spends: not side-effect free), and within the same limits as the panel's requests.
    return _within_limits(context, lambda: execute_landing_page(dict(spec, url=first["url"], page_kind=first["kind"])),
                          breaker=False)


def prepare_landing_page(context, data_dict):
    """Check access and the addresses; return the job spec (plain data) for the read. ``pages``: the pages to try in
    order (``[{"url", "kind"}]``, see pages.py), the first that can be read is read; else ``url``, one landing page."""
    from ckanext.ai_metadata import pages as page_choice

    _signed_in(context)
    wanted = page_choice.from_request(data_dict.get("pages"))
    url = str(data_dict.get("url") or "").strip()
    if not wanted and url:
        wanted = [{"url": url, "kind": "landing"}]
    if not wanted:
        raise toolkit.ValidationError({"url": ["Missing value"]})
    dataset_id = data_dict.get("id")
    if dataset_id:
        toolkit.check_access("package_update", context, {"id": dataset_id})
    else:
        toolkit.check_access("package_create", context, {})
    # Reuse the request contract's own validator: public HTTPS only, no
    # credentials in the URL, no loopback or private addresses.
    checked = []
    for page in wanted:
        validated = MetadataReviewRequest(landing_page_url=page["url"]).landing_page_url
        if validated:
            checked.append({"url": str(validated), "kind": page["kind"]})
    if not checked:
        raise toolkit.ValidationError(
            {"url": [_("The page must be a public https address.")]}
        )
    return {"kind": "landing", "url": checked[0]["url"], "pages": checked, "language": _metadata_language()}


AHEAD_AI_SECONDS = 30   # the longest the model may take to read a page that is read ahead of time


class _PortalFetchFailed(ProviderError):
    """The portal's own fetch of a landing page failed; ``service_may_help`` says whether to ask the AI service instead."""

    def __init__(self, message, service_may_help):
        super().__init__(message)
        self.service_may_help = service_may_help


def execute_landing_page(spec):
    """Read one page (``url``, of the kind ``page_kind``) from a spec of :func:`prepare_landing_page` (the slow part; no
    access checks). A distribution's page is read by the portal's own fetch only, and only when it is a web page."""
    from ckanext.ai_metadata import admin_settings, page_fetch

    from ckanext.ai_metadata import ai

    provider = _provider(ai.LANDING_PAGE)
    reader = getattr(provider, "read_landing_page", None)
    text_reader = getattr(provider, "read_landing_page_text", None)
    mode = admin_settings.landing_page_fetch_mode()   # auto (the portal's fetch, then the service's), own, or provider
    ahead = bool(spec.get("ahead"))
    html_only = spec.get("page_kind") == "distribution"
    if spec.get("own_only") and text_reader is not None:
        mode = "own"   # not the first page of a reading: no paid fallback to the service's fetch for each further page
    if ahead and text_reader is not None:
        mode = "own"   # read ahead of time, which nobody asked for: no slow fallback to the service's fetch (up to 180 s of a web process)
    if html_only:
        mode = "own"   # whether the answer is a web page can only be seen by the portal's own fetch
        if text_reader is None:
            raise toolkit.ValidationError({"ai": [_("The chosen AI provider cannot read landing pages.")]})
    if reader is None and text_reader is None:
        raise toolkit.ValidationError({"ai": [_("The chosen AI provider cannot read landing pages.")]})

    def by_our_fetch():
        if text_reader is None:
            raise _PortalFetchFailed(_("The chosen AI provider cannot read landing pages."), True)
        try:
            text = (page_fetch.fetch_text(spec["url"], spec.get("language"), html_only=True) if html_only
                    else page_fetch.fetch_text(spec["url"], spec.get("language")))
        except page_fetch.PageFetchError as error:
            # Not chained: a timeout here must not make the whole job run again.
            raise _PortalFetchFailed(str(error), error.service_may_help) from None
        if ahead:
            return text_reader(spec["url"], text, language=spec["language"], timeout=AHEAD_AI_SECONDS)
        return text_reader(spec["url"], text, language=spec["language"])

    try:
        if mode == "provider" or text_reader is None:
            extract = reader(spec["url"], language=spec["language"])
        elif mode == "own" or reader is None:
            extract = by_our_fetch()
        else:
            # The portal's own fetch is the quick one (about a second, against up to half a minute when the service's cannot reach the page);
            # the service's is for what needs a browser, a document, or a site that keeps the portal out. Not for a page that does not exist:
            # the service would only guess.
            try:
                extract = by_our_fetch()
            except _PortalFetchFailed as error:
                if not error.service_may_help:
                    raise
                log.info("Landing page: the portal's fetch failed (%s), asking the AI service", error)
                extract = None
            if extract is None:
                # Outside the except: a fault of the service must not carry the portal's failed fetch along as its context,
                # or it would pass for a page that cannot be read (jobs._the_page_failed) and the next page be tried.
                extract = reader(spec["url"], language=spec["language"])
    except ProviderError as error:
        log.warning("Landing page read failed: %s", error)
        raise toolkit.ValidationError({"ai": [str(error)]}) from error
    return extract.model_dump(mode="json")


def ai_metadata_ai_review_dataset(context, data_dict):
    """Return validated AI suggestions for selected metadata without saving.

    Only for those who may edit the dataset (or create one, for an unsaved
    draft): editors and sysadmins. Reading rights are not enough.
    """
    spec = prepare_review(context, data_dict)
    # POST only (it spends: not side-effect free), and within the same limits as the panel's requests.
    return _within_limits(context, lambda: execute_review(spec))


def _within_limits(context, call, breaker=True):
    """Run an AI call for the synchronous actions within the limits the panel's requests have: the person's jobs at once
    and requests a day, the portal's concurrent calls and the breaker. A limit reached is a ValidationError."""
    from ckanext.ai_metadata import jobs, limits

    try:
        with jobs.user_limits((context or {}).get("user") or ""):
            # No pauses between tries: this is inside the web request (as the inline path in jobs.py).
            return limits.guarded(call, inline=True, breaker=breaker, pauses=())
    except limits.LimitError as error:
        raise toolkit.ValidationError({"ai": [str(error)]}) from error


def prepare_review(context, data_dict):
    """Check access and build the review request; return the job spec (plain data) for :func:`execute_review`."""
    _signed_in(context)
    dataset = _authorized_dataset(context, data_dict, require_edit=True)
    profile = get_active_profile()
    selection = extra_fields.active(profile)
    owner_organisation = _owner_organisation(dataset)
    catalogue_name = str(toolkit.config.get("ckan.site_title") or "")
    page_url, page_kind, page_list = _page_for_review(dataset, data_dict)
    request = MetadataReviewRequest(
        title=str(dataset.get(profile.title_field) or ""),
        description=str(dataset.get(profile.description_field) or ""),
        keywords=_keywords(dataset, profile),
        allowed_themes=[
            ThemeChoice(uri=uri, label=(getattr(profile, "theme_labels", None) or {}).get(
                uri, uri.rsplit("/", 1)[-1]))
            for uri in sorted(profile.theme_allowed_values)
        ],
        current_theme_uris=_values(dataset.get(profile.theme_field))
        if profile.theme_field
        else [],
        language=_metadata_language(profile),
        explanation_language=_explanation_language(_metadata_language(profile)),
        field_guidance=_guidance_for_request(profile, owner_organisation, catalogue_name),
        owner_organisation=owner_organisation,
        catalogue_name=catalogue_name,
        markdown=markdown.enabled(profile),
        landing_page_url=page_url,
        landing_page_kind=page_kind,
        landing_page_extract=_landing_page_extract(data_dict),
        catalogue_instructions=_catalogue_instructions(
            context, data_dict, "ai_review_instructions"),
        rule_findings=_rule_findings_for_ai(dataset, profile, selection),
        extra_fields=extra_fields.for_request(selection, dataset),
    )
    return {"kind": "review", "package_id": dataset.get("id") or "",
            "request": request.dump(), "pages": page_list}


def _page_for_review(dataset, data_dict):
    """The page the review goes on: ``(url, kind, pages)``. With an extract the form sends the page it was read from
    (``landing_page_url``, ``landing_page_kind``); else the first of the dataset's pages (pages.py), and all of them
    for a review prepared ahead of time, which reads the first that can be read."""
    from ckanext.ai_metadata import pages as page_choice

    # Only public https addresses: an old http:// address gives way to the next page, as in the form.
    found = [page for page in page_choice.candidates(dataset)
             if MetadataReviewRequest(landing_page_url=page["url"]).landing_page_url]
    sent_url = str(data_dict.get("landing_page_url") or "").strip()
    sent_kind = str(data_dict.get("landing_page_kind") or "landing")
    if data_dict.get("landing_page_extract") and sent_url and sent_kind in page_choice.KINDS:
        return sent_url, sent_kind, found
    if found:
        return found[0]["url"], found[0]["kind"], found
    return None, "landing", []


def execute_review(spec):
    """Run the AI review for a spec from :func:`prepare_review` (the slow part; no access checks)."""
    profile = get_active_profile()
    request = _still_turned_on(MetadataReviewRequest.model_validate(spec["request"]), profile)
    from ckanext.ai_metadata import ai

    provider = _provider(ai.REVIEW)
    try:
        result = provider.review(request)
    except ProviderError as error:
        log.warning("Metadata assistant provider failed: %s", error)
        raise toolkit.ValidationError({"ai": [str(error)]}) from error
    return _theme_as_the_field_takes_it(_without_unchanged_text(_clean_description_whitespace(_plain_when_markdown_is_off(
        _without_existing_keywords(_in_schema_names(_valid_extra_suggestions(result.model_dump(mode="json"), request),
                                                    profile, request), profile, request.keywords),
        profile, request.markdown), profile), profile, request), profile, request.current_theme_uris)


def _still_turned_on(request, profile):
    """The request without a further field the portal has turned off or blocked since the request was prepared: a job
    may wait in the queue, and what is sent to the AI service follows the settings when it is sent."""
    if not request.extra_fields:
        return request
    on = {field.name for field in extra_fields.active(profile).fields}
    kept = [field for field in request.extra_fields if field.name in on]
    if len(kept) == len(request.extra_fields):
        return request
    gone = [f.name for f in request.extra_fields if f.name not in on]
    log.info("Further fields turned off since the request was prepared were left out: %s", ", ".join(gone))
    # Nor a rule finding that names one ("recommended_field_missing (provenance)").
    findings = [f for f in request.rule_findings if not any(str(f).endswith("(%s)" % name) for name in gone)]
    return request.model_copy(update={"extra_fields": kept, "rule_findings": findings})


def _in_schema_names(result, profile, request=None):
    """The suggestions under the schema's field names: the model answers with the contract's (``notes``), the schema may
    call the field something else (``description_field``). An extra field keeps its name. A suggestion for a field the
    schema does not have is dropped."""
    names = {f["key"]: f["name"] for f in suggestion_fields(profile)}
    names.update({f.name: f.name for f in (request.extra_fields if request is not None else [])})
    return dict(result, suggestions=[dict(s, field=names[s.get("field")])
                                     for s in result.get("suggestions") or [] if s.get("field") in names])


def _without_unchanged_text(result, profile, request):
    """Drop a title or description suggestion that equals the current text (blank space aside): it changes nothing."""
    def same(a, b):
        return " ".join(str(a or "").split()) == " ".join(str(b or "").split())

    current = {profile.title_field: request.title, profile.description_field: request.description}
    kept = [s for s in result.get("suggestions") or []
            if not (s.get("field") in current and same(s.get("suggested_value"), current[s["field"]]))]
    return dict(result, suggestions=kept)


def _valid_extra_suggestions(result, request):
    """An extra field's suggestion as the field allows it, else dropped (the review stands; the reason is logged with the
    field's name, never the value): a value outside the field's choices (for several, the others are kept), the wrong
    shape, longer than the field's limit (not cut: a cut value is not what the AI suggested), the same as now. Text is
    made plain unless the field is Markdown and Markdown is on."""
    extras = {f.name: f for f in request.extra_fields}
    if not extras:
        return result
    kept = []
    for suggestion in result.get("suggestions") or []:
        field = extras.get(suggestion.get("field"))
        if field is None:
            kept.append(suggestion)
            continue
        value, why = _extra_value(field, suggestion.get("suggested_value"), request.markdown)
        if why:
            log.info("An AI suggestion for the field %s was left out: %s", field.name, why)
            continue
        kept.append(dict(suggestion, suggested_value=value))
    return dict(result, suggestions=kept)


def _extra_value(field, value, markdown_on):
    """``(value, "")`` for a usable suggestion, else ``(None, reason)``."""
    allowed = {choice.value for choice in field.choices}
    if field.kind in ("choice", "multiple_choice"):
        values = value if isinstance(value, list) else [value]
        if field.kind == "choice" and len(values) != 1:
            return None, "not one choice"
        picked = list(dict.fromkeys(str(v) for v in values if str(v) in allowed))
        if not picked:
            return None, "outside the choices"
        current = field.current_value if isinstance(field.current_value, list) else [field.current_value]
        if set(picked) == {str(c) for c in current if c}:
            return None, "unchanged"
        return (picked if field.kind == "multiple_choice" else picked[0]), ""
    if field.kind == "multiple_text":
        return _multiple_text_value(field, value)
    if field.kind == "period":
        return _period_value(field, value)
    if isinstance(value, list):
        return None, "a list for a text"
    text = re.sub(r"</?[A-Za-z][A-Za-z0-9-]*(\s[^<>]*)?/?>", "", str(value or "")).strip()   # no HTML tags ("a < b" stays)
    if not (markdown_on and field.markdown):
        text = markdown.plain_text(text)
    text = markdown.clean_whitespace(text) if field.kind == "long_text" else " ".join(text.split())
    if not text:
        return None, "empty"
    if field.max_length and len(text) > field.max_length:
        return None, "too long"
    if " ".join(text.split()) == " ".join(str(field.current_value or "").split()):
        return None, "unchanged"
    return text, ""


_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _period_value(field, value):
    """``[start, end]``, each a real date YYYY-MM-DD or empty (an open end), at least one of them, start not after end."""
    import datetime

    if not isinstance(value, list) or len(value) != 2:
        return None, "not a period"
    start, end = (str(v or "").strip() for v in value)
    for text in (start, end):
        if text and not _DATE.match(text):
            return None, "not a date"
        try:
            text and datetime.date.fromisoformat(text)
        except ValueError:
            return None, "not a date"
    if not (start or end):
        return None, "empty"
    if start and end and start > end:
        return None, "start after end"
    if [start, end] == list(field.current_value or []):
        return None, "unchanged"
    return [start, end], ""


def _multiple_text_value(field, value):
    """A list of short plain texts, as a whole: each item plain and on one line, empty and repeated ones dropped. Too many
    or too long items drop the suggestion, as for text."""
    def plain(item):   # no HTML tags, one line; Markdown is not taken away (an item may start "1." or hold "_")
        return " ".join(re.sub(r"</?[A-Za-z][A-Za-z0-9-]*(\s[^<>]*)?/?>", "", str(item or "")).split())

    items = value if isinstance(value, list) else [value]
    texts = []
    for item in items:
        text = plain(item)
        if text and text not in texts:
            texts.append(text)
    if not texts:
        return None, "empty"
    if len(texts) > extra_fields.MAX_ITEMS:
        return None, "too many items"
    if field.max_length and any(len(text) > field.max_length for text in texts):
        return None, "too long"
    current = field.current_value if isinstance(field.current_value, list) else [field.current_value]
    if texts == [plain(c) for c in current if plain(c)]:
        return None, "unchanged"
    return texts, ""


def _clean_description_whitespace(result, profile):
    """The description suggestion without blank space that changes nothing (see markdown.clean_whitespace)."""
    suggestions = []
    for suggestion in result.get("suggestions") or []:
        if suggestion.get("field") == profile.description_field and isinstance(suggestion.get("suggested_value"), str):
            suggestion = dict(suggestion, suggested_value=markdown.clean_whitespace(suggestion["suggested_value"]))
        suggestions.append(suggestion)
    return dict(result, suggestions=suggestions)


def _plain_when_markdown_is_off(result, profile, allowed):
    """The description suggestion as plain text when Markdown is off, whatever the model wrote."""
    if allowed:
        return result
    suggestions = []
    for suggestion in result.get("suggestions") or []:
        if suggestion.get("field") == profile.description_field and isinstance(suggestion.get("suggested_value"), str):
            suggestion = dict(suggestion, suggested_value=markdown.plain_text(suggestion["suggested_value"]))
        suggestions.append(suggestion)
    return dict(result, suggestions=suggestions)


def _guidance_for_request(profile, owner_organisation, catalogue_name):
    """The guidelines the AI gets, with the names a title and keywords must not repeat made concrete.

    "The organisation's name" is read by the model as any organisation's. The rule means the catalogue's own,
    so the guidance names it and says other names are not affected.
    """
    guidance = getattr(profile, "field_guidance", None) or {}
    names = [n for n in (owner_organisation, catalogue_name) if n]
    result = {}
    # Under the name the model answers with (its "notes" is the schema's description field, whatever that is called).
    for field in suggestion_fields(profile):
        name = field["name"]
        if not guidance.get(name):
            continue
        if name == profile.theme_field and not getattr(profile, "theme_allowed_values", None):
            continue   # no themes to choose from: the prompt says not to suggest one, and "choose one or two" would not
        text = guidance[name]
        # Only the built-in baseline is made concrete; a schema's own help text is the catalogue's own rule.
        if names and name in (profile.title_field, profile.keywords_field) and text == BASELINE_GUIDANCE.get(name):
            text += (" The names not to repeat here are only the catalogue's own: %s. The name of any other "
                     "organisation, and a place the data is about, is not affected by this rule: if the "
                     "catalogue's own organisation is \"Acme\", the title \"Police incidents in Malmö\" is "
                     "correct as it is, with both \"Police\" and \"Malmö\" kept."
                     % "; ".join('"%s"' % n for n in names))
        result[field["key"]] = text
    return result


# The rule findings an AI suggestion can take care of, as codes (in no language, so that a review prepared by a
# worker and one asked for in a page share their cache entry).
_AI_RULE_CODES = ("description_too_short", "description_could_be_longer", "description_repeats_title",
                  "few_keywords", "many_keywords", "duplicate_keywords", "keywords_not_separated",
                  "theme_not_in_vocabulary", "recommended_field_missing", "required_field_missing")


def _rule_findings_for_ai(dataset, profile, selection=None):
    # Named as the model knows the field (see suggestion_fields); an extra field by its own name.
    fields = {f["name"]: f["key"] for f in suggestion_fields(profile)}
    if not getattr(profile, "theme_allowed_values", None):
        # No themes to choose from: the AI is told not to suggest or ask about one, so a finding about it is no hint.
        fields.pop(getattr(profile, "theme_field", None), None)
    fields.update({f.name: f.name for f in (selection.fields if selection is not None else ())})
    codes = []
    try:
        findings = run_rules(dataset, profile)
    except Exception:  # hints only: a failing rule must not stop the review
        log.warning("The completeness check failed; the review goes without its findings", exc_info=True)
        return []
    for finding in findings:
        if finding.code in _AI_RULE_CODES and finding.field in fields:
            item = "%s (%s)" % (finding.code, fields[finding.field])
            if item not in codes:
                codes.append(item)
    return codes[:20]


def _owner_organisation(dataset):
    """The title of the organisation that owns the dataset in this catalogue ("" when unknown)."""
    organisation = dataset.get("organization")
    if isinstance(organisation, dict) and organisation.get("title"):
        return str(organisation["title"])
    owner = dataset.get("owner_org")
    if not owner:
        return ""
    from ckan import model

    group = model.Group.get(owner)
    return str(group.title or group.name) if group else ""


def _as_ckan_tag(word):
    """A keyword as CKAN can save it (tag_name_validator, tag_length_validator): letters, digits, spaces, - _ and ., 2 to
    100 characters ("children's data" becomes "children s data"); "" when that is not possible."""
    import unicodedata

    text = " ".join(re.sub(r"[^\w \-.]", " ", unicodedata.normalize("NFC", str(word))).split())
    return text if 2 <= len(text) <= 100 else ""


def _theme_as_the_field_takes_it(result, profile, current):
    """A theme suggestion the theme field can take (a browser test 2026-11-24: "Environment, Health" set a plain select
    to Health only, and came back when Environment was already chosen). For a field of one theme: one theme, and none
    when the current one is among those suggested. For several: none when it names only themes the dataset has.
    None for a theme field without choices: the AI is told not to suggest one, and a free text is no theme."""
    if not getattr(profile, "theme_field", None):
        return result
    multiple = getattr(profile, "theme_multiple", True)
    allowed = set(getattr(profile, "theme_allowed_values", None) or [])
    have = {str(uri) for uri in current or []}
    kept = []
    for suggestion in result.get("suggestions") or []:
        if suggestion.get("field") == profile.theme_field:
            value = suggestion.get("suggested_value")
            values = [str(v) for v in (value if isinstance(value, list) else [value])
                      if v and str(v) in allowed]   # a label or an unknown theme is no choice
            if not values or set(values) <= have or (not multiple and have & set(values)):
                continue
            if not multiple:
                suggestion = dict(suggestion, suggested_value=values[0])
        kept.append(suggestion)
    return dict(result, suggestions=kept)


def _without_existing_keywords(result, profile, existing):
    """Drop suggested keywords the dataset already has (the AI sometimes repeats them).

    A keyword suggestion is added to the current keywords, so a repeated one changes nothing. A suggestion
    left with no new keyword is removed.
    """
    known = {str(k).strip().lower() for k in existing or []}
    kept = []
    for suggestion in result.get("suggestions") or []:
        if suggestion.get("field") == profile.keywords_field:
            value = suggestion.get("suggested_value")
            words = value if isinstance(value, list) else [w for w in str(value or "").split(",")]
            fresh = []
            for word in words:
                # As CKAN can save it: letters, digits, spaces, - _ and . ("children's data" would be refused).
                text = _as_ckan_tag(word)
                if text and text.lower() not in known and text.lower() not in {f.lower() for f in fresh}:
                    fresh.append(text)
            if not fresh:
                continue
            suggestion = dict(suggestion, suggested_value=fresh if isinstance(value, list) else ", ".join(fresh))
        kept.append(suggestion)
    return dict(result, suggestions=kept)


def _catalogue_instructions(context, data_dict, name):
    """The catalogue's instructions for the AI. A sysadmin may pass a draft
    in ``catalogue_instructions`` to try it before saving (the admin page's
    "Try on a dataset"); for anyone else it is refused."""
    from ckanext.ai_metadata import admin_settings

    draft = data_dict.get("catalogue_instructions")
    if draft is None:
        return admin_settings.instructions(name)
    toolkit.check_access("ai_metadata_ai_settings", context, {})
    try:
        draft = admin_settings._instructions(draft)
    except toolkit.Invalid as error:
        raise toolkit.ValidationError({"catalogue_instructions": [error.error]})
    return draft


def ai_metadata_ai_settings_reset(context, data_dict):
    """Forget the metadata check's settings saved in the interface (sysadmins). The AI connection's are ckanext-ai-connector's
    (ai_connector_reset)."""
    from ckanext.ai_metadata import admin_settings

    toolkit.check_access("ai_metadata_ai_settings", context, data_dict)
    admin_settings.reset()
    return {"reset": list(admin_settings.EDITABLE)}


def ai_metadata_status(context, data_dict):
    """What the assistant needs and what is missing (sysadmins). Calls no AI service."""
    from ckanext.ai_metadata import checks

    toolkit.check_access("ai_metadata_ai_settings", context, data_dict)
    result = checks.run_checks()
    return {"ok": all(c["status"] != checks.ERROR for c in result), "checks": result}


def _overview_message(code, label):
    """The text of an overview row whose datasets have different texts for the same rule: the rules that name a value
    of the dataset (a theme, a keyword, an address, a distribution) say it in general here, so that a row about many
    datasets is not headed by one of them. ``None`` for a rule without one: the overview keeps the first dataset's
    text."""
    texts = {
        "theme_not_in_vocabulary": lambda: _(
            "'{field}' has a value that is not one of the predefined themes.").format(field=label),
        "duplicate_keywords": lambda: _("'{field}' has the same keyword more than once.").format(field=label),
        "description_too_short": lambda: _(
            "'{field}' is very short. Describe what the dataset contains, why it exists and how it can be used."
        ).format(field=label),
        "description_could_be_longer": lambda: _(
            "'{field}' is short. A longer description helps readers who do not know the data.").format(field=label),
        "many_keywords": lambda: _(
            "'{field}' has many keywords. Keep the ones that describe the data best.").format(field=label),
        "hvd_licence": lambda: _(
            "A high-value dataset must be published under CC0 or CC BY 4.0, and the licence does not meet the HVD rules."),
        "api_without_service": lambda: _(
            "A distribution looks like an API but is not described as a data service."),
        "service_on_file": lambda: _(
            "A distribution has a data service, but its address looks like a file download."),
        "link_has_spaces": lambda: _("An address has a space in it. Addresses cannot contain spaces."),
        "link_without_scheme": lambda: _(
            "An address does not start with http:// or https://. Without it the link does not work."),
        "link_not_secure": lambda: _("An address starts with http://. If the site supports https, use that instead."),
    }
    if code.startswith("link_") and not label:   # an address of a distribution (rules/links.py gives it no field)
        texts.update({
            "link_has_spaces": lambda: _("An address of a distribution has a space in it. Addresses cannot contain spaces."),
            "link_without_scheme": lambda: _(
                "An address of a distribution does not start with http:// or https://. Without it the link does not work."),
            "link_not_secure": lambda: _(
                "An address of a distribution starts with http://. If the site supports https, use that instead."),
        })
    text = texts.get(code)
    return text() if text else None


# ckanext-harvest's sources are datasets of their own type in the search index, not metadata to review.
_NOT_HARVEST_SOURCES = "-dataset_type:harvest"


@toolkit.side_effect_free
def ai_metadata_catalogue_overview(context, data_dict):
    """How many datasets each rule of the check has something to say about, over the whole catalogue (sysadmins).

    Runs the deterministic rules only (no AI, no address checks), on every active dataset, and groups the findings by rule and field.
    When the datasets of a row have different texts (the rule names a value of each), the row has a general text.
    With ckanext-ai-translation on, its findings about missing or out-of-date translations are counted too.

    :param limit: how many datasets to list per finding (default 50)
    :returns: ``{"datasets": n, "findings": [{"code", "field", "label", "severity", "message", "count", "datasets": [{"name", "title"}]}]}``,
        the most common first
    """
    toolkit.check_access("ai_metadata_ai_settings", context, data_dict)
    try:
        limit = int(data_dict.get("limit") or 50)
    except (TypeError, ValueError):
        raise toolkit.ValidationError({"limit": [_("Give a whole number.")]})
    profile = get_active_profile()
    search_context = {"user": context.get("user") or "", "ignore_auth": True}
    groups, total, start = {}, 0, 0
    while True:
        page = toolkit.get_action("package_search")(dict(search_context), {
            "rows": 500, "start": start, "include_private": True, "sort": "name asc", "fq": _NOT_HARVEST_SOURCES})
        for dataset in page["results"]:
            total += 1
            counted = set()   # a dataset counts once per row, however many findings the rule has in it
            found = [(finding, profile.label(finding.field) if finding.field else "")
                     for finding in _review_dataset(dataset, profile)]
            found += translation_results.findings(dataset)
            for finding, label in found:
                if (finding.code, finding.field or "") in counted:
                    continue
                counted.add((finding.code, finding.field or ""))
                group = groups.setdefault((finding.code, finding.field or ""), {
                    "code": finding.code, "field": finding.field or "",
                    "label": label,
                    "severity": finding.severity, "message": finding.message, "count": 0, "datasets": []})
                group["count"] += 1
                if finding.message != group["message"] and not group.get("general"):
                    general = _overview_message(finding.code, label)
                    if general:
                        group["message"], group["general"] = general, True
                if len(group["datasets"]) < limit:
                    group["datasets"].append({"name": dataset["name"], "title": dataset.get("title") or dataset["name"]})
        # As many as came back: the site's search.rows_max may give fewer than asked for (review 2026-12-13).
        start += len(page["results"])
        if not page["results"] or start >= page["count"]:
            break
    for group in groups.values():
        group.pop("general", None)
    return {"datasets": total, "findings": sorted(groups.values(), key=lambda g: (-g["count"], g["code"], g["field"]))}


@toolkit.side_effect_free
def ai_metadata_render_markdown(context, data_dict):
    """The text as the site renders Markdown, for the preview. Signed-in users only; nothing is stored."""
    if not context.get("user") and not context.get("ignore_auth"):
        raise toolkit.NotAuthorized("Sign in to preview.")
    return {"html": markdown.render(str(data_dict.get("text") or ""))}

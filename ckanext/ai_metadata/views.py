"""HTTP endpoint for the deterministic rule engine.

The dataset form's review button uses the matching CKAN action for
unsaved drafts. This endpoint remains useful for inspecting a saved dataset
directly as JSON.
"""

from __future__ import annotations

import ckan.plugins.toolkit as toolkit
from flask import Blueprint, jsonify
from ckanext.ai_metadata.localization import _

blueprint = Blueprint("ai_metadata", __name__)


@blueprint.before_request
def _form_token_checked():
    """A form sent to this extension's pages carries CKAN's CSRF token, and it is checked here, the same on every CKAN
    version. As in CKAN, a request signed in with an API token is not checked (no cookie is involved), nor a site that
    has turned the check off (``WTF_CSRF_ENABLED``)."""
    from flask import current_app, g, request

    if request.method in ("GET", "HEAD", "OPTIONS") or g.get("login_via_auth_header"):
        return None
    csrf = current_app.extensions.get("csrf")
    if csrf is None or not current_app.config.get("WTF_CSRF_ENABLED", True):
        return None
    csrf.protect()   # a missing or wrong token: CKAN's 400 page
    return None


@blueprint.route("/dataset/<dataset_id>/ai-metadata/review")
def review(dataset_id):
    """Return rule-engine findings for one dataset, as JSON.

    Read-only (GET): runs no AI, saves nothing. Requires the same access a
    view of the dataset itself would.
    """
    context = {"user": toolkit.g.user, "auth_user_obj": toolkit.g.userobj}
    try:
        result = toolkit.get_action("ai_metadata_review_dataset")(
            context, {"id": dataset_id}
        )
    except toolkit.ObjectNotFound:
        return jsonify({"success": False, "error": _("Dataset not found.")}), 404
    except toolkit.NotAuthorized:
        return jsonify({"success": False, "error": _("Not authorized.")}), 403
    return jsonify({"success": True, "result": result})


@blueprint.route("/ai-metadata/help", strict_slashes=False)
def help():
    """How the assistant works, for editors: a page of text, no data."""
    return toolkit.render("ai_metadata/help.html")


def _admin_context():
    user = toolkit.current_user
    return {"user": user.name if user.is_authenticated else ""}


@blueprint.route("/ckan-admin/ai-metadata", methods=["GET", "POST"], strict_slashes=False)
def ai_settings():
    """This extension's admin root: the AI connection is ckanext-ai-connector's (/ckan-admin/ai), so it goes there;
    without that extension's plugin, the check settings are where this extension's pages begin."""
    from ckanext.ai_metadata import ai

    context = _admin_context()
    try:
        toolkit.check_access("ai_metadata_ai_settings", context, {})
    except toolkit.NotAuthorized:
        return toolkit.abort(403, _("Not authorized."))
    from ckan.plugins import plugin_loaded

    if ai.api is not None and plugin_loaded("ai_connector"):
        return toolkit.redirect_to("ai_connector.settings_page")
    return toolkit.redirect_to("ai_metadata.check_settings")


def ai_settings_url():
    """The AI settings page: ckanext-ai-connector's when its plugin is on (no detour through the old address), else the old
    address, which leads to this extension's check settings."""
    from ckan.plugins import plugin_loaded

    if plugin_loaded("ai_connector"):
        return toolkit.url_for("ai_connector.settings_page")
    return toolkit.url_for("ai_metadata.ai_settings")


def _plugin_names():
    plugins = toolkit.config.get("ckan.plugins") or []
    return plugins.split() if isinstance(plugins, str) else list(plugins)


def _ai_ready():
    """Can the AI be used: ckanext-ai-connector is on, and a model and key are set? (The instructions to the AI do nothing
    without them.)"""
    from ckanext.ai_metadata import ai

    return ai.ready()


@blueprint.route("/ckan-admin/ai-metadata/check", methods=["GET", "POST"], strict_slashes=False)
def check_settings():
    """What the metadata check does, for sysadmins (2026-10-21): Markdown and the live address check.

    Separate from the AI page: the rule check works without any AI, and the address check needs the link check, not the AI.
    """
    from ckanext.ai_metadata import admin_settings

    context = _admin_context()
    try:
        toolkit.check_access("ai_metadata_ai_settings", context, {})
    except toolkit.NotAuthorized:
        return toolkit.abort(403, _("Not authorized."))

    form = {row["name"]: row["value"] for row in admin_settings.overview(admin_settings.CHECK_FIELDS)}
    errors = {}
    if toolkit.request.method == "POST":
        if toolkit.request.form.get("step") == "reset":
            admin_settings.reset(admin_settings.CHECK_FIELDS)
            toolkit.h.flash_success(_("The settings from the server's configuration apply again."))
            return toolkit.redirect_to("ai_metadata.check_settings")
        from ckanext.ai_metadata import extra_fields

        submitted = {name: (toolkit.request.form.get(name) or "").strip() for name in admin_settings.CHECK_FIELDS}
        submitted["suggest_fields"] = extra_fields.setting_value(toolkit.request.form.getlist("suggest_field"))
        form.update(submitted)
        try:
            admin_settings.save(context, submitted)
        except toolkit.ValidationError as error:
            errors = error.error_dict
        else:
            toolkit.h.flash_success(_("The settings are saved and apply now."))
            return toolkit.redirect_to("ai_metadata.check_settings")
    from ckanext.ai_metadata import checks

    return toolkit.render("ai_metadata/admin/check_settings.html", {
        "form": form, "errors": errors, "rows": admin_settings.overview(admin_settings.CHECK_FIELDS),
        "link_check_on": "link_check" in _plugin_names(), "checks": checks.run_checks(),
        "extra_fields": _extra_field_rows(form.get("suggest_fields")), "max_fields": _max_fields()})


def _max_fields():
    from ckanext.ai_metadata import extra_fields

    return extra_fields.MAX_FIELDS


def _extra_field_rows(configured):
    """The schema's fields for the list of further fields on the metadata check page: whether each is on, can be used, is
    blocked or has a name that suggests sensitive data."""
    from ckanext.ai_metadata import extra_fields, profiles

    try:
        schema, profile = profiles.active_schema(), profiles.get_active_profile()
    except Exception:
        return []
    on = set(extra_fields.turned_on(schema, configured))
    patterns = extra_fields.blocked_patterns()
    reasons = extra_fields.reasons()
    kinds = {"text": _("Short text"), "long_text": _("Long text"), "choice": _("One choice from a list"),
             "multiple_choice": _("Choices from a list"), "multiple_text": _("A list of texts"),
             "period": _("A time period")}
    rows = []
    for field in extra_fields.candidates(schema, profile):
        blocked = extra_fields.is_blocked(field.name, patterns)
        reason = "blocked" if blocked else field.reason
        rows.append({"name": field.name, "label": extra_fields.page_label(field.label, field.name),
                     "kind": kinds.get(field.kind, ""), "choices": len(field.choices),
                     "on": field.name in on, "usable": not reason, "reason": reasons.get(reason, reason),
                     "sensitive": field.sensitive or field.name == getattr(profile, "license_field", None),
                     "marked": field.marked})
    return rows


@blueprint.route("/ckan-admin/ai-metadata/overview", strict_slashes=False)
def overview():
    """The gaps in the whole catalogue, by rule (sysadmins, 2026-10-29): which of the rule check's findings are common."""
    try:
        result = toolkit.get_action("ai_metadata_catalogue_overview")(_admin_context(), {})
    except toolkit.NotAuthorized:
        return toolkit.abort(403, _("Not authorized."))
    return toolkit.render("ai_metadata/admin/overview.html", {"overview": result})


def _dataset_id(text):
    """A dataset's name or id from what was typed: a name, or its address."""
    text = (text or "").strip().rstrip("/")
    if "/dataset/" in text:
        text = text.split("/dataset/", 1)[1].split("/", 1)[0].split("?", 1)[0]
    return text


def _matching_datasets(context, text):
    """The datasets whose name or title holds the typed text, at most six (CKAN's own completion). The field's list offers
    the typed text itself first, so a click or Enter at once tries a part of a title (browser test 2026-12-10)."""
    text = (text or "").strip()
    if not text:
        return []
    try:
        return toolkit.get_action("package_autocomplete")(context, {"q": text, "limit": 6})
    except (toolkit.NotAuthorized, toolkit.ValidationError):
        return []


def _trial_labels(suggestions):
    """What to call the fields of a trial's suggestions: the four the AI suggests for by role, named as the panel names
    them, else the schema's label; the field's own name when the profile cannot be read (browser test 2026-12-10: the
    page showed ``notes`` and ``tag_string``)."""
    from ckanext.ai_metadata.profiles import get_active_profile, suggestion_fields

    try:
        profile = get_active_profile()
    except Exception:
        return {}
    roles = {field["name"]: field["key"] for field in suggestion_fields(profile)}
    names = {"title": _("Title"), "notes": _("Description"), "tag_string": _("Keywords"), "theme": _("Theme")}
    fields = {suggestion.get("field") for suggestion in suggestions or [] if suggestion.get("field")}
    return {field: names.get(roles.get(field)) or profile.label(field) for field in fields}


@blueprint.route("/ckan-admin/ai-metadata/instructions", methods=["GET", "POST"], strict_slashes=False)
def ai_instructions():
    """The catalogue's own instructions to the AI, for sysadmins (2026-10-03).

    The whole instruction to the AI for a review is the text here; ours is only the default. "Try on a dataset" runs it with the text in the form, without saving it.
    """
    from ckanext.ai_metadata import admin_settings

    context = _admin_context()
    try:
        toolkit.check_access("ai_metadata_ai_settings", context, {})
    except toolkit.NotAuthorized:
        return toolkit.abort(403, _("Not authorized."))

    form = {name: admin_settings.instructions(name) for name in admin_settings.INSTRUCTIONS}
    errors, trial, dataset_text = {}, None, ""
    if toolkit.request.method == "POST":
        step = toolkit.request.form.get("step")
        if step == "reset":
            admin_settings.reset(admin_settings.INSTRUCTIONS)
            toolkit.h.flash_success(_("The default instructions apply again."))
            return toolkit.redirect_to("ai_metadata.ai_instructions")
        form = {name: toolkit.request.form.get(name) or "" for name in admin_settings.INSTRUCTIONS}
        trials = {"try": ("ai_metadata_ai_review_dataset", "ai_review_instructions")}
        if step in trials:
            action, name = trials[step]
            dataset_text = toolkit.request.form.get("dataset") or ""
            dataset_id = _dataset_id(dataset_text)
            try:
                if dataset_id:   # an empty field is the trial's own error ("Missing value") below
                    toolkit.get_action("package_show")(dict(context), {"id": dataset_id})
            except toolkit.ObjectNotFound:
                # Not a name or an id: part of a title, as typed. One dataset that matches is the one meant.
                matches = _matching_datasets(context, dataset_text)
                if len(matches) == 1:
                    dataset_id = dataset_text = matches[0]["name"]
                elif matches:
                    errors = {"dataset": [_("Several datasets match. Choose one: {names}").format(
                        names=", ".join("%s (%s)" % (m["title"], m["name"]) for m in matches))]}
            except toolkit.NotAuthorized:
                pass   # the trial's own action says so
            try:
                if not errors:
                    result = toolkit.get_action(action)(context, {
                        "id": dataset_id, "catalogue_instructions": form[name]})
                    trial = {"kind": step, "result": result, "labels": _trial_labels(result.get("suggestions"))}
            except toolkit.ObjectNotFound:
                errors = {"dataset": [_("Dataset not found.")]}
            except toolkit.ValidationError as error:
                # Where the editor looks: the page opens at the trial, so an error of the trial itself (no AI, the call
                # failed) is shown there, not under the instruction field far above it. Only an error about the
                # instruction text goes to that field, and one about the dataset to the dataset field.
                if "id" in error.error_dict:
                    place = "dataset"
                elif "catalogue_instructions" in error.error_dict:
                    place = name
                else:
                    place = "trial"
                errors = {place: [str(v[0]) if isinstance(v, list) else str(v) for v in error.error_dict.values()]}
        else:
            try:
                admin_settings.save_instructions(context, form)
            except toolkit.ValidationError as error:
                errors = error.error_dict
            else:
                toolkit.h.flash_success(_("The instructions are saved and apply now."))
                return toolkit.redirect_to("ai_metadata.ai_instructions")

    rows = {row["name"]: row for row in admin_settings.overview(admin_settings.INSTRUCTIONS)}
    return toolkit.render("ai_metadata/admin/ai_instructions.html", {
        "form": form, "errors": errors, "trial": trial, "dataset": dataset_text,
        "defaults": {name: admin_settings.default_instructions(name)
                     for name in admin_settings.INSTRUCTIONS},
        "saved": {name: rows[name]["saved"] for name in rows},
        "ai_ready": _ai_ready(),
        "max_length": admin_settings.INSTRUCTIONS_MAX_LENGTH,
    })

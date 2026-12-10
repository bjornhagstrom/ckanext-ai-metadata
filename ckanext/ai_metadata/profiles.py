"""Wires the framework-agnostic rule engine to CKAN, ckanext-scheming and config.

This is the only module in the extension allowed to import ``yaml`` or
``ckan.plugins.toolkit`` -- everything under ``ckanext.ai_metadata.rules``
stays free of those dependencies on purpose. The part that needs no CKAN
instance (:func:`build_profile`) can be unit tested; see test_profiles.py.

Which profile applies (``ckanext.ai_metadata.profile``, default ``auto``):

``auto``       a schema file if ``ckanext.ai_metadata.schema_file`` is set, else the
               dataset schema ckanext-scheming has loaded, else the built-in ``ckan_core``.
``schema_file`` the schema file; the option must be set.
``scheming``   the dataset schema ckanext-scheming has loaded.
``ckan_core``  CKAN's own fields (title, description, tags, licence, ...), for a portal
               without a schema.

A catalogue declares what is particular to it in an optional top-level
``ai_metadata`` block of its schema (see :func:`build_profile`); nothing about any
one catalogue is built into this extension.
"""

from __future__ import annotations

import dataclasses
import functools
from typing import Mapping

from ckanext.ai_metadata.guidance import baseline_for
from ckanext.ai_metadata.localization import _
from ckanext.ai_metadata.rules import RuleProfile

PREFIX = "ckanext.ai_metadata."
MODES = ("auto", "schema_file", "scheming", "ckan_core")

# Recommended when a schema says nothing: the fields most portals have. Only those the schema
# actually has are used. The description is among them: without it an empty description went unremarked while a
# short one was flagged (browser test on CKAN 2.10, 2026-12-10).
DEFAULT_RECOMMENDED_FIELDS = ("notes", "tag_string", "license_id", "url")

def ckan_core_schema():
    """CKAN's own dataset fields, for a portal with no schema at all. Labels per language (``in_languages``): a page shows
    its own language, the AI gets the portal's main language, whoever's page the request comes from."""
    from ckanext.ai_metadata.localization import N_, in_languages as L

    return {
        "dataset_fields": [
            {"field_name": "title", "label": L(N_("Title")), "required": True},
            {"field_name": "notes", "label": L(N_("Description"))},
            {"field_name": "tag_string", "label": L(N_("Tags"))},
            {"field_name": "license_id", "label": L(N_("License")), "form_snippet": "license.html"},
            {"field_name": "url", "label": L(N_("Source"))},
            {"field_name": "maintainer", "label": L(N_("Maintainer"))},
            {"field_name": "maintainer_email", "label": L(N_("Maintainer email"))},
        ],
        "resource_fields": [],
        "ai_metadata": {
            "name": "ckan_core",
            "recommended_fields": list(DEFAULT_RECOMMENDED_FIELDS),
        },
    }


def build_profile(
    schema: Mapping[str, object],
    *,
    name: str = "schema",
) -> RuleProfile:
    """Build a :class:`RuleProfile` from an already-parsed ckanext-scheming schema dict.

    Pure function: no file or CKAN access. Everything is read from the schema, and the
    schema may refine it in a top-level ``ai_metadata`` block (all keys optional):

    ``name``                  the profile's name (shown in findings).
    ``recommended_fields``    fields that should have a value. Else the fields marked
                              ``field_level: recommended``, else a small default.
    ``theme_field``, ``keywords_field``, ``license_field``, ``title_field``,
    ``description_field``, ``min_description_words``  as in :class:`RuleProfile`.
    ``guidance_markers``      strings that end a help text's instruction (the rest is a note
                              for the editor, not for the AI).
    ``markdown``              true or false to say whether descriptions are Markdown; else it follows the description
                              field's form snippet (``markdown.html``, ``fluent_markdown.html``).
    ``description_tip_words``  a description shorter than this gets a tip that it could be longer (default 25).
    ``baseline_guidance``     false to leave out the built-in guidance (guidance.py) for fields whose help
                              text says nothing. Default true.

    Multilingual (ckanext-fluent) fields such as ``title_translated`` stand for the core field (``title``) they hold;
    translating them is ckanext-ai-translation's, which reads its own ``ai_translation`` block.
    """
    settings = dict(schema.get("ai_metadata") or {})
    dataset_fields = [f for f in schema.get("dataset_fields", []) if "field_name" in f]
    present = {f["field_name"] for f in dataset_fields}

    def setting(key, default):
        return settings.get(key) if settings.get(key) is not None else default

    recommended = settings.get("recommended_fields")
    if recommended is None:
        # The defaults go by the core field a multilingual one holds (notes_translated is notes), and the description
        # is the schema's description field, whatever it is called.
        core_present = present | {name[: -len("_translated")] for name in present if name.endswith("_translated")}
        description = setting("description_field", "notes")
        defaults = [description if name == "notes" else name for name in DEFAULT_RECOMMENDED_FIELDS]
        recommended = [
            f["field_name"] for f in dataset_fields
            if f.get("field_level") == "recommended" and not f["field_name"].endswith("_translated")
        ] or [name for name in defaults if name in core_present]

    theme_field = setting("theme_field", "theme" if "theme" in present else None)
    keywords_field = setting("keywords_field", "tag_string" if "tag_string" in present else None)
    license_field = setting("license_field", "license_id" if "license_id" in present else None)

    profile = RuleProfile.from_scheming_dict(
        str(setting("name", name)),
        schema,
        recommended_fields=tuple(recommended),
        theme_field=theme_field,
        keywords_field=keywords_field,
        title_field=setting("title_field", "title"),
        description_field=setting("description_field", "notes"),
        license_field=license_field,
        min_description_words=int(setting("min_description_words", 8)),
        description_tip_words=int(setting("description_tip_words", 25)),
        guidance_markers=tuple(settings.get("guidance_markers") or ()),
    )
    if settings.get("markdown") is not None:
        description_markdown = bool(settings["markdown"])
    else:
        description_markdown = any(
            "markdown" in str(f.get("form_snippet") or "")
            for f in dataset_fields
            if (f["field_name"][: -len("_translated")] if f["field_name"].endswith("_translated") else f["field_name"])
            == profile.description_field)
    profile = dataclasses.replace(profile, description_markdown=description_markdown)
    if settings.get("baseline_guidance", True):
        present_core = {n[: -len("_translated")] if n.endswith("_translated") else n for n in present}
        wanted = present_core | ({"theme"} if theme_field else set())
        baseline = baseline_for(wanted)
        if baseline:
            profile = dataclasses.replace(profile, field_guidance={**baseline, **profile.field_guidance})
    return profile


def suggestion_fields(profile: RuleProfile) -> list[dict[str, str]]:
    """The fields the AI may suggest values for, in the order of the response contract.

    Each is ``{"name", "key", "kind"}``: ``name`` is the schema's field (``description_field`` may be any field),
    ``key`` the name the model answers with (the contract's: ``title``, ``notes``, ``tag_string``, ``theme``, whatever
    the schema calls the field) and ``kind`` how a value is written in the form (``text``, ``long_text``, ``keywords``,
    ``choice``). No label: the panel names the four with its own translated texts (a schema's label is often in one
    language only, or longer, such as "Theme according to DCAT-AP-SE"). A role the schema has no field for is left out.
    The server turns the model's keys into names before anything else reads the answer, and the panel works on names
    and kinds, so a schema that gives a role to a field of its own gets suggestions in that field.
    """
    roles = (("title", profile.title_field, "text"), ("notes", profile.description_field, "long_text"),
             ("tag_string", profile.keywords_field, "keywords"), ("theme", profile.theme_field, "choice"))
    return [{"name": name, "key": key, "kind": kind} for key, name, kind in roles if name]


def load_profile_from_file(path: str) -> RuleProfile:
    """Read a scheming schema YAML file from disk and build a profile from it."""
    import yaml

    with open(path, "r", encoding="utf-8") as fh:
        schema = yaml.safe_load(fh)
    return build_profile(schema, name="schema_file")


@functools.lru_cache(maxsize=8)
def _cached_profile_for_file(path: str) -> RuleProfile:
    return load_profile_from_file(path)


@functools.lru_cache(maxsize=8)
def _cached_schema_file(path: str):
    import yaml

    with open(path, "r", encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def active_schema():
    """The schema dict the active profile is built from (see :func:`get_active_profile`)."""
    mode, detail = profile_source()
    if mode == "schema_file":
        return _cached_schema_file(detail)
    if mode == "scheming":
        return _scheming_schema()
    return ckan_core_schema()


def _scheming_schema():
    """The dataset schema ckanext-scheming has loaded, or None without scheming."""
    try:
        from ckanext.scheming.helpers import scheming_get_dataset_schema
    except ImportError:
        return None
    try:
        return scheming_get_dataset_schema("dataset")
    except Exception:  # scheming loaded but no dataset schema configured
        return None


def profile_source():
    """Which profile applies and where it comes from: ``(mode, detail)``.

    ``mode`` is ``"schema_file"``, ``"scheming"`` or ``"ckan_core"``; ``detail`` the file path
    for a file, else ``""``. Raises ``ValidationError`` when the configuration asks for
    something that is not there.
    """
    import ckan.plugins.toolkit as toolkit

    asked = (toolkit.config.get(PREFIX + "profile") or "auto").strip()
    if asked not in MODES:
        raise toolkit.ValidationError({PREFIX + "profile": [
            _("Unknown profile '%s'. Use one of: %s.") % (asked, ", ".join(MODES))]})
    path = toolkit.config.get(PREFIX + "schema_file") or ""
    if asked == "ckan_core":
        return "ckan_core", ""
    if asked in ("auto", "schema_file") and path:
        return "schema_file", path
    if asked == "schema_file":
        raise toolkit.ValidationError({PREFIX + "schema_file": [
            _("Config option not set. Point it at the ckanext-scheming schema YAML file this "
              "portal uses, or leave the profile on 'auto'.")]})
    if asked in ("auto", "scheming") and _scheming_schema():
        return "scheming", ""
    if asked == "scheming":
        raise toolkit.ValidationError({PREFIX + "profile": [
            _("ckanext-scheming has no dataset schema loaded. Use the profile 'ckan_core' "
              "or point schema_file at a schema.")]})
    return "ckan_core", ""


def get_active_profile() -> RuleProfile:
    """Return the :class:`RuleProfile` to use for this CKAN instance (see the module docstring)."""
    mode, detail = profile_source()
    if mode == "schema_file":
        return _cached_profile_for_file(detail)
    if mode == "scheming":
        return build_profile(_scheming_schema(), name="scheming")
    return build_profile(ckan_core_schema(), name="ckan_core")

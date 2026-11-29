"""More fields for the AI to suggest values for, beyond title, description, keywords and theme (2026-11-22).

Two things are kept apart:

- **What is possible** for a field (its kind, its list of choices, its guideline, a length limit): read from the
  schema, refined by the field's own ``ai_suggest`` mapping and by what another extension says about a field it owns
  (``ckanext.ai_metadata.api.describe_fields``).
- **What is on**: only the portal decides, one field at a time. The list saved on the metadata check page goes first,
  then the server's ``ckanext.ai_metadata.suggest_fields`` (the same option: a saved value overrides the server's),
  then the fields marked ``ai_suggest`` in the schema. ``none`` means no field. An extension never turns a field on.

A portal may block fields (``ckanext.ai_metadata.blocked_fields``, names or patterns such as ``*personal*``), and an
extension may say a field of its own is never for the AI. Nothing is blocked by default: a field whose name suggests
personal data, confidentiality, rights or a licence can be turned on, and the page and the setup check point it out,
since whether such data may go to the AI service is the portal's to judge (where the service runs, agreements, the
law that applies).

Supported kinds: ``text`` and ``long_text`` (a text box, also one per language with ckanext-fluent), ``choice`` and
``multiple_choice`` (a list of choices written in the schema), ``multiple_text`` (a list of texts) and ``period`` (a
repeating field with exactly ``start`` and ``end`` date boxes). Not supported: choices from a helper (``choices_helper``:
read from the database, they may hold names of people), single dates, addresses, JSON, other repeating fields, lists in
several languages, and fields with no box in the form.
"""

from __future__ import annotations

import dataclasses
import fnmatch
import re
from typing import Any, Mapping, Optional

from ckanext.ai_metadata import language_codes
from ckanext.ai_metadata.localization import _, pick_language

PREFIX = "ckanext.ai_metadata."
SUGGEST_OPTION = PREFIX + "suggest_fields"
BLOCKED_OPTION = PREFIX + "blocked_fields"
NONE = "none"

KINDS = ("text", "long_text", "choice", "multiple_choice", "multiple_text", "period")
MAX_FIELDS = 8
MAX_CHOICES = 60
MAX_CHOICES_TOTAL = 150
MAX_LENGTH = {"text": 300, "long_text": 5000, "multiple_text": 300}   # multiple_text: per item
MAX_ITEMS = 20   # the most items the AI may suggest for a multiple_text field
GUIDANCE_MAX = 1000
LABEL_MAX = 120

# The fields that already have a role, or are not metadata to suggest (the dataset's address, its organisation).
_NOT_CANDIDATES = {"name", "owner_org", "id", "private", "state", "type", "url"}
# Words in a field's name that suggest the AI should not decide its value (a warning, not a block).
SENSITIVE_WORDS = ("license", "licence", "rights", "legislation", "legal", "personal", "classification",
                   "confidential", "secrecy")
BUILT_IN_KEYS = ("title", "notes", "tag_string", "theme")
_NAME = re.compile(r"^[A-Za-z0-9_\-]+$")

_SINGLE_CHOICE = {"select", "radio"}
_MULTIPLE_CHOICE = {"multiple_select", "multiple_checkbox"}
_LONG_TEXT_SNIPPETS = ("markdown", "textarea")
_UNSUPPORTED_PRESETS = {
    "date": "date", "datetime": "date", "datetime_tz": "date", "dcat_date": "date",
    "json_object": "json", "dataset_slug": "role", "dataset_organization": "role",
    "tag_string_autocomplete": "keywords", "resource_url_upload": "address", "organization_url_upload": "address",
}


@dataclasses.dataclass(frozen=True)
class Candidate:
    """A field of the schema and whether the AI can suggest values for it."""

    name: str
    label: Any                  # as the schema gives it: a text, or a text per language
    kind: str = ""              # one of KINDS; "" when not supported
    reason: str = ""            # why not supported (a code, see REASONS), "" when it is
    choices: tuple = ()         # ((value, label as the schema gives it), ...)
    guidance: str = ""
    max_length: int = 0
    markdown: bool = False
    marked: bool = False        # ai_suggest in the schema
    fluent: bool = False        # ckanext-fluent: one box per language, <name>-<language>; the AI writes the metadata language's

    @property
    def sensitive(self) -> bool:
        return is_sensitive(self.name)


def reasons():
    """Why a field cannot get suggestions, in the page's language."""
    return {
        "date": _("a date: the AI would guess it"),
        "address": _("an address: the AI would guess it"),
        "json": _("a JSON value"),
        "fluent_list": _("a list in several languages (not supported yet)"),
        "repeating": _("a field with parts of its own (not supported yet)"),
        "fluent": _("a field in several languages of a kind the assistant does not know"),
        "choices_helper": _("its choices come from the database and may hold names of people"),
        "no_choices": _("a list with no choices in the schema"),
        "hidden": _("not in the form"),
        "keywords": _("a field for keywords"),
        "role": _("has a role of its own"),
        "unknown": _("a kind of field the assistant does not know"),
        "licence": _("the licence list of CKAN: the editor chooses the licence"),
        "kind": _("the kind asked for does not fit the field"),
        "blocked": _("blocked by the portal"),
        "never": _("the extension that owns it says the AI should not suggest values for it"),
        "missing": _("not in the schema"),
        "too_many": _("more than {count} fields are on").format(count=MAX_FIELDS),
        "too_many_choices": _("more than {count} choices").format(count=MAX_CHOICES),
        "choices_total": _("more than {count} choices in all").format(count=MAX_CHOICES_TOTAL),
    }


def usable(schema: Mapping[str, Any], profile, blocked=None) -> set:
    """The names of the fields that could be turned on now (supported and not blocked): the boxes the page lets one tick."""
    patterns = blocked_patterns(blocked)
    return {c.name for c in candidates(schema, profile) if c.kind and not is_blocked(c.name, patterns)}


def is_sensitive(name: str) -> bool:
    """Whether the field's name suggests personal data, confidentiality, rights, a licence or the law."""
    low = name.lower()
    return any(word in low for word in SENSITIVE_WORDS)


def _plain(text: str) -> str:
    return re.sub(r"<[^>]+>", " ", str(text or "")).strip()


def _choices(field: Mapping[str, Any]) -> tuple:
    return tuple((str(c.get("value")), c.get("label", c.get("value")))
                 for c in field.get("choices") or [] if isinstance(c, Mapping) and c.get("value") not in (None, ""))


def _derived_kind(field: Mapping[str, Any]) -> tuple[str, str]:
    """``(kind, "")`` from the schema's preset and form snippet, or ``("", reason)``."""
    preset = str(field.get("preset") or "")
    snippet = field.get("form_snippet", "text.html")
    if "repeating_subfields" in field or "subfields" in field:
        parts = [p for p in field.get("repeating_subfields") or field.get("subfields") or [] if isinstance(p, Mapping)]
        names = {str(p.get("field_name")) for p in parts}
        dates = all(str(p.get("preset") or "") in ("date", "dcat_date") or str(p.get("form_snippet") or "") == "date.html"
                    for p in parts)
        if names == {"start", "end"} and len(parts) == 2 and dates:
            return "period", ""   # a time period, as ckanext-dcat's temporal_coverage: a start and an end date box
        return "", "repeating"
    if preset.startswith("fluent") or "fluent" in str(snippet or "") or field["field_name"].endswith("_translated"):
        if snippet is None:
            return "", "hidden"
        if "link" in preset or "url" in preset:
            return "", "address"   # fluent_link: an address per language
        return _fluent_kind(preset + " " + str(field.get("form_snippet") or ""))
    if "choices_helper" in field:
        return "", "choices_helper"
    if snippet is None:
        return "", "hidden"
    snippet = str(snippet)
    if preset in _UNSUPPORTED_PRESETS:
        return "", _UNSUPPORTED_PRESETS[preset]
    if preset == "multiple_text" or "multiple_text" in snippet:
        return "multiple_text", ""
    if preset in _SINGLE_CHOICE or "multiple" in preset or field.get("choices") is not None:
        if not _choices(field):
            return "", "no_choices"
        multiple = preset in _MULTIPLE_CHOICE or "multiple" in snippet or "checkbox" in snippet
        return ("multiple_choice" if multiple else "choice"), ""
    if preset == "markdown" or any(word in snippet for word in _LONG_TEXT_SNIPPETS):
        return "long_text", ""
    for word, why in (("date", "date"), ("upload", "address"), ("url", "address"), ("email", "address"),
                      ("json", "json")):
        if word in snippet:
            return "", why
    if "email" in field["field_name"].lower():
        return "", "address"
    if preset or snippet not in ("text.html", "large_text.html"):   # large_text: a wide one-line box
        return "", "unknown"   # a form snippet of its own (a licence list, a map...): the schema can say ai_suggest: {kind: text}
    return "text", ""


def _fluent_kind(preset_and_snippet: str) -> tuple[str, str]:
    """A ckanext-fluent field: its text kind, from its preset or snippet (``fluent_text``, ``fluent_markdown``,
    ``fluent_core_translated`` ...). A list in several languages (``fluent_tags``) is not supported."""
    if "tags" in preset_and_snippet:
        return "", "fluent_list"
    if "markdown" in preset_and_snippet:
        return "long_text", ""
    if "text" in preset_and_snippet or "core_translated" in preset_and_snippet or "title" in preset_and_snippet:
        return "text", ""
    return "", "fluent"


def _described(name: str) -> dict:
    """What another extension has said about a field it owns (api.describe_fields)."""
    from ckanext.ai_metadata import api

    return dict(api.described().get(name) or {})


def candidate(field: Mapping[str, Any], guidance: str = "") -> Candidate:
    """What the AI could do with one field of the schema, before anything is turned on."""
    name = field["field_name"]
    kind, reason = _derived_kind(field)
    own = field.get("ai_suggest")
    own = dict(own) if isinstance(own, Mapping) else {}
    described = _described(name)
    if described.get("never"):
        return Candidate(name, field.get("label", name), reason="never")
    wanted = own.get("kind") or described.get("kind")
    if wanted:
        if wanted not in KINDS:
            return Candidate(name, field.get("label", name), reason="kind")
        if kind and ((kind in ("choice", "multiple_choice")) != (wanted in ("choice", "multiple_choice"))
                     or (kind == "multiple_text") != (wanted == "multiple_text")
                     or (kind == "period") != (wanted == "period")):
            return Candidate(name, field.get("label", name), reason="kind")
        if not kind and reason not in ("unknown",):
            return Candidate(name, field.get("label", name), reason=reason)
        if wanted in ("choice", "multiple_choice") and not _choices(field):
            return Candidate(name, field.get("label", name), reason="no_choices")
        kind, reason = wanted, ""
    if not kind:
        return Candidate(name, field.get("label", name), reason=reason)
    text = _plain(own.get("guidance") or described.get("guidance") or guidance)[:GUIDANCE_MAX]
    limit = MAX_LENGTH.get(kind, 0)
    for source in (own, described):
        if source.get("max_length"):
            try:
                limit = min(int(source["max_length"]), limit or int(source["max_length"]))
            except (TypeError, ValueError):
                pass
            break
    snippet = str(field.get("form_snippet") or "")
    preset = str(field.get("preset") or "")
    fluent = preset.startswith("fluent") or "fluent" in snippet or name.endswith("_translated")
    return Candidate(name, field.get("label", name), kind=kind, choices=_choices(field), guidance=text,
                     max_length=limit, markdown=(kind == "long_text" and ("markdown" in snippet or "markdown" in preset)),
                     marked=bool(field.get("ai_suggest")), fluent=fluent)


def candidates(schema: Mapping[str, Any], profile) -> list[Candidate]:
    """Every dataset field of the schema that has no role of its own, supported or not, in the schema's order."""
    roles = {profile.title_field, profile.description_field, getattr(profile, "keywords_field", None),
             getattr(profile, "theme_field", None)}
    roles |= {name + "_translated" for name in roles if name}
    roles |= set(BUILT_IN_KEYS)   # the model's names for the four: a field so named would take over a role's suggestions
    guidance = getattr(profile, "field_guidance", None) or {}
    out = []
    for field in schema.get("dataset_fields") or []:
        name = field.get("field_name")
        if not name or name in roles or name in _NOT_CANDIDATES:
            continue
        found = candidate(field, guidance.get(name, ""))
        if not found.kind and found.reason == "unknown" and str(field.get("form_snippet") or "") == "license.html":
            found = dataclasses.replace(found, reason="licence")   # CKAN's licence box, whatever the field is called
        out.append(found)
    return out


# --- what is on ---------------------------------------------------------------------------------------------------

def parse_names(value) -> Optional[list[str]]:
    """The names in a setting, ``[]`` for ``none``, or None when nothing is set."""
    if value is None:
        return None
    if isinstance(value, (list, tuple)):
        value = " ".join(str(v) for v in value)
    text = str(value).replace(",", " ").strip()
    if not text:
        return None
    if text.lower() == NONE:
        return []
    return list(dict.fromkeys(part for part in text.split() if part))


def setting_value(names) -> str:
    """How a list of names is saved: the names, or ``none``."""
    return " ".join(names) if names else NONE


def valid_setting(value: str) -> str:
    """The saved form of a submitted setting; raises ValueError for a name that cannot be a field's."""
    names = parse_names(value)
    if names is None:
        return ""
    bad = [n for n in names if not _NAME.match(n)]
    if bad:
        raise ValueError(", ".join(bad))
    return setting_value(names)


def schema_marked(schema: Mapping[str, Any]) -> list[str]:
    """The fields the schema marks with ``ai_suggest``."""
    return [f["field_name"] for f in schema.get("dataset_fields") or []
            if f.get("field_name") and f.get("ai_suggest")]


def turned_on(schema: Mapping[str, Any], configured=None) -> list[str]:
    """The fields the portal has turned on: the setting (saved on the page or the server's), else the schema's marks."""
    if configured is None:
        from ckan.plugins import toolkit

        configured = toolkit.config.get(SUGGEST_OPTION)
    names = parse_names(configured)
    return schema_marked(schema) if names is None else names


def blocked_patterns(configured=None) -> list[str]:
    if configured is None:
        from ckan.plugins import toolkit

        configured = toolkit.config.get(BLOCKED_OPTION)
    return parse_names(configured) or []


def is_blocked(name: str, patterns) -> bool:
    return any(fnmatch.fnmatchcase(name.lower(), pattern.lower()) for pattern in patterns)


@dataclasses.dataclass(frozen=True)
class Selection:
    """The fields in use, and those turned on but left out, with the reason."""

    fields: tuple = ()          # Candidate, in the schema's order
    skipped: tuple = ()         # (name, reason code)
    sensitive: tuple = ()       # names of fields in use whose name suggests sensitive data


def select(schema: Mapping[str, Any], profile, configured=None, blocked=None) -> Selection:
    """The extra fields the review sends to the AI, within the limits."""
    wanted = turned_on(schema, configured)
    if not wanted:
        return Selection()
    patterns = blocked_patterns(blocked)
    by_name = {c.name: c for c in candidates(schema, profile)}
    roles = {profile.title_field, profile.description_field, getattr(profile, "keywords_field", None),
             getattr(profile, "theme_field", None), *BUILT_IN_KEYS, *_NOT_CANDIDATES}
    licence = getattr(profile, "license_field", None)
    fields, skipped, total = [], [], 0
    for name in [c for c in by_name if c in wanted] + [n for n in wanted if n not in by_name]:
        found = by_name.get(name)
        if found is None:
            skipped.append((name, "role" if name in roles else "missing"))
        elif is_blocked(name, patterns):
            skipped.append((name, "blocked"))
        elif not found.kind:
            skipped.append((name, found.reason))
        elif len(found.choices) > MAX_CHOICES:
            skipped.append((name, "too_many_choices"))
        elif total + len(found.choices) > MAX_CHOICES_TOTAL:
            skipped.append((name, "choices_total"))
        elif len(fields) >= MAX_FIELDS:
            skipped.append((name, "too_many"))
        else:
            fields.append(found)
            total += len(found.choices)
    return Selection(tuple(fields), tuple(skipped), tuple(f.name for f in fields if f.sensitive or f.name == licence))


def active(profile=None) -> Selection:
    """The selection for the active schema; empty when the schema cannot be read."""
    from ckanext.ai_metadata import profiles

    try:
        profile = profile or profiles.get_active_profile()
        return select(profiles.active_schema(), profile)
    except Exception:
        return Selection()


# --- what is sent and shown ---------------------------------------------------------------------------------------

def for_request(selection: Selection, dataset: Mapping[str, Any]) -> list[dict]:
    """The extra fields as the AI gets them: label and choice labels in the portal's main language, the current value."""
    out = []
    for field in selection.fields:
        value = _language_value(dataset, field.name) if field.fluent else dataset.get(field.name)
        if field.kind == "period":
            current = _period(dataset, field.name)
        elif field.kind in ("multiple_choice", "multiple_text"):
            current = _as_list(value, split_commas=field.kind == "multiple_choice")
        else:
            current = "" if value is None else (", ".join(_as_list(value)) if isinstance(value, list) else str(value))
        out.append({
            "name": field.name,
            "label": pick_language(field.label, page=False, default=field.name)[:LABEL_MAX],
            "kind": field.kind,
            "current_value": current,
            "choices": [{"value": v, "label": pick_language(label, page=False, default=v)[:LABEL_MAX]}
                        for v, label in field.choices],
            "max_length": field.max_length,
            "markdown": field.markdown,
            "guidance": field.guidance,
        })
    return out


def _as_list(value, split_commas=True) -> list[str]:
    """A list from a list, a JSON list, or text (split on commas for a list of choices; one item for a list of texts,
    whose items may hold commas)."""
    if value is None or value == "":
        return []
    if isinstance(value, str):
        text = value.strip()
        if text.startswith("["):
            import json

            try:
                return [str(v) for v in json.loads(text) if v is not None and str(v).strip()]
            except ValueError:
                pass
        if not split_commas:
            return [text] if text else []
        return [part.strip() for part in text.split(",") if part.strip()]
    return [str(v) for v in value if v is not None and str(v).strip()]


def _period(dataset: Mapping[str, Any], name: str) -> list[str]:
    """The first period of a period field as ``[start, end]``: from the form's boxes (``name-N-start``, the lowest N:
    ckanext-scheming does not renumber after a group is removed), else the saved
    list of periods; ``[]`` when there is none."""
    import json

    groups = sorted(int(m.group(1)) for key in dataset if isinstance(key, str)
                    for m in [re.match(r"^%s-(\d+)-start$" % re.escape(name), key)] if m)
    start = dataset.get("%s-%d-start" % (name, groups[0])) if groups else None
    end = dataset.get("%s-%d-end" % (name, groups[0])) if groups else None
    if start is None and end is None:
        value = dataset.get(name)
        if isinstance(value, str) and value.strip().startswith("["):
            try:
                value = json.loads(value)
            except ValueError:
                value = None
        first = value[0] if isinstance(value, list) and value and isinstance(value[0], Mapping) else {}
        start, end = first.get("start"), first.get("end")
    start, end = str(start or "").strip()[:10], str(end or "").strip()[:10]
    return [start, end] if (start or end) else []


def _main_language() -> str:
    """The metadata language, as the review uses it (ckanext-ai-translation's source language, else the portal's)."""
    from ckanext.ai_metadata import translation_results

    try:
        return str(translation_results.source_language() or "")
    except Exception:
        return ""


def _language_value(dataset: Mapping[str, Any], name: str) -> str:
    """A multilingual field's text in the metadata language: from the form's box for it (``name-sv``), else the saved
    value (a dict per language, or the same as JSON); empty when that language has none. Only when the metadata language
    is unknown, the first language there is."""
    import json

    main = _main_language()
    boxes = {key[len(name) + 1:]: v for key, v in dataset.items()
             if isinstance(key, str) and key.startswith(name + "-") and re.match(r"^[a-z]{2,3}([_-][A-Za-z0-9]{2,8}){0,2}$",
                                                                                 key[len(name) + 1:])}
    value = dataset.get(name)
    if isinstance(value, str) and value.strip().startswith("{"):
        try:
            value = json.loads(value)
        except ValueError:
            pass
    saved = value if isinstance(value, Mapping) else {}
    if main:
        # The metadata language's text, or none: another language's text is never sent as the current value (the
        # panel shows and writes the metadata language's box). pt_BR also finds fluent's pt.
        for source in (boxes, saved):
            code = language_codes.match(main, source.keys())   # sv_SE finds sv, sv finds sv_SE (language_codes.py)
            if code is not None:
                return str(source[code] or "")
        return "" if (boxes or saved) else str(value or "")   # a plain text (no boxes, nothing saved per language)
    for source in (boxes, saved):   # no metadata language known: the first language there is
        for text in source.values():
            if text:
                return str(text)
    return "" if isinstance(value, Mapping) else str(value or "")


def page_label(label, default: str) -> str:
    """A label in the page's language. A plain one goes through the page's translations, as ckanext-scheming shows it
    ("Title" is "Titel" on a Swedish page)."""
    if isinstance(label, str) and label:
        try:
            import ckan.plugins.toolkit as toolkit

            return str(toolkit._(label))
        except Exception:
            return label
    return pick_language(label, default=default)


def for_panel(selection: Selection) -> list[dict]:
    """The extra fields as the panel needs them: name, kind and the label and choices in the page's language."""
    return [{"name": f.name, "key": f.name, "kind": f.kind, "label": page_label(f.label, f.name),
             "markdown": f.markdown, "fluent": f.fluent, "language": _main_language() if f.fluent else "",
             "choices": [{"value": v, "label": page_label(label, v)} for v, label in f.choices]}
            for f in selection.fields]

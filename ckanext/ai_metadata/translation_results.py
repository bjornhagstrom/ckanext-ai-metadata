"""What ckanext-ai-translation says about a dataset's translations, for the catalogue overview, and the metadata language.

Translating metadata is ckanext-ai-translation's (from 0.3.0 of this extension). When it is installed and its plugin is on,
the catalogue overview counts its findings (missing or out-of-date translations) next to the rule check's, and the review
uses its source language. Otherwise nothing is added and the metadata language is the portal's main language. Only
``ckanext.ai_translation.api`` is used, from version ``MIN_API``, and for the completeness check of a dataset its action
``ai_translation_check``, which its own form part uses too.
"""

from __future__ import annotations

import logging
import re

from typing import List, Tuple

from ckan import plugins
from ckan.plugins import toolkit

from ckanext.ai_metadata.rules.engine import Finding

log = logging.getLogger(__name__)

MIN_API = 1

try:
    from ckanext.ai_translation import api
except ImportError:   # not installed
    api = None


def _api():
    """ckanext-ai-translation's API when it can be used here, else None."""
    if api is None or getattr(api, "API_VERSION", 0) < MIN_API or not plugins.plugin_loaded("ai_translation"):
        return None
    return api


def source_language() -> str:
    """The language the metadata is written in: ckanext-ai-translation's source language, else ``ckan.locale_default``."""
    found = _api()
    if found is not None:
        try:
            language = found.source_language()
        except Exception:
            language = ""
        if language:
            return str(language)
    return toolkit.config.get("ckan.locale_default") or "en"


def findings(dataset) -> List[Tuple[Finding, str]]:
    """ckanext-ai-translation's findings about one saved dataset's translations, as the review's findings with the field's
    label (in the page's language, as that extension names it); empty without it."""
    found = _api()
    if found is None:
        return []
    try:
        items = found.findings(dataset) or []
    except Exception:   # the other extension's failure must not stop the overview
        return []
    return [(Finding(field=str(item.get("field") or ""), severity=str(item.get("severity") or "info"),
                     code=str(item.get("code") or ""), message=str(item.get("message") or ""),
                     source=str(item.get("source") or "")),
             str(item.get("label") or item.get("field") or ""))
            for item in items if isinstance(item, dict) and item.get("code")]


def form_findings(context, data_dict) -> list:
    """ckanext-ai-translation's findings for the dataset the completeness check reviews (``dataset``, a form draft, or
    ``id``), as that check's plain dicts; empty without it. The completeness check then says what is not translated or
    out of date too (Björn 2026-11-26; a browser test found "nothing to remark on" above a list of missing
    translations). Its action reads a draft with the saved checksums and asks for edit access, as its own form part does.
    Hints only: someone who may not edit the dataset, or any failure, gets none."""
    if _api() is None:
        return []
    try:
        check = toolkit.get_action("ai_translation_check")
    except KeyError:
        return []
    draft = data_dict.get("dataset")
    asked = {"dataset": _as_posted(draft)} if isinstance(draft, dict) else {"id": data_dict.get("id")}
    try:
        answer = check({"user": context.get("user"), "auth_user_obj": context.get("auth_user_obj")}, asked)
    except (toolkit.NotAuthorized, toolkit.ObjectNotFound):   # may not edit the dataset: no translation findings
        return []
    except Exception:   # the other extension failed: the review goes on without its findings
        log.warning("The translation check failed; the review goes without its findings", exc_info=True)
        return []
    keys = ("field", "label", "severity", "code", "message", "source")
    return [{key: str(finding.get(key) or "") for key in keys}
            for finding in (answer or {}).get("findings") or [] if isinstance(finding, dict) and finding.get("code")]


def _as_posted(draft):
    """The panel's draft with a text area's line breaks as a browser posts them and the saved texts have them (CRLF), as
    ckanext-ai-translation's own form part sends it: its check compares the draft with the saved texts and checksums, and
    LF against CRLF would call a translation out of date that is not (only a text area's value has line breaks)."""
    def posted(value):
        if isinstance(value, str):
            return re.sub(r"\r?\n", "\r\n", value)
        if isinstance(value, list):
            return [posted(item) for item in value]
        return value

    return {key: posted(value) for key, value in draft.items()}

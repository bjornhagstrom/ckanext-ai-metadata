"""Which page the AI reads about a dataset (2026-12-03).

The landing page (CKAN's ``url``, ``dcat:landingPage``) is what the AI has most to go on. Not every dataset has one, and
not every portal keeps it in ``url`` (one keeps it in a field of its own, such as ``landing_page``). So the portal names the
fields to look in, in order (``ckanext.ai_metadata.page_fields``, also on the metadata check page); the first address that
can be read is read. One page per review: the cost and the wait stay those of one page.

- A dataset field: its value, or each of its values (``documentation`` holds several).
- ``access_url``: the distributions' access addresses, off unless named, and read only when the answer is a web page
  (HTML): such an address is as often the service itself.
- Never a download address or a resource's ``url``: those are files (data), not pages about the data.
"""

from __future__ import annotations

import json
import re

from ckan.plugins import toolkit

from ckanext.ai_metadata.localization import _

SETTING = "ckanext.ai_metadata.page_fields"
DEFAULT = ("url", "documentation")
DISTRIBUTION = "access_url"
NEVER = ("download_url",)   # files; a resource's url is never named, since "url" means the dataset's
MAX_FIELDS = 5
MAX_PAGES = 10   # addresses tried at most, all fields together
KINDS = ("landing", "documentation", "distribution")
_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_\-]{0,99}$")


def parse(value):
    """The field names in a setting value (spaces or commas between them), in order, without repeats. Raises ValueError
    for a name that cannot be a field or that names files."""
    names = []
    for name in re.split(r"[\s,]+", str(value or "").strip()):
        if not name:
            continue
        if not _NAME.match(name):
            raise ValueError(_("%s is not a field name.") % name)
        if name in NEVER:
            raise ValueError(_("%s holds files, not pages; it cannot be read.") % name)
        if name not in names:
            names.append(name)
    if len(names) > MAX_FIELDS:
        raise ValueError(_("At most %d fields.") % MAX_FIELDS)
    return names


def setting_problem():
    """Why the configured value cannot be used (then the default applies), or None."""
    try:
        parse(toolkit.config.get(SETTING))
    except ValueError as error:
        return str(error)
    return None


def configured():
    """The fields to look in, in order: the saved or configured value, else ``url documentation``."""
    try:
        names = parse(toolkit.config.get(SETTING))
    except ValueError:
        names = []
    return names or list(DEFAULT)


def kind(field):
    """What sort of page a field holds, for the texts and for the AI: the documentation, a distribution's page, or the
    landing page (``url``, or a field a portal names for it)."""
    if field == "documentation":
        return "documentation"
    if field == DISTRIBUTION:
        return "distribution"
    return "landing"


def _values(value):
    """The addresses in a field's value: a text, a list, or a list stored as JSON text (ckanext-scheming)."""
    if isinstance(value, (list, tuple)):
        items = value
    else:
        text = str(value or "").strip()
        if text.startswith("["):
            try:
                items = json.loads(text)
            except ValueError:
                items = [text]
        else:
            items = [text]
    return [str(item).strip() for item in items if isinstance(item, str) and str(item).strip()]


def candidates(dataset, fields=None):
    """The pages to try for a dataset dict, in order: ``[{"url", "kind", "field"}]``, at most :data:`MAX_PAGES`."""
    found, seen = [], set()
    for field in fields if fields is not None else configured():
        if field == DISTRIBUTION:
            values = [v for resource in dataset.get("resources") or [] for v in _values(resource.get(DISTRIBUTION))]
        else:
            values = _values(dataset.get(field))
        for url in values:
            if url not in seen:
                seen.add(url)
                found.append({"url": url, "kind": kind(field), "field": field})
    return found[:MAX_PAGES]


def from_request(value):
    """The pages a form sends (``pages``: a list of ``{"url", "kind"}``), checked: known kinds, at most :data:`MAX_PAGES`,
    no repeats. A distribution page is only taken when the portal has named ``access_url``."""
    if not isinstance(value, list):
        return []
    allowed = set(configured())
    pages, seen = [], set()
    for item in value:
        if not isinstance(item, dict):
            continue
        url, page_kind = str(item.get("url") or "").strip(), str(item.get("kind") or "landing")
        if not url or url in seen or page_kind not in KINDS:
            continue
        if page_kind == "distribution" and DISTRIBUTION not in allowed:
            continue
        seen.add(url)
        pages.append({"url": url, "kind": page_kind})
    return pages[:MAX_PAGES]


def form_fields():
    """For the form's script: the fields to read, in order, with their kind (``access_url`` is not in the form; the
    distributions' addresses come with :func:`distribution_pages`)."""
    return [{"field": field, "kind": kind(field)} for field in configured()]


def distribution_pages(dataset):
    """The distributions' access addresses, when the portal has named ``access_url``; else none."""
    if DISTRIBUTION not in configured() or not isinstance(dataset, dict):
        return []
    return [page["url"] for page in candidates(dataset, [DISTRIBUTION])]

"""The contract other extensions use. Import from here only; everything else in this package may change.

Version 0.x may still change this module; from 1.0 nothing here is removed or changed within a major version, and
``API_VERSION`` grows by one when something is added.

An extension that adds fields to the dataset schema can tell the metadata assistant how the AI should treat them, when
the schema alone does not say enough. It never turns a field on: only the portal does that (the metadata check page,
``ckanext.ai_metadata.suggest_fields``, or ``ai_suggest`` in its schema). Call it when the plugin loads, so that it costs
nothing when the assistant is not installed::

    try:
        from ckanext.ai_metadata import api as ai_metadata
    except ImportError:
        ai_metadata = None

    if ai_metadata is not None:
        ai_metadata.describe_fields({
            "hvd_category": {"kind": "multiple_choice", "guidance": "The high-value dataset category, if any."},
            "internal_note": {"never": True},
        })

Nothing here calls an AI service, saves anything or raises for a field the portal does not have.
"""

from __future__ import annotations

API_VERSION = 1

__all__ = ["API_VERSION", "describe_fields", "described"]

_KEYS = {"kind", "guidance", "max_length", "never"}
_KINDS = ("text", "long_text", "choice", "multiple_choice", "multiple_text", "period")
_described: dict[str, dict] = {}


def describe_fields(fields: dict) -> None:
    """Say how the AI should treat fields an extension owns, ``{field_name: properties}``. Properties, all optional:

    ``kind``        ``text``, ``long_text``, ``choice``, ``multiple_choice`` (a choice needs ``choices`` in the schema),
                    ``multiple_text`` or ``period`` (a repeating field with ``start`` and ``end`` date boxes);
                    for a field whose form snippet the assistant does not know.
    ``guidance``    what a good value is, for the AI (else the field's help text), at most 1000 characters.
    ``max_length``  the longest value the AI may suggest.
    ``never``       true: the AI never gets the field, whatever the portal turns on.

    A field's own ``ai_suggest`` mapping in the portal's schema goes before this. Unknown properties raise ValueError,
    so a mistake shows when the plugin loads."""
    for name, properties in (fields or {}).items():
        properties = dict(properties or {})
        unknown = set(properties) - _KEYS
        if unknown:
            raise ValueError("Unknown properties for %s: %s" % (name, ", ".join(sorted(unknown))))
        if properties.get("kind") not in (None, *_KINDS):
            raise ValueError("Unknown kind for %s: %s" % (name, properties["kind"]))
        _described[str(name)] = {**_described.get(str(name), {}), **properties}


def described() -> dict:
    """What extensions have said, ``{field_name: properties}`` (a copy)."""
    return {name: dict(properties) for name, properties in _described.items()}

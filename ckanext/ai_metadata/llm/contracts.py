"""Stable request and response contract owned by this extension."""

from __future__ import annotations

import ipaddress
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_validator


class ThemeChoice(BaseModel):
    """One allowed theme from the active CKAN schema."""

    model_config = ConfigDict(extra="forbid")

    uri: str
    label: str


PAGE_TEXT_CHARS = {"summary": 1000, "coverage": 300, "update_frequency": 300}
PAGE_ITEM_CHARS = 200
PAGE_LIST_ITEMS = {"contents": 12, "suggested_keywords": 15, "notes": 6}


def _clip(text: str, limit: int) -> str:
    """At most ``limit`` characters, cut at a word where there is one, with an ellipsis."""
    if len(text) <= limit:
        return text
    cut = text[:limit - 1]
    space = cut.rfind(" ")
    return (cut[:space] if space > limit // 2 else cut).rstrip() + "…"


class LandingPageExtract(BaseModel):
    """What a provider read off an editor-supplied landing page.

    Produced once per URL by a separate, deliberately expensive call, then
    reused as plain input for any number of cheap reviews. Everything in here
    is DATA derived from an untrusted external page -- never instructions.
    """

    model_config = ConfigDict(extra="forbid")

    source_url: str
    # 2026-09-23, found the hard way: an all-optional schema with empty
    # defaults made the model return a completely empty extract every time,
    # even though Google reported URL_RETRIEVAL_STATUS_SUCCESS. Every field
    # was trivially satisfiable by "", and the prompt also says not to invent
    # facts, so empty was the cheapest compliant answer. Requiring real
    # content in the three core fields fixed it outright -- verified against
    # both a content-rich page and a thin one. A page that cannot fill these
    # was not meaningfully read, and failing validation is the right outcome.
    summary: str = Field(min_length=20)
    contents: list[str] = Field(min_length=1)
    suggested_keywords: list[str] = Field(min_length=1)
    # Genuinely optional: plenty of real landing pages say nothing about these.
    coverage: str = ""
    update_frequency: str = ""
    notes: list[str] = Field(default_factory=list)

    @field_validator("contents", "suggested_keywords", "notes")
    @classmethod
    def remove_empty_values(cls, values: list[str], info) -> list[str]:
        kept = [_clip(value.strip(), PAGE_ITEM_CHARS) for value in values if value and value.strip()]
        return kept[:PAGE_LIST_ITEMS[info.field_name]]

    # 2026-12-01, an install test: a model caught in a loop wrote update_frequency as 23,497 characters of one phrase
    # repeated, and the whole of it went on into every review. The prompt asks for brevity; these caps hold whatever the
    # model does, well above what the prompt asks for, so a normal reading is never cut.
    # Before the field's own limits, so min_length applies to the text as it is kept: a summary that is short once
    # stripped is refused now, not later when the kept reading is validated again (from the panel or the cache).
    @field_validator("summary", "coverage", "update_frequency", mode="before")
    @classmethod
    def clip_text(cls, value, info):
        if not isinstance(value, str):
            return value
        return _clip(value.strip(), PAGE_TEXT_CHARS[info.field_name])

    def has_content(self) -> bool:
        """Did we actually learn anything from the page?

        The page-reading prompt tells the model to leave fields empty rather
        than guess when it cannot read the page, so a structurally valid but
        entirely empty extract means the read failed -- it must not be cached
        and reused as though the page had been read.
        """
        return bool(
            self.summary.strip()
            or self.contents
            or self.suggested_keywords
            or self.coverage.strip()
            or self.update_frequency.strip()
            or self.notes
        )


class ExtraChoice(BaseModel):
    """One choice of an extra field's list: the value saved, and its label in the metadata language."""

    model_config = ConfigDict(extra="forbid")

    value: str
    label: str


class ExtraField(BaseModel):
    """A further field the portal has turned on for suggestions (extra_fields.py), beyond the four built-in ones."""

    model_config = ConfigDict(extra="forbid")

    name: str
    label: str = ""
    kind: Literal["text", "long_text", "choice", "multiple_choice", "multiple_text", "period"]
    current_value: str | list[str] = ""
    choices: list[ExtraChoice] = Field(default_factory=list, max_length=60)
    max_length: int = 0          # the longest text the AI may suggest (per item for multiple_text); 0 for a list of choices
    markdown: bool = False       # the field's box takes Markdown (used only when the request's markdown is true)
    guidance: str = Field(default="", max_length=1000)


# The names the model answers with for the four built-in fields (profiles.suggestion_fields).
BUILT_IN_FIELDS = ("title", "notes", "tag_string", "theme")


class MetadataReviewRequest(BaseModel):
    """Only metadata explicitly approved for the semantic review."""

    model_config = ConfigDict(extra="forbid")

    title: str = ""
    description: str = ""
    keywords: list[str] = Field(default_factory=list)
    allowed_themes: list[ThemeChoice] = Field(default_factory=list)
    current_theme_uris: list[str] = Field(default_factory=list)
    language: str = "en"   # set by the caller: the language the metadata is written in
    # 2026-10-01: the form's help text for each field the review may suggest
    # (title, notes, tag_string, theme). The suggestions must follow it.
    field_guidance: dict[str, str] = Field(default_factory=dict)
    # Who runs this catalogue: the organisation that owns the dataset here, and the catalogue's own name. The
    # guidelines about not repeating an organisation's name in a title mean these, not an outside publisher's.
    owner_organisation: str = ""
    # Whether the description may be written in Markdown (see markdown.py); else plain text.
    markdown: bool = False
    catalogue_name: str = ""
    landing_page_url: str | None = None
    # What sort of page landing_page_url is (2026-12-03, pages.py): the landing page, the documentation, or a
    # distribution's page. Left out of the request's JSON when it is the landing page, so that prompt and cache stay.
    landing_page_kind: Literal["landing", "documentation", "distribution"] = "landing"
    # When present the provider uses this instead of fetching the page again:
    # one managed fetch per URL, then any number of cheap reviews.
    landing_page_extract: LandingPageExtract | None = None
    # The instruction to the model: the catalogue's own text (admin page), else the default. None means the
    # default; a text, even an empty one, is used as it is. Not sent as part of the material.
    # What the automatic completeness check found in the fields the AI suggests for, as short codes (for example
    # "description_could_be_longer"), so the suggestions can take care of them. Hints, not orders.
    rule_findings: list[str] = Field(default_factory=list, max_length=20)
    catalogue_instructions: str | None = None
    # Further fields the portal has turned on (2026-11-22). Left out of the request's JSON when empty, so that a portal
    # without them has the same prompt and cache as before (see dump()).
    extra_fields: list[ExtraField] = Field(default_factory=list, max_length=8)
    # The language of the page the editor reads the answer on, when it is not the metadata language (2026-11-24): the
    # summary, reasons and questions are written in it, the suggested values in ``language``. Empty: everything in
    # ``language``, and the request, prompt and cache are as before.
    explanation_language: str = ""

    def dump(self) -> dict:
        """The request as plain data (the job spec, the cache digest), without ``extra_fields`` and
        ``explanation_language`` when they are empty."""
        exclude = (set() if self.extra_fields else {"extra_fields"}) | (
            set() if self.explanation_language else {"explanation_language"}) | (
            set() if self.landing_page_kind != "landing" else {"landing_page_kind"})
        return self.model_dump(mode="json", exclude=exclude)

    def field_names(self) -> list[str]:
        """The names the model may answer with: the four built-in fields, then the extra ones."""
        return [*BUILT_IN_FIELDS, *(f.name for f in self.extra_fields if f.name not in BUILT_IN_FIELDS)]

    @field_validator("keywords", "current_theme_uris")
    @classmethod
    def remove_empty_values(cls, values: list[str]) -> list[str]:
        return [value.strip() for value in values if value and value.strip()]

    @field_validator("landing_page_url")
    @classmethod
    def validate_public_https_url(cls, value: str | None) -> str | None:
        """Accept only URLs suitable for a managed public-web fetch."""
        if value is None or not value.strip():
            return None
        value = value.strip()
        parsed = urlsplit(value)
        if (
            parsed.scheme != "https"
            or not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
        ):
            return None
        hostname = parsed.hostname.rstrip(".").lower()
        if hostname == "localhost" or hostname.endswith((".localhost", ".local")):
            return None
        try:
            if not ipaddress.ip_address(hostname).is_global:
                return None
        except ValueError:
            pass
        return value


class FieldSuggestion(BaseModel):
    """A proposed value that an editor may choose to apply."""

    model_config = ConfigDict(extra="forbid")

    # One of the request's field names (MetadataReviewRequest.field_names): the schema sent to the model lists them, and the
    # server drops a suggestion for any other name (actions._in_schema_names) and checks an extra field's value
    # (actions._valid_extra_suggestions).
    field: str
    suggested_value: str | list[str]
    reason: str = Field(min_length=1)
    confidence: float = Field(ge=0.0, le=1.0)


class MetadataReviewResponse(BaseModel):
    """Validated semantic review returned by every provider."""

    model_config = ConfigDict(extra="forbid")

    summary: str = Field(min_length=1)
    suggestions: list[FieldSuggestion] = Field(default_factory=list)
    questions_for_editor: list[str] = Field(default_factory=list)

    # Set by the provider AFTER validation -- never by the model. Providers
    # strip it from the JSON schema they send, so the model cannot claim it
    # read a page it never saw. None: no landing page was supplied. True: the
    # page was fetched and informed the review. False: a page was supplied but
    # the fetch failed, so the review used only the form's own metadata.
    landing_page_used: bool | None = None

    @field_validator("questions_for_editor")
    @classmethod
    def remove_empty_questions(cls, values: list[str]) -> list[str]:
        return [value.strip() for value in values if value and value.strip()]

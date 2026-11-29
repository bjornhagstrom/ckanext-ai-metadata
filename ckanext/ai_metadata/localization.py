"""Interface texts: English source, translated by CKAN when it can.

2026-10-01. The rule engine and the providers also run without a CKAN
request (unit tests, the CLI), so translation is looked up lazily and
falls back to the English text. Babel extracts every ``_("...")`` call;
see babel.cfg and ``i18n/``.
"""


def _(message: str) -> str:
    try:
        from ckan.plugins.toolkit import _ as translate

        return translate(message)
    except Exception:
        return message


def N_(message: str) -> str:
    """Marks a text for extraction (Babel's default keyword) without translating it now."""
    return message


def in_languages(message: str) -> dict:
    """A text per language, for a label the AI and the page may need in different languages: English, the page's language
    and the portal's main language (``pick_language`` then gives the AI the portal's, the page its own). Without a
    request, English only."""
    texts = {"en": message, ui_language(): _(message)}
    site = site_language()
    if site not in texts:
        try:
            from flask_babel import force_locale

            with force_locale(site):
                texts[site] = _(message)
        except Exception:   # no request, or no way to switch: the AI gets the English label
            pass
    return texts


def ungettext(singular: str, plural: str, count: int) -> str:
    """The singular or plural text for ``count``, translated when CKAN can."""
    try:
        from ckan.plugins.toolkit import ungettext as translate

        return translate(singular, plural, count)
    except Exception:
        return singular if count == 1 else plural


def ui_language() -> str:
    """The language the page is shown in, or "en" outside a request."""
    try:
        from ckan.plugins.toolkit import h

        return h.lang() or "en"
    except Exception:
        return "en"


def site_language() -> str:
    """The portal's main language (``ckan.locale_default``), or "en"."""
    try:
        from ckan.plugins.toolkit import config

        return str(config.get("ckan.locale_default") or "en")
    except Exception:
        return "en"


def pick_language(texts, *, page: bool = True, default: str = "") -> str:
    """One text from a ``{language: text}`` mapping: the page's language (when ``page``), then the portal's main language,
    then English, then the first non-empty one. ``sv_SE`` also matches ``sv``, and the other way round. Not a mapping: the value as text."""
    if not isinstance(texts, dict):
        return str(texts) if texts else default
    from ckanext.ai_metadata import language_codes

    wanted = ([ui_language()] if page else []) + [site_language(), "en"]
    filled = {key: value for key, value in texts.items() if value}
    for code in wanted:
        text = language_codes.lookup(filled, code)   # sv_SE finds sv, sv finds sv_SE (language_codes.py)
        if text:
            return str(text)
    return str(next(iter(filled.values()), default))


def language_name(code: str, in_language: str = "") -> str:
    """A language's name, e.g. "engelska" for "en" on a Swedish page.

    From Babel's locale data, so no language name is written by hand.
    Falls back to the code for a language Babel does not know.
    """
    try:
        from babel import Locale

        name = Locale.parse(code.replace("-", "_")).get_display_name(
            Locale.parse((in_language or ui_language()).replace("-", "_")))
    except Exception:
        return code
    return name or code

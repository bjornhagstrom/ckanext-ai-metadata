import os

import ckan.plugins as plugins
import ckan.plugins.toolkit as toolkit

from ckanext.ai_metadata import actions, admin_settings, auth, cli, jobs, markdown, model, views  # noqa: F401 (model registers the table)


from ckanext.ai_metadata import pages
from ckanext.ai_metadata.link_results import live_check_enabled, read_page_on_open_enabled


@toolkit.blanket.config_declarations
class AiMetadataPlugin(plugins.SingletonPlugin):
    """Metadata quality review (rule-based checks and AI suggestions), wired into CKAN.

    Needs no configuration of the metadata schema: it uses the schema file named by
    ``ckanext.ai_metadata.schema_file`` if set, else the schema ckanext-scheming
    has loaded, else CKAN's own fields (see ckanext.ai_metadata.profiles).
    """

    plugins.implements(plugins.IConfigurer)
    plugins.implements(plugins.IBlueprint)
    plugins.implements(plugins.IActions)
    plugins.implements(plugins.ITranslation)
    plugins.implements(plugins.ITemplateHelpers)
    plugins.implements(plugins.IAuthFunctions)
    plugins.implements(plugins.IClick)

    def get_commands(self):
        return cli.get_commands()

    def get_auth_functions(self):
        return {"ai_metadata_ai_settings": auth.ai_settings}

    # IConfigurer: the AI settings a sysadmin may change at runtime
    # (2026-10-03). Keys stay in the server's configuration; see admin_settings.
    def update_config_schema(self, schema):
        return admin_settings.update_config_schema(schema)

    def get_helpers(self):
        return {"ai_metadata_markdown_enabled": markdown_enabled,
                "ai_metadata_suggestion_fields": suggestion_fields,
                "ai_metadata_metadata_language": metadata_language,
                "ai_metadata_check_addresses": live_check_enabled,
                "ai_metadata_read_page_on_open": read_page_on_open_enabled,
                "ai_metadata_number": number, "ai_metadata_percent": percent,
                "ai_metadata_ai_settings_url": views.ai_settings_url,
                "ai_metadata_page_fields": pages.form_fields,
                "ai_metadata_distribution_pages": pages.distribution_pages}

    # ITranslation (2026-10-01). English is the source language of the
    # interface; the Swedish catalogues are compiled from i18n/sv and i18n/sv_SE. The AI's own
    # texts (prompts, suggestions) are not interface texts and are not here.
    def i18n_directory(self):
        return os.path.join(os.path.dirname(__file__), "i18n")

    def i18n_locales(self):
        directory = self.i18n_directory()
        return sorted(
            locale for locale in os.listdir(directory)
            if os.path.isfile(os.path.join(directory, locale, "LC_MESSAGES", self.i18n_domain() + ".mo")))

    def i18n_domain(self):
        return "ckanext-ai-metadata"

    def update_config(self, config):
        toolkit.add_template_directory(config, "templates")
        toolkit.add_resource("assets", "ai_metadata")
        from ckanext.ai_metadata import ai

        ai.declare_purposes()   # review and landing pages: each may get its own model on the AI settings page

    def get_blueprint(self):
        return views.blueprint

    def get_actions(self):
        return {
            "ai_metadata_review_dataset": actions.ai_metadata_review_dataset,
            "ai_metadata_ai_review_dataset": (
                actions.ai_metadata_ai_review_dataset
            ),
            "ai_metadata_read_landing_page": (
                actions.ai_metadata_read_landing_page
            ),
            "ai_metadata_job_start": jobs.ai_metadata_job_start,
            "ai_metadata_job_status": jobs.ai_metadata_job_status,
            "ai_metadata_status": actions.ai_metadata_status,
            "ai_metadata_render_markdown": actions.ai_metadata_render_markdown,
            "ai_metadata_catalogue_overview": actions.ai_metadata_catalogue_overview,
            "ai_metadata_ai_settings_reset": (
                actions.ai_metadata_ai_settings_reset
            ),
        }


def _locale():
    from babel import Locale

    try:
        return Locale.parse(toolkit.h.lang() or "en", sep="_")
    except Exception:
        return Locale("en")


def number(value):
    """A number written the way the page's language writes it."""
    from babel.numbers import format_decimal

    return format_decimal(value, locale=_locale())


def percent(part, whole):
    """A share as a percent, written the way the page's language writes it."""
    from babel.numbers import format_percent

    return format_percent((part / whole) if whole else 0, locale=_locale())


def suggestion_fields():
    """The fields the AI may suggest for, as the panel needs them (see profiles.suggestion_fields); [] when the profile
    cannot be read, and the panel then uses CKAN's own names."""
    from ckanext.ai_metadata import extra_fields
    from ckanext.ai_metadata.profiles import get_active_profile, suggestion_fields as fields

    try:
        profile = get_active_profile()
        return fields(profile) + extra_fields.for_panel(extra_fields.active(profile))
    except Exception:
        return []


def metadata_language():
    """The language the metadata is written in, for the panel: with ckanext-fluent it reads and writes that language's box."""
    from ckanext.ai_metadata.actions import _metadata_language

    try:
        return _metadata_language() or ""
    except Exception:
        return ""


def markdown_enabled():
    """Whether descriptions are Markdown here (the panel's preview and the AI's instruction)."""
    from ckanext.ai_metadata.profiles import get_active_profile

    try:
        return markdown.enabled(get_active_profile())
    except Exception:
        return False

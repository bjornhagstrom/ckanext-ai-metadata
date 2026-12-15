"""The setup check: the metadata check page, the status action and the doctor command."""

from unittest.mock import patch

import pytest
from ckan.plugins import toolkit
from ckan.tests import factories, helpers

from ckanext.ai_metadata import admin_settings, checks

P = admin_settings.PREFIX
# The connection's settings are ckanext-ai-connector's, under its own names.
N = "ckanext.ai_connector."

pytestmark = [
    pytest.mark.ckan_config("ckan.plugins", "ai_metadata ai_connector"),
    pytest.mark.usefixtures("with_plugins", "clean_db"),
]


@pytest.fixture
def ai_metadata_db(with_plugins, clean_db, migrate_db_for):
    migrate_db_for("ai_metadata")


def by_key(result):
    return {c["key"]: c for c in result}


@pytest.mark.usefixtures("ai_metadata_db")
def test_the_assistants_table_is_found_once_the_database_is_upgraded():
    assert by_key(checks.run_checks())["database"]["status"] == checks.OK


def test_a_missing_table_is_an_error_that_names_the_command():
    with patch("sqlalchemy.inspect") as inspect:
        inspect.return_value.has_table.return_value = False
        database = by_key(checks.run_checks())["database"]
    assert database["status"] == checks.ERROR
    assert "db upgrade -p ai_metadata" in database["fix"]


@pytest.mark.ckan_config(N + "model", "")
def test_without_an_ai_model_only_a_note_is_made_and_nothing_fails():
    found = by_key(checks.run_checks())
    assert found["ai_connector"]["status"] == checks.WARN and "No AI model" in found["ai_connector"]["detail"]


@pytest.mark.ckan_config(N + "model", "gemini/gemini-3.5-flash-lite")
@pytest.mark.ckan_config(N + "api_key_env", "GEMINI_API_KEY")
def test_a_missing_key_is_a_note_that_says_why(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    found = by_key(checks.run_checks())["ai_connector"]
    assert found["status"] == checks.WARN and "No API key" in found["detail"]


@pytest.mark.ckan_config(N + "model", "gemini/gemini-3.5-flash-lite")
@pytest.mark.ckan_config(N + "api_key_env", "GEMINI_API_KEY")
def test_a_key_that_is_found_is_never_shown(monkeypatch):
    secret = "a-secret-key-that-must-not-appear-anywhere"
    monkeypatch.setenv("GEMINI_API_KEY", secret)
    result = checks.run_checks()
    assert by_key(result)["ai_connector"]["status"] == checks.OK
    assert "gemini/gemini-3.5-flash-lite" in by_key(result)["ai_connector"]["detail"]
    assert secret not in repr(result)


def test_a_portal_without_a_schema_uses_ckans_own_fields_and_has_no_language_check():
    found = by_key(checks.run_checks())
    assert found["profile"]["status"] == checks.OK
    assert "ckan_core" in found["profile"]["detail"]
    assert found["landing_page"]["status"] == checks.OK   # CKAN's own form has the field (Source), and asks for it
    assert "languages" not in found   # translation is ckanext-ai-translation's, with its own checks


def test_the_status_action_is_for_sysadmins_only():
    sysadmin, editor = factories.Sysadmin(), factories.User()
    result = helpers.call_action("ai_metadata_status",
                                 context={"user": sysadmin["name"], "ignore_auth": False})
    assert {"ok", "checks"} <= set(result)
    with pytest.raises(toolkit.NotAuthorized):
        helpers.call_action("ai_metadata_status",
                            context={"user": editor["name"], "ignore_auth": False})


def _profile(**kw):
    from ckanext.ai_metadata.rules.profile import RuleProfile

    return RuleProfile(name="test", **kw)


def test_the_landing_page_check_says_what_is_missing_and_what_to_do():
    """The landing page is what the AI has most to go on: missing, hidden or optional gives a note with what to do."""
    with_url = {"title": "Title", "url": "Landing page"}
    assert checks._landing_page(None) == []
    missing = checks._landing_page(_profile(field_labels={"title": "Title"}), {"title"})[0]
    assert missing["status"] == checks.WARN and "no landing page field" in missing["detail"]
    assert "only the texts in the form" in missing["detail"]   # the default names documentation too, but there is none
    with_docs = checks._landing_page(_profile(field_labels={"title": "Title"}), {"title", "documentation"})[0]
    assert "the other fields named for pages" in with_docs["detail"]   # the documentation can still be read
    # A resource's url (its label is in field_labels too) is the file's address, not the dataset's landing page.
    only_resource = checks._landing_page(_profile(field_labels=with_url), {"title"})[0]
    assert only_resource["status"] == checks.WARN and "no landing page field" in only_resource["detail"]
    with patch.object(checks, "_form_level", return_value={"level": "optional", "hidden": False}):
        optional = checks._landing_page(_profile(field_labels=with_url, recommended_fields=("url",)), {"title", "url"})[0]
    assert optional["status"] == checks.WARN and "url: recommended" in optional["fix"]
    with patch.object(checks, "_form_level", return_value={"level": "recommended", "hidden": True}):
        assert "hidden" in checks._landing_page(_profile(field_labels=with_url, recommended_fields=("url",)), {"title", "url"})[0]["detail"]
    with patch.object(checks, "_form_level", return_value=None):
        assert checks._landing_page(_profile(field_labels=with_url, recommended_fields=("url",)), {"title", "url"})[0]["status"] == checks.OK
        not_asked = checks._landing_page(_profile(field_labels=with_url), {"title", "url"})[0]
    assert not_asked["status"] == checks.WARN and "field_level: recommended" in not_asked["fix"]
    with patch.object(checks, "_form_level", return_value={"level": "recommended", "hidden": False}):
        assert checks._landing_page(_profile(field_labels=with_url, recommended_fields=("url",)), {"title", "url"})[0]["status"] == checks.OK


def test_the_landing_page_field_is_looked_for_among_the_dataset_fields(monkeypatch):
    """With a schema whose resources have a url and whose datasets have none, the check says the field is missing."""
    from ckanext.ai_metadata import profiles

    monkeypatch.setattr(profiles, "active_schema", lambda: {
        "dataset_fields": [{"field_name": "title"}], "resource_fields": [{"field_name": "url", "label": "URL"}]})
    assert checks._dataset_field_names() == {"title"}
    profile = _profile(field_labels={"title": "Title", "url": "URL"})
    assert "no landing page field" in checks._landing_page(profile)[0]["detail"]

    def unreadable():
        raise OSError("the schema file cannot be read")

    monkeypatch.setattr(profiles, "active_schema", unreadable)
    assert checks._landing_page(profile) == []   # not "missing": the schema check says what is wrong


def test_the_pages_check_names_the_fields_the_ai_reads_and_a_named_field_the_schema_lacks(monkeypatch):
    from ckanext.ai_metadata import pages, profiles

    monkeypatch.setattr(profiles, "active_schema", lambda: {
        "dataset_fields": [{"field_name": "title"}, {"field_name": "url"}, {"field_name": "landing_page"}],
        "resource_fields": [{"field_name": "access_url"}]})
    profile = _profile(field_labels={"url": "Landing page", "landing_page": "Landningssida"})
    monkeypatch.delitem(toolkit.config, pages.SETTING, raising=False)
    found = checks._pages(profile)[0]
    assert found["status"] == checks.OK and "url" in found["detail"] and "documentation" not in found["detail"]
    monkeypatch.setitem(toolkit.config, pages.SETTING, "landing_page access_url")
    found = checks._pages(profile)[0]
    assert found["status"] == checks.OK and "(landing_page)" in found["detail"] and "(access_url)" in found["detail"]
    assert checks._landing_page(profile) == []   # url is not read here: nothing to say about its field
    monkeypatch.setitem(toolkit.config, pages.SETTING, "landing_page documentation")
    missing = checks._pages(profile)[0]
    assert missing["status"] == checks.WARN and "documentation" in missing["detail"]


def test_the_form_level_is_asked_with_the_schema_field_not_its_name(monkeypatch):
    """ckanext-requirement-levels' helper reads field.get(...): a bare name failed every time and was taken for no level."""
    seen = []
    monkeypatch.setattr("ckan.plugins.plugin_loaded", lambda name: name == "requirement_levels")
    monkeypatch.setattr(checks, "_requirement_levels_helper", lambda: lambda field: seen.append(field) or {"level": "optional", "hidden": False})
    monkeypatch.setattr(checks, "_schema_field", lambda name: {"field_name": name, "field_level": "optional"})
    assert checks._form_level("url") == {"level": "optional", "hidden": False}
    assert seen == [{"field_name": "url", "field_level": "optional"}]


def test_the_form_level_comes_from_the_helper_requirement_levels_registers(monkeypatch):
    """ckanext-requirement-levels registers requirement_levels_field; another name would fail quietly in _form_level."""
    from types import SimpleNamespace

    helper = object()
    monkeypatch.setattr(checks.toolkit, "h", SimpleNamespace(requirement_levels_field=helper))
    assert checks._requirement_levels_helper() is helper


@pytest.mark.usefixtures("ai_metadata_db")
def test_background_says_how_long_the_quietest_worker_has_been_silent(monkeypatch, app):
    from ckanext.ai_metadata import jobs, limits

    if limits.connection() is None:
        pytest.skip("no Redis")
    monkeypatch.setattr(jobs, "worker_silences", lambda queue_name=jobs.QUEUE: [5, 30])
    found = by_key(checks.run_checks())["background"]
    assert "2 workers listening." in found["detail"] and found["status"] == checks.OK
    assert "30 s ago" in found["detail"] and "more than 90 s" in found["detail"]
    monkeypatch.setattr(jobs, "worker_silences", lambda queue_name=jobs.QUEUE: [5])
    assert "1 worker listening." in by_key(checks.run_checks())["background"]["detail"]   # one worker, not "1 workers"
    with app.flask_app.test_request_context("/", environ_overrides={"CKAN_LANG": "sv"}):
        swedish = by_key(checks.run_checks())["background"]["detail"]
    assert "1 bakgrundsprocess lyssnar." in swedish   # translated, not left in English (2026-12-04)
    monkeypatch.setattr(jobs, "worker_silences", lambda queue_name=jobs.QUEUE: [5, 70])
    found = by_key(checks.run_checks())["background"]
    assert found["status"] == checks.WARN and "probably stopped" in found["detail"]   # it missed a beat
    monkeypatch.setattr(limits, "hits_today", lambda redis: {"busy": 1})
    found = by_key(checks.run_checks())["background"]   # the limits are not hidden by it
    assert "probably stopped" in found["detail"] and "Limits reached today" in found["detail"]

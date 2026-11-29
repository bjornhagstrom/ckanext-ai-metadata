"""The completeness check with ckanext-ai-translation's plugin on: it names the missing and out-of-date translations too
(Björn 2026-11-26). A module of its own, because a module's ckan_config mark (the plugin list) wins over a test's."""

import importlib.util

import pytest
from ckan.tests import factories, helpers

from ckanext.ai_metadata.tests.test_overview import TRANSLATION_SCHEMA, _translation_codes


def _installed(name):
    try:
        return importlib.util.find_spec(name) is not None
    except ImportError:
        return False


pytestmark = [
    pytest.mark.skipif(not _installed("ckanext.ai_translation"), reason="ckanext-ai-translation is not installed"),
    pytest.mark.ckan_config("ckan.plugins", "ai_metadata ai_connector ai_translation"),
    pytest.mark.ckan_config("ckan.locale_default", "en"),
    pytest.mark.usefixtures("with_plugins", "clean_db", "clean_index"),
]


def _review(user, **data):
    return helpers.call_action("ai_metadata_review_dataset",
                               context={"user": user["name"], "ignore_auth": False}, **data)


@pytest.fixture
def translating(monkeypatch):
    from ckanext.ai_translation import schema

    monkeypatch.setattr(schema, "active_profile", lambda: schema.build_profile(TRANSLATION_SCHEMA))


@pytest.mark.usefixtures("translating")
def test_the_review_names_a_missing_translation_for_a_saved_dataset_and_a_draft():
    editor = factories.User()
    org = factories.Organization(users=[{"name": editor["name"], "capacity": "editor"}])
    dataset = factories.Dataset(owner_org=org["id"], title="Badplatser")
    found = [f for f in _review(editor, id=dataset["id"])["findings"] if f["code"] == "translation_missing"]
    assert [(f["field"], f["label"]) for f in found] == [("title_translated", "Title in every language")]
    assert found[0]["message"] and found[0]["severity"]
    # The form's draft, as the panel sends it: the English box filled in, nothing missing.
    draft = {"id": dataset["id"], "name": dataset["name"], "owner_org": org["id"],
             "title_translated-sv": "Badplatser", "title_translated-en": "Bathing sites"}
    assert not _translation_codes(_review(editor, dataset=draft))
    # An empty English box in the draft: missing (the panel's path, not only the saved dataset's).
    found = _translation_codes(_review(editor, dataset=dict(draft, **{"title_translated-en": ""})))
    assert found == {"translation_missing"}


@pytest.mark.usefixtures("translating")
def test_the_draft_reaches_the_translation_check_with_the_line_breaks_a_browser_posts(monkeypatch):
    # A text area's value has LF; the saved texts and their checksums have CRLF, as a browser posted them. Sent as LF,
    # the check would call a translation out of date that is not (review 2026-11-26).
    from ckanext.ai_translation import form

    seen = []
    monkeypatch.setattr(form, "draft_findings", lambda draft, saved=None: seen.append(draft) or [])
    editor = factories.User()
    org = factories.Organization(users=[{"name": editor["name"], "capacity": "editor"}])
    dataset = factories.Dataset(owner_org=org["id"], title="Badplatser")
    draft = {"id": dataset["id"], "name": dataset["name"], "owner_org": org["id"],
             "notes_translated-sv": "Rad 1\nRad 2", "notes_translated-en": "Line 1\r\nLine 2",
             "tag_string": ["a", "b"]}
    _review(editor, dataset=draft)
    assert seen[0]["notes_translated-sv"] == "Rad 1\r\nRad 2"
    assert seen[0]["notes_translated-en"] == "Line 1\r\nLine 2"
    assert seen[0]["tag_string"] == ["a", "b"]


@pytest.mark.usefixtures("translating")
def test_someone_who_may_only_read_gets_no_translation_findings():
    org = factories.Organization()
    dataset = factories.Dataset(owner_org=org["id"], title="Badplatser")
    assert not _translation_codes(_review(factories.User(), id=dataset["id"]))


@pytest.mark.usefixtures("translating")
def test_a_failing_translation_check_never_stops_the_review(monkeypatch):
    from ckanext.ai_translation import form

    def broken(context, data_dict):
        raise RuntimeError("the other extension failed")

    monkeypatch.setattr(form, "draft_findings", lambda *args, **kwargs: broken(None, None))
    sysadmin = factories.Sysadmin()
    dataset = factories.Dataset(title="Badplatser")
    result = _review(sysadmin, id=dataset["id"])
    assert "findings" in result and not _translation_codes(result)

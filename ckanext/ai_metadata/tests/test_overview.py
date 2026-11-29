"""The overview of the whole catalogue: how common each finding of the rule check is (2026-10-29)."""

import pytest
from ckan.plugins import toolkit
from ckan.tests import factories, helpers

pytestmark = [
    pytest.mark.ckan_config("ckan.plugins", "ai_metadata ai_connector"),
    pytest.mark.usefixtures("with_plugins", "clean_db", "clean_index"),
]


def _call(user, **data):
    return helpers.call_action("ai_metadata_catalogue_overview",
                               context={"user": user["name"], "ignore_auth": False}, **data)


def test_findings_are_counted_per_rule_over_all_datasets_including_private_ones():
    org = factories.Organization()
    factories.Dataset(title="Utan licens", owner_org=org["id"], license_id="")
    factories.Dataset(title="Privat utan licens", owner_org=org["id"], private=True, license_id="")
    factories.Dataset(title="Med licens", owner_org=org["id"], license_id="cc-by")
    result = _call(factories.Sysadmin())
    assert result["datasets"] == 3
    license_missing = [f for f in result["findings"] if f["field"] == "license_id"]
    assert [f["count"] for f in license_missing] == [2]
    assert {d["title"] for d in license_missing[0]["datasets"]} == {"Utan licens", "Privat utan licens"}
    assert [f["count"] for f in result["findings"] if f["code"] == "no_resources"] == [3]   # run on the dataset, resources and all
    counts = [f["count"] for f in result["findings"]]
    assert counts == sorted(counts, reverse=True)
    assert len(_call(factories.Sysadmin(), limit=1)["findings"][0]["datasets"]) == 1


def test_only_a_sysadmin_may_see_it_and_the_page_shows_the_shares(app):
    with pytest.raises(toolkit.NotAuthorized):
        _call(factories.User())
    factories.Dataset(license_id="")
    sysadmin = factories.SysadminWithToken()
    page = app.get("/ckan-admin/ai-metadata/overview", headers={"Authorization": sysadmin["token"]}).body
    assert "Catalogue overview" in page and "100" in page
    user = factories.UserWithToken()
    app.get("/ckan-admin/ai-metadata/overview", headers={"Authorization": user["token"]}, status=403)


# --- ckanext-ai-translation (0.3.0): its findings are counted when its plugin is on, and nothing otherwise --------------

TRANSLATION_SCHEMA = {"dataset_fields": [
    {"field_name": "title", "form_snippet": None},
    {"field_name": "title_translated", "label": "Title in every language", "fluent_required_language": "sv"},
    {"field_name": "translation_hashes", "translation_targets": {"title_translated": "title_translated"},
     "source_language": "sv", "target_languages": {"en": "recommended"}},
]}


def _translation_codes(result):
    return {f["code"] for f in result["findings"]} & {"translation_missing", "translation_outdated"}


def test_without_ckanext_ai_translations_plugin_nothing_about_translations_is_added(monkeypatch):
    from ckanext.ai_metadata import translation_results

    factories.Dataset(title="Badplatser")
    assert not _translation_codes(_call(factories.Sysadmin()))

    class Api:   # installed, but its plugin is not on (or its API is too old): not asked
        API_VERSION = 1

        @staticmethod
        def findings(dataset):
            return [{"field": "title_translated", "label": "x", "severity": "info", "code": "translation_missing",
                     "message": "m", "source": "s"}]

    monkeypatch.setattr(translation_results, "api", Api)
    assert translation_results.findings({"title": "x"}) == []
    assert not _translation_codes(_call(factories.Sysadmin()))
    monkeypatch.setattr(translation_results.plugins, "plugin_loaded", lambda name: True)
    Api.API_VERSION = 0
    assert translation_results.findings({"title": "x"}) == []

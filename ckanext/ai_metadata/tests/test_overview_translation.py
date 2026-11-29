"""The catalogue overview with ckanext-ai-translation's plugin on: its translation findings are counted, and its source
language is the metadata language (0.3.0). Without the plugin, see test_overview.py. A module of its own, because a
module's ckan_config mark (the plugin list) wins over a test's."""

import importlib.util

import pytest
from ckan.tests import factories

from ckanext.ai_metadata.tests.test_overview import TRANSLATION_SCHEMA, _call, _translation_codes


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


def test_with_ckanext_ai_translation_its_findings_and_source_language_are_used(monkeypatch):
    from ckanext.ai_translation import schema

    from ckanext.ai_metadata import actions, translation_results

    monkeypatch.setattr(schema, "active_profile", lambda: schema.build_profile(TRANSLATION_SCHEMA))
    factories.Dataset(title="Badplatser")
    factories.Dataset(title="Cykelräknare")
    result = _call(factories.Sysadmin())
    missing = [f for f in result["findings"] if f["code"] == "translation_missing"]
    assert [(f["field"], f["label"], f["count"]) for f in missing] == [("title_translated", "Title in every language", 2)]
    assert translation_results.source_language() == "sv" and actions._metadata_language() == "sv"

    def broken(dataset):
        raise RuntimeError("the other extension failed")

    monkeypatch.setattr(translation_results.api, "findings", broken)
    assert not _translation_codes(_call(factories.Sysadmin()))   # its failure never stops the overview

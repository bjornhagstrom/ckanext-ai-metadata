"""Focused tests for the read-only semantic CKAN action."""

import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from ckanext.ai_metadata import actions
from ckanext.ai_metadata.llm import MetadataReviewResponse, ProviderError

import pytest

# Some of these reach CKAN's database (settings, users): in a fresh test database, as in CI, its tables exist only once a
# test has asked for them.
pytestmark = pytest.mark.usefixtures("clean_db")


PROFILE = SimpleNamespace(
    title_field="title",
    description_field="notes",
    keywords_field="tag_string",
    theme_field="theme",
    theme_allowed_values=frozenset({"theme:SOCI", "theme:ENVI"}),
)


class AIActionTests(unittest.TestCase):
    @patch("ckanext.ai_metadata.ai.assistant")
    @patch.object(actions, "get_active_profile", return_value=PROFILE)
    @patch.object(actions, "_authorized_dataset")
    def test_builds_minimal_request_and_returns_validated_response(
        self, authorized_dataset, _active_profile, from_config
    ):
        authorized_dataset.return_value = {
            "title": "Badplatser",
            "notes": "Kort beskrivning.",
            "tag_string": "badplats, friluftsliv",
            "theme": ["theme:ENVI"],
            "language": "sv",
            "url": "https://example.org/badplatser",
            "private": True,
            "resources": [{"url": "https://example.invalid/private.csv"}],
        }
        provider = Mock()
        provider.review.return_value = MetadataReviewResponse(
            summary="Beskrivningen behöver utvecklas."
        )
        from_config.return_value = provider

        result = actions.ai_metadata_ai_review_dataset({"user": "editor"}, {"dataset": {}})

        request = provider.review.call_args.args[0]
        self.assertEqual(request.title, "Badplatser")
        self.assertEqual(request.keywords, ["badplats", "friluftsliv"])
        self.assertEqual(request.current_theme_uris, ["theme:ENVI"])
        self.assertEqual(request.landing_page_url, "https://example.org/badplatser")
        self.assertFalse(hasattr(request, "resources"))
        self.assertEqual(result["summary"], "Beskrivningen behöver utvecklas.")

    @patch("ckanext.ai_metadata.ai.assistant")
    @patch.object(actions, "get_active_profile", return_value=PROFILE)
    @patch.object(actions, "_authorized_dataset", return_value={})
    def test_provider_error_becomes_safe_validation_error(
        self, _authorized_dataset, _active_profile, from_config
    ):
        provider = Mock()
        provider.review.side_effect = ProviderError("Säkert felmeddelande.")
        from_config.return_value = provider

        with self.assertRaises(actions.toolkit.ValidationError) as raised:
            actions.ai_metadata_ai_review_dataset({"user": "editor"}, {"dataset": {}})

        self.assertIn("Säkert felmeddelande", str(raised.exception))


if __name__ == "__main__":
    unittest.main()


class AiReviewAccessTests(unittest.TestCase):
    """Only editors and sysadmins may start the AI review (2026-09-27)."""

    @patch.object(actions.toolkit, "get_action")
    @patch.object(actions.toolkit, "check_access")
    def test_a_saved_dataset_needs_edit_rights(self, check_access, get_action):
        get_action.return_value = lambda context, data: {"id": "x"}
        actions._authorized_dataset({}, {"id": "x"}, require_edit=True)
        check_access.assert_called_once_with("package_update", {}, {"id": "x"})

    @patch.object(actions.toolkit, "get_action")
    @patch.object(actions.toolkit, "check_access")
    def test_the_rule_review_still_needs_only_read_rights(self, check_access, get_action):
        get_action.return_value = lambda context, data: {"id": "x"}
        actions._authorized_dataset({}, {"id": "x"})
        check_access.assert_called_once_with("package_show", {}, {"id": "x"})

    @patch.object(actions, "_authorized_dataset", side_effect=actions.toolkit.NotAuthorized)
    def test_the_ai_review_asks_for_edit_rights(self, authorized):
        with self.assertRaises(actions.toolkit.NotAuthorized):
            actions.ai_metadata_ai_review_dataset({"user": "editor"}, {"id": "x"})
        self.assertEqual(authorized.call_args.kwargs, {"require_edit": True})


class FluentFormTests(unittest.TestCase):
    """A ckanext-fluent form draft is reviewed in the main language."""

    @patch.object(actions.toolkit, "config", {"ckan.locale_default": "sv"})
    def test_main_language_becomes_the_plain_field(self):
        draft = {"title_translated-sv": "Badplatser", "title_translated-en": "Bathing sites",
                 "notes_translated-sv": "Text.", "tag_string": "badplats"}
        out = actions.normalize_fluent_form(draft)
        self.assertEqual(out["title"], "Badplatser")
        self.assertEqual(out["notes"], "Text.")
        self.assertEqual(out["tag_string"], "badplats")

    @patch.object(actions.toolkit, "config", {"ckan.locale_default": "sv"})
    def test_plain_fields_win_and_non_fluent_drafts_are_untouched(self):
        self.assertEqual(actions.normalize_fluent_form({"title": "A"}), {"title": "A"})
        out = actions.normalize_fluent_form({"title": "A", "title_translated-sv": "B"})
        self.assertEqual(out["title"], "A")


def test_keywords_the_dataset_already_has_are_not_suggested_again():
    from types import SimpleNamespace

    from ckanext.ai_metadata.actions import _without_existing_keywords

    profile = SimpleNamespace(keywords_field="tag_string")
    result = {"summary": "s", "suggestions": [
        {"field": "title", "suggested_value": "Ny titel", "reason": "r"},
        {"field": "tag_string", "suggested_value": ["Nyckelkodsområde", "kartlager", "kartlager"], "reason": "r"},
        {"field": "tag_string", "suggested_value": "geodata", "reason": "only repeats"}]}
    out = _without_existing_keywords(result, profile, ["geodata", "nyckelkodsområde"])
    assert [s["field"] for s in out["suggestions"]] == ["title", "tag_string"]
    assert out["suggestions"][1]["suggested_value"] == ["kartlager"]
    assert out["summary"] == "s"


def test_the_ai_is_told_whose_catalogue_it_is():
    from ckanext.ai_metadata.actions import _owner_organisation
    from ckanext.ai_metadata.llm import MetadataReviewRequest
    from ckanext.ai_metadata.llm.prompts import user_prompt

    assert _owner_organisation({"organization": {"title": "Externa datakällor"}}) == "Externa datakällor"
    assert _owner_organisation({}) == ""
    request = MetadataReviewRequest(title="Polisens händelser Malmö", owner_organisation="Externa datakällor",
                                    catalogue_name="Metadatakatalog")
    prompt = user_prompt(request)
    assert '"owner_organisation": "Externa datakällor"' in prompt
    assert '"catalogue_name": "Metadatakatalog"' in prompt


def test_the_baseline_keeps_another_publishers_name_and_the_place_the_data_is_about():
    from ckanext.ai_metadata.guidance import BASELINE_GUIDANCE

    title = BASELINE_GUIDANCE["title"]
    assert "owner_organisation" in title
    assert "Another organisation's name stays" in title
    assert "A place name stays when the data is about that place" in title
    assert "Never add a name or a place to a title that has none" in title
    keywords = " ".join(BASELINE_GUIDANCE["tag_string"].split())
    assert "a housing area" in keywords and "is a good keyword" in keywords   # what the data is about may be a keyword
    assert "whole area the catalogue itself covers" in keywords


def test_the_baseline_guidance_names_the_catalogues_own_organisation_and_leaves_others_alone():
    from types import SimpleNamespace

    from ckanext.ai_metadata.actions import _guidance_for_request
    from ckanext.ai_metadata.guidance import BASELINE_GUIDANCE

    profile = SimpleNamespace(title_field="title", description_field="notes", keywords_field="tag_string",
                              theme_field=None, field_guidance={
                                  "title": BASELINE_GUIDANCE["title"], "notes": "N.",
                                  "tag_string": BASELINE_GUIDANCE["tag_string"]})
    guidance = _guidance_for_request(profile, "Externa datakällor", "Metadatakatalog")
    assert '"Externa datakällor"' in guidance["title"] and '"Metadatakatalog"' in guidance["title"]
    assert "any other organisation" in guidance["title"]
    assert guidance["notes"] == "N."
    assert _guidance_for_request(profile, "", "")["title"] == BASELINE_GUIDANCE["title"]


def test_a_schemas_own_help_text_is_passed_on_unchanged():
    from types import SimpleNamespace

    from ckanext.ai_metadata.actions import _guidance_for_request

    profile = SimpleNamespace(title_field="title", description_field="notes", keywords_field="tag_string",
                              theme_field=None, field_guidance={"title": "Our own rule: no place names."})
    assert _guidance_for_request(profile, "Kommunen", "Katalogen")["title"] == "Our own rule: no place names."


class UnchangedSuggestionTests(unittest.TestCase):
    def test_a_title_or_description_equal_to_the_current_text_is_dropped(self):
        request = SimpleNamespace(title="Vägar", description="Malmö stads vägar.\nMed mera.")
        result = {"suggestions": [
            {"field": "title", "suggested_value": "Vägar"},
            {"field": "notes", "suggested_value": "Malmö stads  vägar. Med mera. "},
            {"field": "tag_string", "suggested_value": "väg"}]}
        kept = actions._without_unchanged_text(result, PROFILE, request)["suggestions"]
        self.assertEqual([s["field"] for s in kept], ["tag_string"])
        changed = {"suggestions": [{"field": "notes", "suggested_value": "Malmö stads vägar och gator."}]}
        self.assertEqual(len(actions._without_unchanged_text(changed, PROFILE, request)["suggestions"]), 1)


def test_the_review_adds_what_the_link_check_found_when_it_is_installed(monkeypatch):
    pytest.importorskip("ckanext.link_check")   # optional: its results are read through its own module
    from ckan import plugins
    from ckan.plugins import toolkit

    from ckanext.ai_metadata import link_results
    from ckanext.ai_metadata.rules.profile import RuleProfile

    profile = RuleProfile.from_scheming_dict("p", {"dataset_fields": [], "resource_fields": []})
    dataset = {"id": "d1", "url": "https://www.etsi.org/standards", "resources": [{"id": "r1", "url": "https://gone.example/f.csv"}]}
    results = [
        {"url": "https://www.etsi.org/standards", "field": "url", "resource_id": None, "state": "redirect",
         "final_url": "https://www.etsi.org/standards/", "message": ""},
        {"url": "https://gone.example/f.csv", "field": "url", "resource_id": "r1", "state": "broken", "final_url": None, "message": ""},
        {"url": "https://changed-since.example/", "field": "url", "resource_id": None, "state": "broken", "final_url": None, "message": ""},
    ]
    monkeypatch.setattr(plugins, "plugin_loaded", lambda name: name == "link_check")
    monkeypatch.setattr(link_results.toolkit, "get_action", lambda name: (lambda context, data: {"results": results}))
    codes = [f.code for f in link_results.findings_from_link_check(dataset, profile, {"user": "x"})]
    assert codes == ["link_forwards", "link_broken"]  # the one that is not in the dataset any more is left out
    monkeypatch.setattr(plugins, "plugin_loaded", lambda name: False)
    assert link_results.findings_from_link_check(dataset, profile, {"user": "x"}) == []
    assert link_results.findings_from_link_check({"url": "https://x"}, profile, {"user": "x"}) == []  # an unsaved draft


def test_addresses_the_editor_has_just_typed_are_checked_when_the_sysadmin_has_turned_it_on(monkeypatch):
    from ckan import plugins
    from ckan.plugins import toolkit

    from ckanext.ai_metadata import link_results
    from ckanext.ai_metadata.rules.profile import RuleProfile

    profile = RuleProfile.from_scheming_dict("p", {"dataset_fields": [], "resource_fields": []})
    answers = {
        "https://a.example/old": {"state": "redirect", "final_url": "https://a.example/old/", "suggestion": {"address": "https://a.example/old/", "kind": "slash"}},
        "https://b.example/page": {"state": "redirect", "final_url": "https://b.example/elsewhere", "suggestion": None},
        "https://c.example/gone": {"state": "broken", "final_url": None, "suggestion": None},
        "https://d.example/fine": {"state": "ok", "final_url": None, "suggestion": None},
    }

    def get_action(name):
        def call(context, data):
            if data["url"] == "https://e.example/limit":
                raise toolkit.ValidationError({"url": ["Too many"]})
            if data["url"] == "https://f.example/slip":
                raise RuntimeError("network slip")
            return answers[data["url"]]
        return call

    monkeypatch.setattr(plugins, "plugin_loaded", lambda name: name == "link_check")
    monkeypatch.setitem(toolkit.config, link_results.OPTION, "on")
    monkeypatch.setattr(link_results.toolkit, "get_action", get_action)
    found = link_results.live_findings(list(answers) + ["https://e.example/limit", "https://f.example/slip"], profile, {"user": "x"})
    # at most five addresses are checked; the one that is fine, the rate-limited one and the one that slipped say nothing
    assert [(a, f.code) for a, f in found] == [("https://a.example/old", "link_forwards_now"),
                                              ("https://b.example/page", "link_forwards_unclear"),
                                              ("https://c.example/gone", "link_broken_now")]
    monkeypatch.setitem(toolkit.config, link_results.OPTION, "off")
    assert link_results.live_findings(list(answers), profile, {"user": "x"}) == []
    monkeypatch.setitem(toolkit.config, link_results.OPTION, "on")
    monkeypatch.setattr(plugins, "plugin_loaded", lambda name: False)
    assert link_results.live_findings(list(answers), profile, {"user": "x"}) == []


def test_a_plain_http_address_that_also_answers_over_https_gets_the_https_address_as_its_suggestion(monkeypatch):
    from ckan import plugins
    from ckan.plugins import toolkit

    from ckanext.ai_metadata import link_results
    from ckanext.ai_metadata.rules.profile import RuleProfile

    profile = RuleProfile.from_scheming_dict("p", {"dataset_fields": [], "resource_fields": []})
    answers = {
        "http://a.example/page": {"state": "ok", "final_url": None, "suggestion": {"address": "https://a.example/page", "kind": "https"}},
        "http://b.example/page": {"state": "ok", "final_url": None, "suggestion": None},
        "http://c.example/old": {"state": "redirect", "final_url": "https://c.example/old/", "suggestion": {"address": "https://c.example/old/", "kind": "https"}},
    }
    monkeypatch.setattr(plugins, "plugin_loaded", lambda name: name == "link_check")
    monkeypatch.setitem(toolkit.config, link_results.OPTION, "on")
    monkeypatch.setattr(link_results.toolkit, "get_action", lambda name: lambda context, data: answers[data["url"]])
    found = link_results.live_findings(list(answers), profile, {"user": "x"})
    # the address with no https to offer says nothing here (the rule about http:// covers it)
    assert [(a, f.code, f.suggestion) for a, f in found] == [
        ("http://a.example/page", "link_use_https_now", "https://a.example/page"),
        ("http://c.example/old", "link_forwards_now", "https://c.example/old/")]


def test_the_setting_accepts_on_and_off_only():
    import pytest

    from ckan.plugins import toolkit

    from ckanext.ai_metadata import admin_settings

    assert admin_settings._on_off("") == "off" and admin_settings._on_off(" On ") == "on"
    with pytest.raises(toolkit.Invalid):
        admin_settings._on_off("maybe")


@pytest.mark.ckan_config("ckan.plugins", "ai_metadata ai_connector")
@pytest.mark.usefixtures("with_plugins")
def test_the_review_action_returns_the_live_findings_with_their_address(monkeypatch):
    from ckan.plugins import toolkit

    from ckanext.ai_metadata import actions, link_results
    from ckanext.ai_metadata.rules.engine import Finding

    sysadmin = {"user": "x", "ignore_auth": True}
    finding = Finding(field="", severity="warning", code="link_broken_now", message="m", source="s")
    monkeypatch.setattr(actions, "live_findings", lambda addresses, profile, context: [("https://x.example/", finding)])
    result = toolkit.get_action("ai_metadata_review_dataset")(
        dict(sysadmin), {"dataset": {"title": "t"}, "check_addresses": ["https://x.example/"]})
    assert [f for f in result["findings"] if f.get("address")] == [
        {"field": "", "label": "", "severity": "warning", "code": "link_broken_now", "message": "m", "source": "s",
         "address": "https://x.example/", "suggestion": ""}]


def test_a_schema_that_gives_a_role_to_a_field_of_its_own_gets_the_suggestions_there():
    """The model answers with the contract's names (notes, tag_string); the schema's fields are called otherwise. The
    suggestions come back under the schema's names, and what is checked for those fields is checked (2026-11-22: before,
    an unchanged description and keywords the dataset had were not caught, and the panel found no field)."""
    from ckanext.ai_metadata.llm import FieldSuggestion
    from ckanext.ai_metadata.profiles import build_profile

    profile = build_profile({"dataset_fields": [
        {"field_name": "title", "label": "Titel"},
        {"field_name": "beskrivning", "label": "Beskrivning", "help_text": "Skriv vad datan innehåller."},
        {"field_name": "nyckelord", "label": "Nyckelord"}],
        "ai_metadata": {"description_field": "beskrivning", "keywords_field": "nyckelord"}})
    dataset = {"title": "Badplatser", "beskrivning": "Kort text.", "nyckelord": "bad"}

    def suggestion(field, value):
        return FieldSuggestion(field=field, suggested_value=value, reason="r", confidence=0.5)

    provider = Mock()
    provider.review.return_value = MetadataReviewResponse(summary="s", suggestions=[
        suggestion("notes", "Kort  text."),                        # the same text: dropped
        suggestion("notes", "**Längre** text om badplatser."),     # plain text, Markdown being off
        suggestion("tag_string", ["bad", "strand"]),               # only the new keyword
        suggestion("theme", "x")])                                 # the schema has no theme: dropped
    with patch.object(actions, "get_active_profile", return_value=profile), \
            patch.object(actions, "_authorized_dataset", return_value=dataset), \
            patch("ckanext.ai_metadata.ai.assistant", return_value=provider):
        result = actions.ai_metadata_ai_review_dataset({"user": "editor"}, {"dataset": {}})

    request = provider.review.call_args.args[0]
    assert (request.description, request.keywords) == ("Kort text.", ["bad"])
    assert request.field_guidance["notes"] == "Skriv vad datan innehåller."
    assert any(item.endswith("(notes)") for item in request.rule_findings)
    assert [(s["field"], s["suggested_value"]) for s in result["suggestions"]] == [
        ("beskrivning", "Längre text om badplatser."), ("nyckelord", ["strand"])]


def test_the_fields_the_ai_suggests_for_follow_the_schema():
    from ckanext.ai_metadata.profiles import build_profile, suggestion_fields

    profile = build_profile({"dataset_fields": [
        {"field_name": "title", "label": {"en": "Title", "sv": "Titel"}},
        {"field_name": "notes", "label": "Description"},
        {"field_name": "tag_string", "label": "Tags"}]})
    fields = suggestion_fields(profile)
    assert [(f["name"], f["key"], f["kind"]) for f in fields] == [
        ("title", "title", "text"), ("notes", "notes", "long_text"), ("tag_string", "tag_string", "keywords")]
    assert "label" not in fields[0]   # the panel's own translated texts name the four


def test_a_further_field_turned_on_goes_to_the_ai_and_its_suggestions_are_checked(monkeypatch):
    """frequency, turned on in the schema: the AI gets it with its choices, and a suggestion outside the choices, of the
    wrong shape, unchanged or for a field not turned on is dropped; the review stands."""
    from ckanext.ai_metadata import extra_fields, profiles
    from ckanext.ai_metadata.llm import FieldSuggestion
    from ckanext.ai_metadata.profiles import build_profile

    schema = {"dataset_fields": [
        {"field_name": "title"}, {"field_name": "notes"},
        {"field_name": "frequency", "label": "Frequency", "preset": "select", "ai_suggest": True,
         "help_text": "How often the data is updated.",
         "choices": [{"value": "http://x/DAILY", "label": "Daily"}, {"value": "http://x/MONTHLY", "label": "Monthly"}]},
        {"field_name": "provenance", "form_snippet": "markdown.html", "ai_suggest": {"max_length": 40}},
        {"field_name": "owner_note"}]}
    profile = build_profile(schema)
    monkeypatch.setattr(profiles, "active_schema", lambda: schema)
    monkeypatch.setattr(extra_fields, "turned_on", lambda s, configured=None: extra_fields.schema_marked(s))
    monkeypatch.setattr(extra_fields, "blocked_patterns", lambda configured=None: [])

    def suggestion(field, value):
        return FieldSuggestion(field=field, suggested_value=value, reason="r", confidence=0.5)

    provider = Mock()
    provider.review.return_value = MetadataReviewResponse(summary="s", suggestions=[
        suggestion("frequency", "http://x/WEEKLY"),          # not a choice: dropped
        suggestion("frequency", ["http://x/DAILY", "http://x/MONTHLY"]),   # two for one choice: dropped
        suggestion("frequency", "http://x/MONTHLY"),         # kept
        suggestion("provenance", "<b>Från</b> **kommunens** mätare."),     # HTML and Markdown away
        suggestion("provenance", "x" * 41),                   # too long: dropped
        suggestion("owner_note", "Not turned on")])           # dropped
    dataset = {"title": "Badplatser", "notes": "Text.", "frequency": "http://x/DAILY"}
    with patch.object(actions, "get_active_profile", return_value=profile), \
            patch.object(actions, "_authorized_dataset", return_value=dataset), \
            patch("ckanext.ai_metadata.ai.assistant", return_value=provider):
        spec = actions.prepare_review({"user": "editor"}, {"dataset": {}})
        result = actions.execute_review(spec)

    sent = spec["request"]["extra_fields"]
    assert [(f["name"], f["kind"], f["current_value"]) for f in sent] == [
        ("frequency", "choice", "http://x/DAILY"), ("provenance", "long_text", "")]
    assert sent[0]["choices"][1] == {"value": "http://x/MONTHLY", "label": "Monthly"}
    assert sent[0]["guidance"] == "How often the data is updated."
    assert [(s["field"], s["suggested_value"]) for s in result["suggestions"]] == [
        ("frequency", "http://x/MONTHLY"), ("provenance", "Från kommunens mätare.")]


def test_without_further_fields_the_job_spec_has_no_extra_fields_key():
    """So the cache digest of a prepared review is the same as before further fields existed."""
    from ckanext.ai_metadata.profiles import build_profile

    profile = build_profile({"dataset_fields": [{"field_name": "title"}, {"field_name": "notes"}]})
    with patch.object(actions, "get_active_profile", return_value=profile), \
            patch.object(actions, "_authorized_dataset", return_value={"title": "Badplatser"}), \
            patch.object(actions.extra_fields, "active", return_value=actions.extra_fields.Selection()):
        spec = actions.prepare_review({"user": "editor"}, {"dataset": {}})
    assert "extra_fields" not in spec["request"]


def test_an_extra_value_is_checked_by_the_field_s_kind():
    from ckanext.ai_metadata.llm.contracts import ExtraField

    languages = ExtraField(name="languages", kind="multiple_choice", current_value=["sv"],
                           choices=[{"value": "sv", "label": "Svenska"}, {"value": "en", "label": "Engelska"}])
    assert actions._extra_value(languages, ["en", "xx", "sv"], False) == (["en", "sv"], "")
    assert actions._extra_value(languages, "en", False) == (["en"], "")
    assert actions._extra_value(languages, ["sv"], False) == (None, "unchanged")
    note = ExtraField(name="note", kind="long_text", current_value="Samma text.", markdown=True)
    assert actions._extra_value(note, "Samma  text.", True) == (None, "unchanged")
    assert actions._extra_value(note, "Värden < 0,5 blir 0, värden > 100 blir 100.", False)[0] == \
        "Värden < 0,5 blir 0, värden > 100 blir 100."
    assert actions._extra_value(note, "<p>Text med **fetstil**.</p>", True)[0] == "Text med **fetstil**."
    assert actions._extra_value(note, "<p>Text med **fetstil**.</p>", False)[0] == "Text med fetstil."


def test_a_list_of_texts_and_a_period_are_checked_as_a_whole():
    from ckanext.ai_metadata.llm.contracts import ExtraField

    conforms = ExtraField(name="conforms_to", kind="multiple_text", current_value=["INSPIRE"], max_length=300)
    assert actions._extra_value(conforms, ["INSPIRE", " ISO 19115, del 1 ", "<b>INSPIRE</b>", ""], False) == (
        ["INSPIRE", "ISO 19115, del 1"], "")
    assert actions._extra_value(conforms, ["INSPIRE"], False) == (None, "unchanged")
    assert actions._extra_value(conforms, ["x"] + ["y%d" % i for i in range(20)], False) == (None, "too many items")
    assert actions._extra_value(conforms, ["x" * 301], False) == (None, "too long")

    period = ExtraField(name="temporal_coverage", kind="period", current_value=["2020-01-01", ""])
    assert actions._extra_value(period, ["2019-01-01", "2019-12-31"], False) == (["2019-01-01", "2019-12-31"], "")
    assert actions._extra_value(period, ["2021-01-01", ""], False) == (["2021-01-01", ""], "")   # an open end
    assert actions._extra_value(period, ["2020-01-01", ""], False) == (None, "unchanged")
    assert actions._extra_value(period, ["2019", "2020"], False) == (None, "not a date")
    assert actions._extra_value(period, ["2019-02-30", ""], False) == (None, "not a date")
    assert actions._extra_value(period, ["2020-01-01", "2019-01-01"], False) == (None, "start after end")
    assert actions._extra_value(period, ["", ""], False) == (None, "empty")
    assert actions._extra_value(period, "2019-01-01", False) == (None, "not a period")


def test_a_field_turned_off_while_the_job_waited_is_not_sent(monkeypatch):
    """Review 2026-11-23: a queued job keeps its request; the worker sends only what is still turned on."""
    from ckanext.ai_metadata import extra_fields
    from ckanext.ai_metadata.llm.contracts import MetadataReviewRequest

    request = MetadataReviewRequest(title="Badplatser", language="sv", extra_fields=[
        {"name": "provenance", "kind": "long_text", "current_value": "MARKER-123"},
        {"name": "frequency", "kind": "choice", "choices": [{"value": "d", "label": "Daily"}]}])
    picked = extra_fields.Selection(fields=(extra_fields.Candidate("frequency", "Frequency", kind="choice"),))
    monkeypatch.setattr(extra_fields, "active", lambda profile=None: picked)
    kept = actions._still_turned_on(request, profile=None)
    assert [f.name for f in kept.extra_fields] == ["frequency"]
    assert "MARKER-123" not in kept.model_dump_json()
    assert actions._still_turned_on(MetadataReviewRequest(title="T", language="sv"), None).extra_fields == []


def test_the_answer_s_shape_is_forgiven_where_the_meaning_is_clear():
    """A list of one for one choice, one value for several, one text for a list: taken; the value is still checked."""
    from ckanext.ai_metadata.llm.contracts import ExtraField

    one = ExtraField(name="f", kind="choice", choices=[{"value": "d", "label": "D"}])
    many = ExtraField(name="m", kind="multiple_choice", choices=[{"value": "d", "label": "D"}])
    texts = ExtraField(name="t", kind="multiple_text", max_length=300)
    assert actions._extra_value(one, ["d"], False) == ("d", "")
    assert actions._extra_value(one, ["x"], False) == (None, "outside the choices")
    assert actions._extra_value(many, "d", False) == (["d"], "")
    assert actions._extra_value(texts, "ISO", False) == (["ISO"], "")
    period = ExtraField(name="p", kind="period")
    assert actions._extra_value(period, ["2025-02-29", ""], False) == (None, "not a date")


def test_a_queued_review_sends_neither_a_field_turned_off_meanwhile_nor_its_rule_finding(monkeypatch):
    """The review of the fixes (2026-11-23): execute_review itself drops it, not only the helper."""
    from ckanext.ai_metadata import extra_fields, profiles
    from ckanext.ai_metadata.profiles import build_profile

    schema = {"dataset_fields": [
        {"field_name": "title"}, {"field_name": "notes"},
        {"field_name": "provenance", "form_snippet": "markdown.html", "ai_suggest": True}],
        "ai_metadata": {"recommended_fields": ["provenance"]}}
    profile = build_profile(schema)
    monkeypatch.setattr(profiles, "active_schema", lambda: schema)
    monkeypatch.setattr(extra_fields, "blocked_patterns", lambda configured=None: [])
    monkeypatch.setattr(extra_fields, "turned_on", lambda s, configured=None: ["provenance"])
    provider = Mock()
    provider.review.return_value = MetadataReviewResponse(summary="s", suggestions=[])
    dataset = {"title": "Badplatser", "notes": "Text."}
    with patch.object(actions, "get_active_profile", return_value=profile), \
            patch.object(actions, "_authorized_dataset", return_value=dataset), \
            patch("ckanext.ai_metadata.ai.assistant", return_value=provider):
        spec = actions.prepare_review({"user": "editor"}, {"dataset": {}})
        assert [f["name"] for f in spec["request"]["extra_fields"]] == ["provenance"]
        monkeypatch.setattr(extra_fields, "turned_on", lambda s, configured=None: [])   # turned off while queued
        actions.execute_review(spec)
    sent = provider.review.call_args[0][0]
    assert sent.extra_fields == []
    assert not any("(provenance)" in finding for finding in sent.rule_findings)


def test_the_job_spec_carries_the_page_s_language_for_the_reasons():
    from ckanext.ai_metadata.profiles import build_profile

    profile = build_profile({"dataset_fields": [{"field_name": "title"}, {"field_name": "notes"}]})
    with patch.object(actions, "get_active_profile", return_value=profile), \
            patch.object(actions, "_authorized_dataset", return_value={"title": "Badplatser"}), \
            patch.object(actions.extra_fields, "active", return_value=actions.extra_fields.Selection()), \
            patch.object(actions, "_explanation_language", return_value="fi"):
        spec = actions.prepare_review({"user": "editor"}, {"dataset": {}})
    assert spec["request"]["explanation_language"] == "fi"


def test_a_theme_suggestion_is_one_theme_for_a_plain_select_and_none_when_it_is_chosen_already():
    # A browser test 2026-11-24: "Environment, Health" set a plain select to Health, and came back every time.
    from types import SimpleNamespace

    env, heal = "http://x/ENVI", "http://x/HEAL"
    single = SimpleNamespace(theme_field="theme", theme_multiple=False, theme_allowed_values={env, heal})
    several = SimpleNamespace(theme_field="theme", theme_multiple=True, theme_allowed_values={env, heal})
    result = {"suggestions": [{"field": "theme", "suggested_value": [heal, env]}]}
    assert actions._theme_as_the_field_takes_it(result, single, [])["suggestions"][0]["suggested_value"] == heal
    assert actions._theme_as_the_field_takes_it(result, single, [env])["suggestions"] == []
    assert actions._theme_as_the_field_takes_it(result, several, [env])["suggestions"][0]["suggested_value"] == [heal, env]
    assert actions._theme_as_the_field_takes_it(result, several, [env, heal])["suggestions"] == []


def test_a_theme_field_without_choices_gets_no_theme_suggestion_and_no_theme_guideline():
    # ckanext-dcat's dcat_ap_full has theme as free text. The prompt said "do not suggest a theme" while the guideline
    # said "choose one or two themes", and a theme the model gave anyway went into the field as text (a review 2026-12-11).
    from ckanext.ai_metadata.profiles import build_profile

    profile = build_profile({"dataset_fields": [{"field_name": "title"}, {"field_name": "notes"},
                                                {"field_name": "theme", "preset": "multiple_text"}]})
    assert profile.theme_field == "theme" and not profile.theme_allowed_values
    assert "theme" in profile.field_guidance   # the baseline is there,
    assert "theme" not in actions._guidance_for_request(profile, "", "")   # but the AI does not get it
    result = {"suggestions": [{"field": "theme", "suggested_value": ["http://publications.europa.eu/resource/authority/data-theme/ENVI"]},
                              {"field": "title", "suggested_value": "Buller"}]}
    assert [s["field"] for s in actions._theme_as_the_field_takes_it(result, profile, [])["suggestions"]] == ["title"]
    with_choices = build_profile({"dataset_fields": [{"field_name": "title"}, {"field_name": "theme", "preset": "select",
                                                     "choices": [{"value": "http://x/ENVI"}]}]})
    assert "theme" in actions._guidance_for_request(with_choices, "", "")
    recommended = build_profile({"dataset_fields": [{"field_name": "title"}, {"field_name": "notes"}, {
        "field_name": "theme", "preset": "multiple_text", "field_level": "recommended"}]})
    assert not [c for c in actions._rule_findings_for_ai({"title": "Buller", "notes": "x"}, recommended) if "(theme)" in c]


def test_a_suggested_keyword_holds_only_what_ckan_can_save():
    from types import SimpleNamespace

    result = {"suggestions": [{"field": "tag_string", "suggested_value": ["children's travel", "air"]}]}
    kept = actions._without_existing_keywords(result, SimpleNamespace(keywords_field="tag_string"), ["Air"])
    assert kept["suggestions"][0]["suggested_value"] == ["children s travel"]


def test_the_profile_knows_a_theme_field_of_one_theme_and_a_label_is_no_theme():
    from ckanext.ai_metadata.rules.profile import RuleProfile

    def profile(**theme):
        return RuleProfile.from_scheming_dict("p", {"dataset_fields": [dict(
            field_name="theme", choices=[{"value": "http://x/ENVI"}, {"value": "http://x/HEAL"}], **theme)],
            "resource_fields": []}, theme_field="theme")

    assert not profile(preset="select").theme_multiple and not profile(preset="radio").theme_multiple
    assert profile(preset="multiple_select").theme_multiple
    single = profile(preset="select")
    result = {"suggestions": [{"field": "theme", "suggested_value": ["Environment", "http://x/ENVI"]}]}
    assert actions._theme_as_the_field_takes_it(result, single, [])["suggestions"][0]["suggested_value"] == \
        "http://x/ENVI"


@pytest.mark.parametrize("dataset", ['{"title": "Badplatser"}', ["Badplatser"], 3])
def test_a_dataset_that_is_not_an_object_is_refused_not_a_crash(dataset):
    with pytest.raises(actions.toolkit.ValidationError) as raised:
        actions._authorized_dataset({"user": "someone"}, {"dataset": dataset})
    assert "dataset" in raised.value.error_dict

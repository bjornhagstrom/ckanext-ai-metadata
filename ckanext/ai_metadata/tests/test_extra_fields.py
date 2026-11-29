"""More fields for the AI (extra_fields.py, api.py): what is possible, what is on, and the limits. No CKAN needed."""

import pytest

from ckanext.ai_metadata import api, extra_fields
from ckanext.ai_metadata.profiles import build_profile

FREQUENCY = {"field_name": "frequency", "label": {"en": "Frequency", "sv": "Uppdateringsfrekvens"}, "preset": "select",
             "help_text": "How often the data is <b>updated</b>.",
             "choices": [{"value": "http://x/DAILY", "label": {"en": "Daily", "sv": "Dagligen"}},
                         {"value": "http://x/MONTHLY", "label": "Monthly"}]}


def schema(*fields, **block):
    return {"dataset_fields": [{"field_name": "title"}, {"field_name": "notes"}, {"field_name": "tag_string"},
                               {"field_name": "name", "preset": "dataset_slug"}, *fields],
            **({"ai_metadata": block} if block else {})}


@pytest.fixture(autouse=True)
def no_descriptions():
    api._described.clear()
    yield
    api._described.clear()


def kinds(s):
    return {c.name: (c.kind, c.reason) for c in extra_fields.candidates(s, build_profile(s))}


def test_the_kind_follows_the_schema():
    s = schema(FREQUENCY,
               {"field_name": "provenance", "form_snippet": "markdown.html"},
               {"field_name": "owner_note"},
               {"field_name": "languages", "preset": "multiple_select", "choices": [{"value": "sv"}]},
               {"field_name": "issued", "preset": "date"},
               {"field_name": "contact", "preset": "select", "choices_helper": "people"},
               {"field_name": "conforms_to", "preset": "multiple_text"},
               {"field_name": "coverage", "repeating_subfields": [{"field_name": "start"}]},
               {"field_name": "provenance_translated", "preset": "fluent_markdown"},
               {"field_name": "license_id", "form_snippet": "license.html"},
               {"field_name": "hidden", "form_snippet": None},
               {"field_name": "empty_list", "preset": "select"})
    assert kinds(s) == {
        "frequency": ("choice", ""), "provenance": ("long_text", ""), "owner_note": ("text", ""),
        "languages": ("multiple_choice", ""), "issued": ("", "date"), "contact": ("", "choices_helper"),
        "conforms_to": ("multiple_text", ""), "coverage": ("", "repeating"),
        "provenance_translated": ("long_text", ""),
        "license_id": ("", "licence"), "hidden": ("", "hidden"), "empty_list": ("", "no_choices")}


def test_the_roles_and_the_dataset_s_own_fields_are_not_candidates():
    names = set(kinds(schema(FREQUENCY)))
    assert names == {"frequency"}


def test_nothing_is_on_until_the_portal_says_so():
    s = schema(FREQUENCY)
    assert extra_fields.select(s, build_profile(s), configured="", blocked="").fields == ()


def test_the_schema_s_mark_turns_a_field_on_and_the_setting_goes_before_it():
    s = schema(dict(FREQUENCY, ai_suggest=True), {"field_name": "owner_note"})
    profile = build_profile(s)
    assert [f.name for f in extra_fields.select(s, profile, configured="", blocked="").fields] == ["frequency"]
    assert [f.name for f in extra_fields.select(s, profile, configured="owner_note", blocked="").fields] == ["owner_note"]
    assert extra_fields.select(s, profile, configured="none", blocked="").fields == ()


def test_a_field_turned_on_that_cannot_be_used_is_left_out_with_the_reason():
    s = schema(FREQUENCY, {"field_name": "issued", "preset": "date"})
    picked = extra_fields.select(s, build_profile(s), configured="issued nothing notes frequency", blocked="")
    assert [f.name for f in picked.fields] == ["frequency"]
    assert dict(picked.skipped) == {"issued": "date", "nothing": "missing", "notes": "role"}


def test_a_field_whose_name_suggests_sensitive_data_can_be_turned_on_and_is_pointed_out():
    s = schema({"field_name": "personal_data", "preset": "select", "choices": [{"value": "yes"}, {"value": "no"}]})
    picked = extra_fields.select(s, build_profile(s), configured="personal_data", blocked="")
    assert [f.name for f in picked.fields] == ["personal_data"]
    assert picked.sensitive == ("personal_data",)


def test_the_portal_may_block_fields_by_name_or_pattern():
    s = schema(FREQUENCY, {"field_name": "personal_data"})
    picked = extra_fields.select(s, build_profile(s), configured="frequency personal_data", blocked="*personal*")
    assert [f.name for f in picked.fields] == ["frequency"]
    assert dict(picked.skipped) == {"personal_data": "blocked"}


def test_an_extension_can_describe_a_field_or_keep_it_from_the_ai_but_never_turn_it_on():
    s = schema({"field_name": "category", "form_snippet": "own_list.html",
                "choices": [{"value": "a"}, {"value": "b"}]}, {"field_name": "secret_note"})
    api.describe_fields({"category": {"kind": "multiple_choice", "guidance": "The category."},
                         "secret_note": {"never": True}})
    profile = build_profile(s)
    assert extra_fields.select(s, profile, configured="", blocked="").fields == ()
    picked = extra_fields.select(s, profile, configured="category secret_note", blocked="")
    assert [(f.name, f.kind, f.guidance) for f in picked.fields] == [("category", "multiple_choice", "The category.")]
    assert dict(picked.skipped) == {"secret_note": "never"}
    with pytest.raises(ValueError):
        api.describe_fields({"x": {"enabled": True}})


def test_the_schema_s_own_mapping_goes_before_what_an_extension_says():
    s = schema({"field_name": "map_note", "form_snippet": "map.html",
                "ai_suggest": {"kind": "long_text", "max_length": 800, "guidance": "Where the data is from."}})
    api.describe_fields({"map_note": {"guidance": "Ignored."}})
    (field,) = extra_fields.select(s, build_profile(s), configured="", blocked="").fields
    assert (field.kind, field.max_length, field.guidance) == ("long_text", 800, "Where the data is from.")


def test_the_limits():
    many = [{"field_name": "f%d" % i} for i in range(10)]
    s = schema(*many)
    picked = extra_fields.select(s, build_profile(s), configured=" ".join("f%d" % i for i in range(10)), blocked="")
    assert len(picked.fields) == extra_fields.MAX_FIELDS
    assert dict(picked.skipped) == {"f8": "too_many", "f9": "too_many"}
    big = {"field_name": "big", "preset": "select", "choices": [{"value": str(i)} for i in range(61)]}
    s = schema(big)
    assert dict(extra_fields.select(s, build_profile(s), configured="big", blocked="").skipped) == {"big": "too_many_choices"}


def test_what_the_ai_gets_is_in_the_portal_s_language_without_html(monkeypatch):
    from ckanext.ai_metadata import localization

    monkeypatch.setattr(localization, "site_language", lambda: "sv")
    s = schema(dict(FREQUENCY, ai_suggest=True))
    picked = extra_fields.select(s, build_profile(s), configured="", blocked="")
    (sent,) = extra_fields.for_request(picked, {"frequency": "http://x/MONTHLY"})
    assert sent == {"name": "frequency", "label": "Uppdateringsfrekvens", "kind": "choice",
                    "current_value": "http://x/MONTHLY", "max_length": 0, "markdown": False,
                    "choices": [{"value": "http://x/DAILY", "label": "Dagligen"},
                                {"value": "http://x/MONTHLY", "label": "Monthly"}],
                    "guidance": "How often the data is updated."}


def test_the_setting_is_names_or_none():
    assert extra_fields.valid_setting("frequency, provenance") == "frequency provenance"
    assert extra_fields.valid_setting("") == ""
    assert extra_fields.valid_setting("NONE") == "none"
    with pytest.raises(ValueError):
        extra_fields.valid_setting("frequency <script>")


def test_a_field_named_like_a_built_in_one_or_the_dataset_s_own_cannot_take_its_place():
    s = schema({"field_name": "beskrivning", "form_snippet": "markdown.html"}, {"field_name": "url"},
               description_field="beskrivning")
    s["dataset_fields"] = [f for f in s["dataset_fields"] if f["field_name"] != "notes"] + [{"field_name": "notes"}]
    picked = extra_fields.select(s, build_profile(s), configured="notes url", blocked="")
    assert picked.fields == () and dict(picked.skipped) == {"notes": "role", "url": "role"}


def test_the_licence_field_is_pointed_out_whatever_it_is_called():
    s = schema({"field_name": "villkor", "preset": "select", "choices": [{"value": "cc0"}]}, license_field="villkor")
    assert extra_fields.select(s, build_profile(s), configured="villkor", blocked="").sensitive == ("villkor",)


def test_a_wide_one_line_box_is_a_short_text():
    assert kinds(schema({"field_name": "subtitle", "form_snippet": "large_text.html"}))["subtitle"] == ("text", "")


def test_fields_in_several_languages_lists_of_texts_and_periods():
    s = schema({"field_name": "provenance_translated", "preset": "fluent_markdown"},
               {"field_name": "usage", "preset": "fluent_text"},
               {"field_name": "subjects_translated", "preset": "fluent_tags"},
               {"field_name": "temporal_coverage", "repeating_subfields": [
                   {"field_name": "start", "preset": "dcat_date"}, {"field_name": "end", "preset": "dcat_date"}]})
    assert kinds(s) == {"provenance_translated": ("long_text", ""), "usage": ("text", ""),
                        "subjects_translated": ("", "fluent_list"), "temporal_coverage": ("period", "")}
    picked = extra_fields.select(s, build_profile(s), configured="provenance_translated usage", blocked="")
    assert [(f.name, f.fluent, f.markdown) for f in picked.fields] == [
        ("provenance_translated", True, True), ("usage", True, False)]


def test_the_ai_gets_the_metadata_language_s_text_of_a_field_in_several_languages(monkeypatch):
    from ckanext.ai_metadata import translation_results

    monkeypatch.setattr(translation_results, "source_language", lambda: "sv")
    s = schema({"field_name": "usage", "preset": "fluent_text"},
               {"field_name": "conforms_to", "preset": "multiple_text"},
               {"field_name": "temporal_coverage", "repeating_subfields": [
                   {"field_name": "start", "preset": "date"}, {"field_name": "end", "preset": "date"}]})
    picked = extra_fields.select(s, build_profile(s), configured="usage conforms_to temporal_coverage", blocked="")
    saved = {"usage": {"en": "Free", "sv": "Fri"}, "conforms_to": ["ISO 19115, del 1", "INSPIRE"],
             "temporal_coverage": [{"start": "2020-01-01", "end": ""}]}
    assert [f["current_value"] for f in extra_fields.for_request(picked, saved)] == [
        "Fri", ["ISO 19115, del 1", "INSPIRE"], ["2020-01-01", ""]]
    draft = {"usage-en": "Free", "usage-sv": "Fri nu", "conforms_to": "ISO 19115, del 1",
             "temporal_coverage-0-start": "2019-01-01", "temporal_coverage-0-end": "2019-12-31"}
    assert [f["current_value"] for f in extra_fields.for_request(picked, draft)] == [
        "Fri nu", ["ISO 19115, del 1"], ["2019-01-01", "2019-12-31"]]
    assert [f["fluent"] for f in extra_fields.for_panel(picked)] == [True, False, False]


def test_a_field_in_several_languages_with_no_box_or_holding_an_address_is_not_supported():
    s = schema({"field_name": "x", "preset": "fluent_text", "form_snippet": None},
               {"field_name": "homepage", "preset": "fluent_link"})
    assert kinds(s) == {"x": ("", "hidden"), "homepage": ("", "address")}


def test_only_a_start_and_an_end_date_make_a_period():
    def period(*parts):
        return kinds(schema({"field_name": "p", "repeating_subfields": list(parts)}))["p"]

    start, end = {"field_name": "start", "preset": "dcat_date"}, {"field_name": "end", "preset": "date"}
    assert period(start, end) == ("period", "")
    assert period(start, end, {"field_name": "title"}) == ("", "repeating")
    assert period(start, dict(end, preset="datetime")) == ("", "repeating")
    with_text = schema({"field_name": "p", "repeating_subfields": [start, end], "ai_suggest": {"kind": "long_text"}},
                       {"field_name": "note", "ai_suggest": {"kind": "period"}})
    assert {c.name: c.reason for c in extra_fields.candidates(with_text, build_profile(with_text))} == {
        "p": "kind", "note": "kind"}


def test_a_regional_metadata_language_finds_its_language_s_box(monkeypatch):
    from ckanext.ai_metadata import translation_results

    monkeypatch.setattr(translation_results, "source_language", lambda: "pt_BR")
    s = schema({"field_name": "usage", "preset": "fluent_text"})
    picked = extra_fields.select(s, build_profile(s), configured="usage", blocked="")
    assert extra_fields.for_request(picked, {"usage": {"en": "Free", "pt": "Livre"}})[0]["current_value"] == "Livre"
    assert extra_fields.for_panel(picked)[0]["language"] == "pt_BR"


def test_labels_per_language_without_a_request_are_english():
    from ckanext.ai_metadata import localization, profiles

    assert localization.in_languages("Maintainer") == {"en": "Maintainer"}
    label = {f["field_name"]: f["label"] for f in profiles.ckan_core_schema()["dataset_fields"]}["maintainer"]
    assert localization.pick_language(label, page=False) == "Maintainer"


def test_an_empty_metadata_language_box_is_sent_empty_not_another_language_s_text(monkeypatch):
    """Review 2026-11-23: the panel shows and writes the metadata language's box; the AI must see that one."""
    from ckanext.ai_metadata import translation_results

    monkeypatch.setattr(translation_results, "source_language", lambda: "sv")
    s = schema({"field_name": "usage", "preset": "fluent_text"})
    picked = extra_fields.select(s, build_profile(s), configured="usage", blocked="")
    current = lambda data: extra_fields.for_request(picked, data)[0]["current_value"]
    assert current({"usage-sv": "", "usage-en": "Free", "usage": ""}) == ""
    assert current({"usage": {"sv": "", "en": "Free"}}) == ""
    assert current({"usage": {"en": "Free"}}) == ""
    assert current({"usage": "Fri"}) == "Fri"   # a plain text, no boxes


def test_a_list_never_gets_an_item_that_is_none():
    s = schema({"field_name": "conforms_to", "preset": "multiple_text"})
    picked = extra_fields.select(s, build_profile(s), configured="conforms_to", blocked="")
    assert extra_fields.for_request(picked, {"conforms_to": [None, "ISO"]})[0]["current_value"] == ["ISO"]


def test_a_period_is_read_from_its_lowest_group_in_a_form_draft():
    s = schema({"field_name": "temporal_coverage", "repeating_subfields": [
        {"field_name": "start", "preset": "date"}, {"field_name": "end", "preset": "date"}]})
    picked = extra_fields.select(s, build_profile(s), configured="temporal_coverage", blocked="")
    draft = {"temporal_coverage-2-start": "2021-01-01", "temporal_coverage-1-start": "2019-01-01",
             "temporal_coverage-1-end": "2019-12-31"}
    assert extra_fields.for_request(picked, draft)[0]["current_value"] == ["2019-01-01", "2019-12-31"]


def test_a_plain_label_goes_through_the_page_s_translations(monkeypatch):
    # As ckanext-scheming shows it (a browser test 2026-11-24: "Title" on a Swedish page).
    import ckan.plugins.toolkit as toolkit

    from ckanext.ai_metadata.rules.profile import RuleProfile

    monkeypatch.setattr(toolkit, "_", lambda text: {"Title": "Titel"}.get(text, text))
    assert extra_fields.page_label("Title", "title") == "Titel"
    assert extra_fields.page_label("", "title") == "title"
    assert RuleProfile(name="p", field_labels={"title": "Title"}).label("title") == "Titel"


def test_codes_follow_the_common_rule_in_the_draft_and_the_labels(monkeypatch):
    # language_codes.py (2026-11-24): fluent's pt-BR box for CKAN's pt_BR, and sv finds sv_SE.
    from ckanext.ai_metadata import actions, localization

    monkeypatch.setattr(actions, "_metadata_language", lambda profile=None: "pt_BR")
    draft = actions.normalize_fluent_form({"title_translated-en": "Beaches", "title_translated-pt-BR": "Praias"})
    assert draft["title"] == "Praias"
    monkeypatch.setattr(localization, "ui_language", lambda: "sv")
    assert localization.pick_language({"en": "Title", "sv_SE": "Titel"}) == "Titel"

"""The instruction to the AI: the whole text is the catalogue's to edit, ours is only the default.

The review has one instruction (translation is ckanext-ai-translation's, with its own). Until something is saved the default
in llm/prompts.py applies; a saved text, even an empty one, is used exactly as it is.
"""

from types import SimpleNamespace
from unittest.mock import patch

import pytest

from ckan import model
from ckan.plugins import toolkit
from ckan.tests import factories, helpers

from ckanext.ai_metadata import actions, admin_settings
from ckanext.ai_metadata.llm import (
    MetadataReviewRequest,
    MetadataReviewResponse,
    prompts,
)

P = admin_settings.PREFIX
OWN = "Write for researchers. Name the measuring method in the description."

pytestmark = [
    pytest.mark.ckan_config("ckan.plugins", "ai_metadata ai_connector"),
    pytest.mark.usefixtures("with_plugins", "clean_db"),
]


@pytest.fixture(autouse=True)
def fresh_cache(with_plugins, clean_db):
    # CKAN keeps the configured values aside once; earlier tests filled it.
    from ckan.lib import app_globals

    for name in admin_settings.INSTRUCTIONS:
        app_globals._CONFIG_CACHE.pop(P + name, None)
    app_globals.reset()


def test_a_catalogues_text_replaces_the_default_completely():
    request = MetadataReviewRequest(title="x", catalogue_instructions=OWN)
    assert prompts.review_system_prompt(request) == OWN
    assert "never invent facts" not in prompts.review_system_prompt(request)


def test_without_a_text_the_default_is_used_and_an_empty_text_means_no_instruction():
    assert prompts.review_system_prompt(MetadataReviewRequest(title="x")) == prompts.DEFAULT_REVIEW_INSTRUCTIONS
    assert prompts.review_system_prompt(MetadataReviewRequest(title="x", catalogue_instructions="")) == ""


def test_the_default_refers_to_the_facts_the_request_carries():
    text = prompts.DEFAULT_REVIEW_INSTRUCTIONS
    for fact in ("field_guidance", "owner_organisation", "catalogue_name", "markdown"):
        assert fact in text
    request = MetadataReviewRequest(title="x", owner_organisation="Org", catalogue_name="Cat", markdown=True)
    payload = prompts.user_prompt(request)
    for fact in ('"owner_organisation": "Org"', '"catalogue_name": "Cat"', '"markdown": true', '"field_guidance"'):
        assert fact in payload


def test_a_reason_is_asked_to_explain_the_change_not_to_repeat_the_guidelines():
    """Also with the catalogue's own instruction: the request itself says it."""
    payload = prompts.user_prompt(MetadataReviewRequest(title="x", catalogue_instructions=OWN))
    assert "never repeat the field's guidelines as the reason" in payload


def test_the_instructions_are_not_sent_as_part_of_the_material():
    request = MetadataReviewRequest(title="x", catalogue_instructions=OWN)
    assert OWN not in prompts.user_prompt(request)


def test_the_defaults_are_what_the_page_starts_from():
    assert admin_settings.instructions("ai_review_instructions") == prompts.DEFAULT_REVIEW_INSTRUCTIONS.strip()


def test_saved_instructions_apply_and_the_default_comes_back():
    sysadmin = factories.Sysadmin()
    context = {"user": sysadmin["name"]}
    admin_settings.save_instructions(context, {"ai_review_instructions": OWN})
    assert admin_settings.instructions("ai_review_instructions") == OWN
    # An emptied text means no instruction at all, not the default.
    admin_settings.save_instructions(context, {"ai_review_instructions": ""})
    assert admin_settings.instructions("ai_review_instructions") == ""
    assert prompts.review_system_prompt(MetadataReviewRequest(title="x", catalogue_instructions="")) == ""

    # Saving the default text again is no override.
    admin_settings.save_instructions(context, {
        "ai_review_instructions": prompts.DEFAULT_REVIEW_INSTRUCTIONS})
    assert model.get_system_info(P + "ai_review_instructions") is None


def test_too_long_instructions_are_refused():
    sysadmin = factories.Sysadmin()
    with pytest.raises(toolkit.ValidationError):
        admin_settings.save_instructions({"user": sysadmin["name"]}, {
            "ai_review_instructions": "x" * (admin_settings.INSTRUCTIONS_MAX_LENGTH + 1)})


def test_only_a_sysadmin_may_try_a_draft():
    editor = factories.User()
    with pytest.raises(toolkit.NotAuthorized):
        actions._catalogue_instructions({"user": editor["name"]},
                                        {"catalogue_instructions": OWN},
                                        "ai_review_instructions")
    sysadmin = factories.Sysadmin()
    assert actions._catalogue_instructions({"user": sysadmin["name"]},
                                           {"catalogue_instructions": OWN},
                                           "ai_review_instructions") == OWN


def test_the_page_shows_the_whole_text_and_tries_a_draft_without_saving(app):
    sysadmin = factories.Sysadmin()
    dataset = factories.Dataset()
    headers = {"Authorization": factories.APIToken(user=sysadmin["name"])["token"]}
    page = " ".join(app.get("/ckan-admin/ai-metadata/instructions", headers=headers).body.split())
    assert "never invent facts" in page  # the whole default text is in the field, nothing is locked
    assert "Built in" not in page

    seen = {}

    class Provider:
        def review(self, request):
            seen["instructions"] = request.catalogue_instructions
            return MetadataReviewResponse(summary="A trial answer.")

    profile = SimpleNamespace(title_field="title", description_field="notes",
                              keywords_field="tag_string", theme_field=None,
                              theme_allowed_values=frozenset(), field_guidance={})
    with patch.object(actions, "get_active_profile", return_value=profile), \
            patch.object(actions, "_metadata_language", return_value="sv"), \
            patch("ckanext.ai_metadata.ai.assistant", return_value=Provider()):
        page = app.post("/ckan-admin/ai-metadata/instructions", headers=headers, data={
            "step": "try", "dataset": "/dataset/" + dataset["name"],
            "ai_review_instructions": OWN}).body
    assert seen["instructions"] == OWN
    assert "A trial answer." in page
    assert model.get_system_info(P + "ai_review_instructions") is None
    assert "Try the translation" not in page and "ai_translation_instructions" not in page   # translation has its own page


@pytest.mark.parametrize("error, place", [
    ({"ai": ["The AI service did not answer."]}, "trial"),            # the trial's own error: shown at the trial
    ({"catalogue_instructions": ["Too long."]}, "field"),             # about the instruction text: under the field
])
def test_an_error_of_the_trial_is_shown_where_the_page_opens(app, monkeypatch, error, place):
    """The page opens at #trial after a trial; an error that is not about the instruction text is shown there, not under
    the instruction field far above it."""
    from ckanext.ai_metadata import views

    sysadmin = factories.Sysadmin()
    dataset = factories.Dataset()
    headers = {"Authorization": factories.APIToken(user=sysadmin["name"])["token"]}
    original = views.toolkit.get_action

    def get_action(name):
        if name == "ai_metadata_ai_review_dataset":
            def refuse(context, data_dict):
                raise toolkit.ValidationError(error)
            return refuse
        return original(name)

    monkeypatch.setattr(views.toolkit, "get_action", get_action)
    page = app.post("/ckan-admin/ai-metadata/instructions", headers=headers, data={
        "step": "try", "dataset": dataset["name"], "ai_review_instructions": OWN}).body
    message = list(error.values())[0][0]
    trial_at, message_at = page.index('id="trial"'), page.index(message)
    if place == "trial":
        assert message_at > trial_at and "The trial did not work" in page
    else:
        assert message_at < trial_at and "The trial did not work" not in page


def test_outsiders_cannot_open_the_page(app):
    editor = factories.User()
    headers = {"Authorization": factories.APIToken(user=editor["name"])["token"]}
    assert app.get("/ckan-admin/ai-metadata/instructions", headers=headers).status_code == 403


def test_the_dataset_field_completes_names(app):
    sysadmin = factories.Sysadmin()
    headers = {"Authorization": factories.APIToken(user=sysadmin["name"])["token"]}
    page = app.get("/ckan-admin/ai-metadata/instructions", headers=headers).body
    assert 'data-module-source="/api/2/util/dataset/autocomplete?incomplete=?"' in page


def test_the_default_says_the_landing_page_adds_to_the_description_and_never_replaces_it():
    text = " ".join(prompts.DEFAULT_REVIEW_INSTRUCTIONS.split())   # the text is wrapped in lines
    assert "never remove a fact" in text
    assert "it never replaces it" in text
    from ckanext.ai_metadata.guidance import BASELINE_GUIDANCE

    assert "add to it rather than replace it" in BASELINE_GUIDANCE["notes"]


def test_the_defaults_keep_the_description_on_the_data_and_check_the_suggestions():
    """After the browser test of 2026-11-19: a description about "this landing page" (an organisation's home page was
    given), and a keyword its own reason ruled out."""
    review = " ".join(prompts.DEFAULT_REVIEW_INSTRUCTIONS.split())
    assert "never about the landing page" in review and "If the landing page is not about this dataset" in review
    assert "against its own reason" in review
    assert "who uses the data, for what or why only when the material says so" in review


def test_the_default_instructions_are_unchanged():
    """The default text goes into every prepared review's cache key (a portal that saved none sends it in the request):
    changing it makes ``review-all`` prepare every dataset again, one AI call each (found 2026-12-04 in a draft of
    0.4.1). Change it on purpose, say so in the CHANGELOG's upgrade note, and update the digest here."""
    import hashlib

    digest = hashlib.sha256(prompts.DEFAULT_REVIEW_INSTRUCTIONS.encode("utf-8")).hexdigest()
    assert digest == "181285a95e43efb3533a57f46cb59c026991436e7f186e594bcaaac0df918fb4"


def test_the_page_scope_rule_is_unchanged():
    """The rule's hash is part of every page review's cache key (cache.review_digest): changing it makes ``review-all``
    prepare every dataset with a page again, one AI call each. Change it on purpose, say so in the CHANGELOG's upgrade
    note, and update the digest here."""
    import hashlib

    digest = hashlib.sha256(prompts.PAGE_SCOPE_RULE.encode("utf-8")).hexdigest()
    assert digest == "c54d9171cf45a9dfdeefc28767735037e11b1c727019701548e09483542a64a1"


def _trial(app, headers, typed, answer):
    """A trial of the review instructions on what was typed in the dataset field, with a fake AI."""
    seen = {}

    class Provider:
        def review(self, request):
            seen["dataset"] = request.title
            return answer

    profile = SimpleNamespace(title_field="title", description_field="notes",
                              keywords_field="tag_string", theme_field=None,
                              theme_allowed_values=frozenset(), field_guidance={})
    with patch.object(actions, "get_active_profile", return_value=profile), \
            patch.object(actions, "_metadata_language", return_value="sv"), \
            patch("ckanext.ai_metadata.ai.assistant", return_value=Provider()):
        page = app.post("/ckan-admin/ai-metadata/instructions", headers=headers, data={
            "step": "try", "dataset": typed, "ai_review_instructions": OWN}).body
    return " ".join(page.split()), seen


@pytest.mark.usefixtures("clean_index")   # the match is found in the search index
def test_part_of_a_title_that_one_dataset_has_is_that_dataset(app):
    """The field's list offers the typed text first, so a quick Enter tries "bicycle", not the dataset (browser test
    2026-12-10). One dataset whose title has the text is the one meant; the fields are named as on the form."""
    from ckanext.ai_metadata.llm.contracts import FieldSuggestion

    sysadmin = factories.Sysadmin()
    headers = {"Authorization": factories.APIToken(user=sysadmin["name"])["token"]}
    factories.Dataset(name="bike-counters", title="Bicycle counters")
    answer = MetadataReviewResponse(summary="A trial answer.", suggestions=[
        FieldSuggestion(field="notes", suggested_value="Hourly counts.", reason="Short.", confidence=0.8)])
    page, seen = _trial(app, headers, "bicycle", answer)
    assert seen["dataset"] == "Bicycle counters"
    assert "A trial answer." in page
    assert "<strong>Description:</strong> Hourly counts." in page
    assert "<strong>notes:</strong>" not in page


@pytest.mark.usefixtures("clean_index")   # the match is found in the search index
def test_part_of_a_title_that_several_datasets_have_names_them(app):
    sysadmin = factories.Sysadmin()
    headers = {"Authorization": factories.APIToken(user=sysadmin["name"])["token"]}
    factories.Dataset(name="bike-counters", title="Bicycle counters")
    factories.Dataset(name="bike-parking", title="Bicycle parking")
    page, seen = _trial(app, headers, "bicycle", MetadataReviewResponse(summary="Not asked."))
    assert not seen
    assert "Several datasets match. Choose one:" in page
    assert "Bicycle counters (bike-counters)" in page and "Bicycle parking (bike-parking)" in page


def test_text_no_dataset_has_is_not_found(app):
    sysadmin = factories.Sysadmin()
    headers = {"Authorization": factories.APIToken(user=sysadmin["name"])["token"]}
    page, seen = _trial(app, headers, "no such thing", MetadataReviewResponse(summary="Not asked."))
    assert not seen
    assert "Dataset not found." in page


def test_an_empty_dataset_field_says_so_under_the_field(app):
    sysadmin = factories.Sysadmin()
    headers = {"Authorization": factories.APIToken(user=sysadmin["name"])["token"]}
    page, seen = _trial(app, headers, " ", MetadataReviewResponse(summary="Not asked."))
    assert not seen
    assert "Missing value" in page

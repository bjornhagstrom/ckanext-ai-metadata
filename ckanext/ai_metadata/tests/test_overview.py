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


def test_a_row_whose_datasets_have_different_texts_has_a_general_text():
    """A browser test 2026-12-11: the row about 42 datasets was headed by the text about one of them ("The distribution
    'Polisens händelser Malmö' looks like an API ...")."""
    factories.Dataset(title="Två ord", notes="Kort text")
    sysadmin = factories.Sysadmin()
    [row] = [f for f in _call(sysadmin)["findings"] if f["code"] == "description_too_short"]
    assert "(2 words)" in row["message"]   # one dataset: its own text, with the count
    factories.Dataset(title="Tre ord", notes="Lite längre text")
    [row] = [f for f in _call(sysadmin)["findings"] if f["code"] == "description_too_short"]
    assert row["count"] == 2 and "words)" not in row["message"] and "is very short." in row["message"]
    assert "general" not in row


def test_address_rows_say_whether_they_are_about_a_distribution():
    factories.Dataset(url="http://one.example/page", resources=[{"url": "http://one.example/data.csv", "name": "Ett"}])
    factories.Dataset(url="http://one.example/page", resources=[{"url": "http://two.example/data.csv", "name": "Två"}])
    rows = [f for f in _call(factories.Sysadmin())["findings"] if f["code"] == "link_not_secure"]
    by_field = {f["field"]: f["message"] for f in rows}
    assert "'http://one.example/page'" in by_field["url"]   # the same text in both datasets: kept as it is
    assert by_field[""].startswith("An address of a distribution starts with http://.")


def test_a_general_text_for_every_rule_that_names_a_value():
    from ckanext.ai_metadata.actions import _overview_message

    for code in ("theme_not_in_vocabulary", "duplicate_keywords", "description_too_short", "description_could_be_longer",
                 "many_keywords", "hvd_licence", "api_without_service", "service_on_file", "link_has_spaces",
                 "link_without_scheme", "link_not_secure"):
        assert _overview_message(code, "Fält") and _overview_message(code, "")
    assert _overview_message("no_resources", "") is None   # the same text for every dataset: the rule's own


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


@pytest.mark.ckan_config("ckan.search.rows_max", "2")
def test_every_dataset_is_counted_when_the_search_gives_fewer_rows_than_asked(monkeypatch):
    """A review 2026-12-13: with search.rows_max under 500 the overview stepped past the datasets it was not given."""
    for number in range(5):
        factories.Dataset(title="Datamängd %d" % number)
    assert _call(factories.Sysadmin())["datasets"] == 5


def test_a_limit_that_is_not_a_number_is_refused():
    with pytest.raises(toolkit.ValidationError):
        _call(factories.Sysadmin(), limit="many")


@pytest.mark.ckan_config("ckan.search.rows_max", "2")
def test_review_all_queues_every_dataset_when_the_search_gives_fewer_rows_than_asked(monkeypatch):
    """A review 2026-12-13: review-all steps by the rows it was given, as the overview does."""
    from click.testing import CliRunner

    from ckanext.ai_metadata import jobs
    from ckanext.ai_metadata.cli import review_all

    names = sorted(factories.Dataset()["id"] for _ in range(5))
    queued = []
    monkeypatch.setattr(jobs, "enqueue_prepared_review", lambda context, dataset_id: queued.append(dataset_id) or "queued")
    monkeypatch.setattr(jobs, "workers_listening", lambda queue_name=jobs.QUEUE: 1)
    result = CliRunner().invoke(review_all, [])
    assert result.exit_code == 0, result.output
    assert sorted(queued) == names


def test_the_overview_and_review_all_leave_harvest_sources_out(monkeypatch):
    """A harvest source is a dataset of type harvest (ckanext-harvest): its metadata is not a dataset's."""
    from click.testing import CliRunner

    from ckanext.ai_metadata.cli import review_all

    searched = []
    real = toolkit.get_action("package_search")

    def search(context, data_dict):
        searched.append(data_dict.get("fq") or "")
        return real(context, data_dict)
    monkeypatch.setattr(toolkit, "get_action",
                        lambda name, _get=toolkit.get_action: search if name == "package_search" else _get(name))
    _call(factories.Sysadmin())
    assert CliRunner().invoke(review_all, ["--dry-run"]).exit_code == 0
    assert len(searched) >= 2 and all("-dataset_type:harvest" in fq for fq in searched)


@pytest.mark.ckan_config("WTF_CSRF_ENABLED", "true")   # on in a real site; some CKAN test configurations turn it off
def test_the_pages_check_the_csrf_token_themselves(app):
    """The blueprint checks the CSRF token itself, for a form sent with the browser's cookie; not for a GET, nor for a
    request signed in with an API token, as in CKAN."""
    from flask import g
    from flask_wtf.csrf import CSRFError, generate_csrf
    from werkzeug.datastructures import ImmutableMultiDict

    from ckanext.ai_metadata.views import _form_token_checked

    assert _form_token_checked in app.flask_app.before_request_funcs.get("ai_metadata", [])   # registered

    flask_app = app.flask_app
    with flask_app.test_request_context("/ckan-admin/ai-metadata", method="POST"):
        with pytest.raises(CSRFError):
            _form_token_checked()
        g.login_via_auth_header = True
        assert _form_token_checked() is None
    with flask_app.test_request_context("/ckan-admin/ai-metadata", method="GET"):
        assert _form_token_checked() is None
    if toolkit.check_ckan_version(max_version="2.10.99"):
        pytest.skip("CKAN 2.10 keeps the session in Beaker, which a bare request context does not have")
    with flask_app.test_request_context("/ckan-admin/ai-metadata", method="POST") as context:
        token = generate_csrf()   # the token of this session, sent as the forms send it
        context.request.form = ImmutableMultiDict({flask_app.config.get("WTF_CSRF_FIELD_NAME", "csrf_token"): token})
        assert _form_token_checked() is None


def test_a_site_that_turned_the_check_off_is_not_checked(app, monkeypatch):
    from ckanext.ai_metadata.views import _form_token_checked

    monkeypatch.setitem(app.flask_app.config, "WTF_CSRF_ENABLED", False)
    with app.flask_app.test_request_context("/ckan-admin/ai-metadata", method="POST"):
        assert _form_token_checked() is None


def test_review_all_public_only_leaves_private_datasets_out_also_one_made_private_since(monkeypatch):
    """--public-only: a private dataset's texts are not sent to the AI service (as ai-translation propose)."""
    from click.testing import CliRunner

    from ckanext.ai_metadata import jobs
    from ckanext.ai_metadata.cli import review_all

    org = factories.Organization()
    public = factories.Dataset(owner_org=org["id"])
    later_private = factories.Dataset(owner_org=org["id"])
    factories.Dataset(owner_org=org["id"], private=True)
    queued = []
    monkeypatch.setattr(jobs, "enqueue_prepared_review", lambda context, dataset_id: queued.append(dataset_id) or "queued")
    monkeypatch.setattr(jobs, "workers_listening", lambda queue_name=jobs.QUEUE: 1)
    real = toolkit.get_action

    def show(context, data_dict):   # made private after the search: the index still says public
        found = real("package_show")(context, data_dict)
        return dict(found, private=True) if found["id"] == later_private["id"] else found
    monkeypatch.setattr(toolkit, "get_action", lambda name: show if name == "package_show" else real(name))
    result = CliRunner().invoke(review_all, ["--public-only"])
    assert result.exit_code == 0, result.output
    assert queued == [public["id"]]

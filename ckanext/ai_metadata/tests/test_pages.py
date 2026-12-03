"""Which page the AI reads about a dataset (pages.py, 2026-12-03): the fields named in order, the first address that can
be read, the distributions' pages only when named and only as web pages, never a file."""

import pytest
from ckan.plugins import toolkit

from ckanext.ai_metadata import actions, admin_settings, jobs, limits, pages
from ckanext.ai_metadata.llm import LandingPageExtract, MetadataReviewRequest
from ckanext.ai_metadata.llm.assistant import MetadataAI
from ckanext.ai_metadata.llm.prompts import user_prompt

SETTING = pages.SETTING


def test_the_setting_is_field_names_in_order_without_repeats():
    assert pages.parse("landing_page, url  url documentation") == ["landing_page", "url", "documentation"]
    assert pages.parse("") == [] and pages.parse(None) == []
    with pytest.raises(ValueError):
        pages.parse("url download_url")      # files, not pages
    with pytest.raises(ValueError):
        pages.parse("url <script>")
    with pytest.raises(ValueError):
        pages.parse("a b c d e f")            # at most five


def test_without_a_setting_the_landing_page_then_the_documentation(monkeypatch):
    monkeypatch.delitem(toolkit.config, SETTING, raising=False)
    assert pages.configured() == ["url", "documentation"]
    monkeypatch.setitem(toolkit.config, SETTING, "landing_page url")
    assert pages.configured() == ["landing_page", "url"]
    monkeypatch.setitem(toolkit.config, SETTING, "url download_url")   # an invalid value is not half used
    assert pages.configured() == ["url", "documentation"]


def test_the_candidates_follow_the_order_and_each_address_comes_once(monkeypatch):
    monkeypatch.delitem(toolkit.config, SETTING, raising=False)
    dataset = {"url": "https://example.org/about", "documentation": '["https://example.org/docs", "https://example.org/about"]',
               "resources": [{"url": "https://example.org/data.csv", "access_url": "https://example.org/api"}]}
    assert pages.candidates(dataset) == [
        {"url": "https://example.org/about", "kind": "landing", "field": "url"},
        {"url": "https://example.org/docs", "kind": "documentation", "field": "documentation"}]
    # A list as a list, a field of the portal's own as the landing page, and the distributions only when named.
    dataset = {"landing_page": "https://example.org/own", "documentation": ["https://example.org/docs"],
               "resources": [{"access_url": "https://example.org/api", "download_url": "https://example.org/x.zip"}]}
    assert [p["url"] for p in pages.candidates(dataset, ["landing_page", "access_url", "documentation"])] == [
        "https://example.org/own", "https://example.org/api", "https://example.org/docs"]
    assert pages.candidates(dataset, ["landing_page"])[0]["kind"] == "landing"
    assert pages.candidates(dataset, ["access_url"])[0]["kind"] == "distribution"
    many = {"documentation": ["https://example.org/%d" % i for i in range(20)]}
    assert len(pages.candidates(many, ["documentation"])) == pages.MAX_PAGES


def test_a_form_may_only_ask_for_a_distribution_page_when_the_portal_named_them(monkeypatch):
    asked = [{"url": "https://example.org/api", "kind": "distribution"}, {"url": "https://example.org/a", "kind": "landing"},
             {"url": "https://example.org/a", "kind": "landing"}, {"url": "https://example.org/b", "kind": "file"}, "junk"]
    monkeypatch.delitem(toolkit.config, SETTING, raising=False)
    assert pages.from_request(asked) == [{"url": "https://example.org/a", "kind": "landing"}]
    monkeypatch.setitem(toolkit.config, SETTING, "url access_url")
    assert [p["kind"] for p in pages.from_request(asked)] == ["distribution", "landing"]
    assert pages.from_request("https://example.org/a") == []
    many = [{"url": "https://example.org/%d" % i, "kind": "landing"} for i in range(20)]
    assert len(pages.from_request(many)) == pages.MAX_PAGES
    assert pages.distribution_pages({"resources": [{"access_url": "https://example.org/api"}]}) == ["https://example.org/api"]
    monkeypatch.delitem(toolkit.config, SETTING)
    assert pages.distribution_pages({"resources": [{"access_url": "https://example.org/api"}]}) == []


# --- Reading: the first page that can be read ------------------------------------------------------------------------

def _extract(summary):
    return LandingPageExtract(source_url="https://example.org/d", summary=summary, contents=["a"], suggested_keywords=["b"])


def _failed(message, cause):
    """A failed read as execute_landing_page raises it: a ValidationError caused by what went wrong."""
    try:
        try:
            raise cause
        except Exception as error:
            raise toolkit.ValidationError({"ai": [message]}) from error
    except toolkit.ValidationError as raised:
        return raised


def _page_gone(message="The landing page answered with an error (404)."):
    from ckanext.ai_metadata import page_fetch

    return _failed(message, page_fetch.PageFetchError(message, service_may_help=False))


def _reads(monkeypatch, outcomes):
    """jobs._landing answers per address from ``outcomes``: an extract, or an error to raise."""
    asked = []

    def landing(url, language, fresh=False, inline=False, ahead=False, page_kind="landing", own_only=False):
        asked.append((url, page_kind, own_only))
        outcome = outcomes[url]
        if isinstance(outcome, Exception):
            raise outcome
        return {"extract": outcome, "fetched_at": "2026-12-03T10:00:00+00:00"}
    monkeypatch.setattr(jobs, "_landing", landing)
    return asked


PAGES = [{"url": "https://example.org/gone", "kind": "landing"}, {"url": "https://example.org/docs", "kind": "documentation"}]


def test_a_page_that_cannot_be_read_gives_way_to_the_next(monkeypatch):
    asked = _reads(monkeypatch, {"https://example.org/gone": _page_gone(), "https://example.org/docs": {"summary": "the docs"}})
    read = jobs._first_page(PAGES, "en")
    assert read["extract"] == {"summary": "the docs"} and read["page"] == PAGES[1]
    # Only the first page may go to the AI service's fetch (a paid call); the next is read by the portal's own.
    assert asked == [("https://example.org/gone", "landing", False), ("https://example.org/docs", "documentation", True)]


def test_when_no_page_can_be_read_the_first_pages_error_is_raised(monkeypatch):
    first = _page_gone("first")
    _reads(monkeypatch, {"https://example.org/gone": first, "https://example.org/docs": _page_gone("second")})
    with pytest.raises(toolkit.ValidationError) as error:
        jobs._first_page(PAGES, "en")
    assert error.value is first


@pytest.mark.parametrize("cause", [
    pytest.param(lambda: _status_error(429), id="the service limited us"),
    pytest.param(lambda: _status_error(500), id="the service failed"),
    pytest.param(lambda: _status_error(None), id="the service answered badly"),
])
def test_a_fault_of_the_ai_service_ends_the_reading_since_every_page_would_meet_it(monkeypatch, cause):
    error = _failed("The AI could not read the page.", cause())
    asked = _reads(monkeypatch, {"https://example.org/gone": error, "https://example.org/docs": {"summary": "x"}})
    with pytest.raises(toolkit.ValidationError):
        jobs._first_page(PAGES, "en")
    assert len(asked) == 1


def _status_error(code):
    from ckanext.ai_metadata.llm import ProviderError

    error = ProviderError("the AI service said no")
    error.status_code = code
    return error


def test_no_further_page_is_begun_when_the_time_for_the_reading_is_up(monkeypatch):
    three = PAGES + [{"url": "https://example.org/third", "kind": "documentation"}]
    asked = _reads(monkeypatch, {"https://example.org/gone": _page_gone(), "https://example.org/docs": _page_gone(),
                                 "https://example.org/third": {"summary": "x"}})
    ticks = iter([0, 10, jobs.PAGES_SECONDS + 1])
    with pytest.raises(toolkit.ValidationError):
        jobs._first_page(three, "en", clock=lambda: next(ticks))
    assert len(asked) == 2


def test_a_review_prepared_ahead_of_time_goes_on_the_first_page_that_can_be_read(monkeypatch):
    _reads(monkeypatch, {"https://example.org/gone": _page_gone(), "https://example.org/docs": {"summary": "the docs, read earlier"}})
    seen = {}
    monkeypatch.setattr(jobs.limits, "guarded", lambda call, **kw: call())
    monkeypatch.setattr(actions, "execute_review", lambda spec: seen.update(spec["request"]) or {"suggestions": []})
    jobs.run_spec({"kind": "review", "read_landing": True, "pages": PAGES,
                   "request": {"language": "en", "landing_page_url": "https://example.org/gone"}})
    assert seen["landing_page_url"] == "https://example.org/docs" and seen["landing_page_kind"] == "documentation"
    assert seen["landing_page_extract"] == {"summary": "the docs, read earlier"}


def test_only_the_first_page_may_use_the_ai_services_fetch(monkeypatch):
    from ckanext.ai_metadata import page_fetch

    provider = _Provider()
    monkeypatch.setattr("ckanext.ai_metadata.ai.assistant", lambda *a, **k: provider)
    monkeypatch.setitem(toolkit.config, admin_settings.PREFIX + "landing_page_fetch", "provider")
    monkeypatch.setattr(page_fetch, "fetch_text", lambda url, language=None: "text")
    actions.execute_landing_page({"kind": "landing", "url": "https://example.org/docs", "language": "en", "own_only": True})
    assert provider.calls == ["text"]


def test_a_limit_of_the_ai_service_is_not_a_reason_to_read_another_page(monkeypatch):
    asked = _reads(monkeypatch, {"https://example.org/gone": limits.LimitError("busy"), "https://example.org/docs": {"summary": "x"}})
    with pytest.raises(limits.LimitError):
        jobs._first_page(PAGES, "en")
    assert len(asked) == 1


class _Provider:
    def __init__(self):
        self.calls = []

    def read_landing_page(self, url, language="en"):
        self.calls.append("service")
        return _extract("read by the AI service itself")

    def read_landing_page_text(self, url, text, language="en"):
        self.calls.append("text")
        return _extract("read by the portal own fetch")


def test_a_distribution_page_is_read_by_the_portal_and_only_as_a_web_page(monkeypatch):
    from ckanext.ai_metadata import page_fetch

    provider, fetched = _Provider(), []
    monkeypatch.setattr("ckanext.ai_metadata.ai.assistant", lambda *a, **k: provider)
    monkeypatch.setitem(toolkit.config, admin_settings.PREFIX + "landing_page_fetch", "provider")   # even so
    monkeypatch.setattr(page_fetch, "fetch_text", lambda url, language=None, html_only=False: fetched.append(html_only) or "text")
    result = actions.execute_landing_page({"kind": "landing", "url": "https://example.org/api", "language": "en",
                                           "page_kind": "distribution"})
    assert result["summary"] == "read by the portal own fetch" and fetched == [True] and provider.calls == ["text"]


def test_a_read_of_the_same_address_as_another_kind_of_page_does_not_stand_in_for_a_distribution_page(monkeypatch):
    from ckanext.ai_metadata import cache

    url = "https://example.org/api"
    landing, distribution = (cache._landing_key(url, "en", model="m", page_kind=kind) for kind in ("landing", "distribution"))
    assert landing != distribution
    assert cache._landing_key(url, "en", model="m") == landing == cache._landing_key(url, "en", model="m", page_kind="documentation")
    stored = {landing: {"extract": {"summary": "read as a landing page, of whatever it was"}, "fetched_at": "x"}}
    monkeypatch.setattr(cache, "landing_get", lambda u, language, redis=None, page_kind="landing":
                        stored.get(cache._landing_key(u, language, model="m", page_kind=page_kind)))
    monkeypatch.setattr(cache, "landing_put", lambda u, language, extract, page_kind="landing", **kw: {"extract": extract})
    read = []
    monkeypatch.setattr(jobs.limits, "guarded", lambda call, **kw: call())
    monkeypatch.setattr(actions, "execute_landing_page", lambda spec: read.append(spec["page_kind"]) or {"summary": "web page"})
    assert jobs._landing(url, "en", page_kind="landing")["extract"]["summary"].startswith("read as a landing page")
    assert jobs._landing(url, "en", page_kind="distribution")["extract"] == {"summary": "web page"} and read == ["distribution"]


def test_a_fault_of_the_ai_service_after_the_portals_fetch_failed_is_not_taken_for_a_page_that_cannot_be_read(monkeypatch):
    from ckanext.ai_metadata import page_fetch
    from ckanext.ai_metadata.llm import ProviderError

    class Service(_Provider):
        def read_landing_page(self, url, language="en"):
            self.calls.append("service")
            raise ProviderError("the AI service is down")

    def no_text(url, language=None):
        raise page_fetch.PageFetchError("The page needs a browser.", service_may_help=True)

    provider = Service()
    monkeypatch.setattr("ckanext.ai_metadata.ai.assistant", lambda *a, **k: provider)
    monkeypatch.setitem(toolkit.config, admin_settings.PREFIX + "landing_page_fetch", "auto")
    monkeypatch.setattr(page_fetch, "fetch_text", no_text)
    with pytest.raises(toolkit.ValidationError) as error:
        actions.execute_landing_page({"kind": "landing", "url": "https://example.org/app", "language": "en"})
    assert provider.calls == ["service"] and not jobs._the_page_failed(error.value)


def test_a_review_prepared_without_the_page_is_another_when_the_pages_after_the_first_change(monkeypatch):
    from ckanext.ai_metadata import cache

    request = {"language": "en", "title": "t", "landing_page_url": "https://example.org/gone"}
    digests = []
    for pages in (PAGES, [PAGES[0], {"url": "https://example.org/other-docs", "kind": "documentation"}], PAGES[:1]):
        monkeypatch.setattr(actions, "prepare_review", lambda context, data_dict, pages=pages: {
            "kind": "review", "request": dict(request), "pages": pages, "package_id": "p"})
        digests.append(jobs.prepare({}, {"kind": "review", "id": "p"})["digest"])
    assert digests[0] != digests[1]
    from ckanext.ai_metadata import ai

    assert digests[2] == cache.review_digest(request, ai.model(ai.REVIEW), "p")   # one page: the digest of 0.3


def test_the_form_may_send_the_pages_and_an_address_that_is_not_public_https_is_left_out(monkeypatch):
    monkeypatch.delitem(toolkit.config, SETTING, raising=False)
    monkeypatch.setattr(actions, "_signed_in", lambda context: None)
    monkeypatch.setattr(toolkit, "check_access", lambda *a, **k: True)
    spec = actions.prepare_landing_page({}, {"pages": [{"url": "http://example.org/a", "kind": "landing"},
                                                       {"url": "https://example.org/docs", "kind": "documentation"}]})
    assert spec["pages"] == [{"url": "https://example.org/docs", "kind": "documentation"}] and spec["url"] == "https://example.org/docs"
    assert actions.prepare_landing_page({}, {"url": "https://example.org/a"})["pages"] == [
        {"url": "https://example.org/a", "kind": "landing"}]   # the one address of before


# --- The review: which page it goes on, and what the AI is told -------------------------------------------------------

def test_the_review_goes_on_the_page_that_was_read_else_the_first(monkeypatch):
    monkeypatch.setitem(toolkit.config, SETTING, "landing_page url")
    dataset = {"landing_page": "https://example.org/own", "url": "https://example.org/about"}
    assert actions._page_for_review(dataset, {})[:2] == ("https://example.org/own", "landing")
    sent = {"landing_page_extract": {"summary": "x"}, "landing_page_url": "https://example.org/about", "landing_page_kind": "landing"}
    assert actions._page_for_review(dataset, sent)[:2] == ("https://example.org/about", "landing")
    assert actions._page_for_review({}, {}) == (None, "landing", [])
    old = {"landing_page": "http://example.org/own", "url": "https://example.org/about"}   # http gives way, as in the form
    assert actions._page_for_review(old, {})[:2] == ("https://example.org/about", "landing")


def test_the_ai_is_told_what_sort_of_page_it_reads_and_a_landing_page_changes_nothing():
    extract = _extract("about the data, read earlier")
    landing = MetadataReviewRequest(title="t", landing_page_url="https://example.org/a", landing_page_extract=extract)
    docs = landing.model_copy(update={"landing_page_kind": "documentation"})
    assert "summary of the dataset's landing page" in user_prompt(landing)
    assert "summary of a documentation page about the dataset" in user_prompt(docs)
    assert "landing_page_kind" not in landing.dump() and docs.dump()["landing_page_kind"] == "documentation"


def test_a_distribution_page_is_never_handed_to_the_model_to_read_itself():
    class Client:
        def __init__(self):
            self.calls = []

        def read_page(self, *a, **k):
            self.calls.append("read_page")

        def structured(self, *a, **k):
            self.calls.append("structured")
            from types import SimpleNamespace
            return SimpleNamespace(data={"summary": "s", "suggestions": [], "questions_for_editor": []})

    assistant = MetadataAI.__new__(MetadataAI)
    assistant.client = Client()
    assistant._reads_page_in_review = lambda: True
    assistant._attempts = lambda name, call, message, on_retry=None: call()
    request = MetadataReviewRequest(title="t", landing_page_url="https://example.org/api", landing_page_kind="distribution")
    result = assistant.review(request)
    assert assistant.client.calls == ["structured"] and result.landing_page_used is None


def test_a_page_read_when_the_form_opens_is_the_first_only(monkeypatch):
    asked = _reads(monkeypatch, {"https://example.org/gone": _page_gone(), "https://example.org/docs": {"summary": "x"}})
    monkeypatch.setattr(jobs, "_read_ahead_inline", lambda spec: None)
    with pytest.raises(toolkit.ValidationError):
        jobs.run_spec({"kind": "landing", "url": PAGES[0]["url"], "pages": PAGES, "language": "en", "ahead": True})
    assert len(asked) == 1


def test_a_setting_that_cannot_be_used_is_said_and_the_default_applies(monkeypatch):
    from ckanext.ai_metadata import checks, profiles
    from ckanext.ai_metadata.rules.profile import RuleProfile

    monkeypatch.setitem(toolkit.config, SETTING, "landing_page download_url")
    assert pages.configured() == ["url", "documentation"] and "download_url" in pages.setting_problem()
    monkeypatch.setattr(profiles, "active_schema", lambda: {"dataset_fields": [{"field_name": "url"}]})
    found = checks._pages(RuleProfile(name="t"))[0]
    assert found["status"] == checks.WARN and "cannot be used" in found["detail"]
    monkeypatch.setattr(admin_settings, "server_default", lambda name: "landing_page download_url")
    assert not admin_settings.same_as_server("page_fields", "landing_page download_url")   # saved, so the validator speaks


def test_the_setting_is_validated_and_the_default_is_not_saved(monkeypatch):
    assert admin_settings._page_fields("landing_page,  url") == "landing_page url"
    assert admin_settings._page_fields("") == "url documentation"
    with pytest.raises(toolkit.Invalid):
        admin_settings._page_fields("download_url")
    monkeypatch.setattr(admin_settings, "server_default", lambda name: "")
    assert admin_settings.same_as_server("page_fields", "url documentation")
    assert admin_settings.same_as_server("page_fields", "url,documentation")
    assert not admin_settings.same_as_server("page_fields", "landing_page url")

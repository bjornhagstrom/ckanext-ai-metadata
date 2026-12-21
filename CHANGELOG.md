# Changelog

All notable changes to this project will be documented in this file. The format
is based on Keep a Changelog, and the project follows Semantic Versioning.

## [0.4.6] - 2026-12-21

Found in browser tests and reviews. Nothing to do when upgrading.

### Fixed

- The setup summary on the check page no longer says "Everything needed is in place" when a part works only in part (no AI:
  only the rule check); it says that nothing has to be done but not everything works fully.
- An error of a trial on the instructions page (no AI, the call failed) is shown at the trial, where the page opens, not
  under the instruction field above it. An error about the instruction text itself stays under the field.
- A long address in a description no longer squeezes the current value to a few characters per line and makes the page
  wider than the window.
- A further field without a label is named once, not twice, in the list on the check page.

### Changed

- A further field whose name suggests sensitive data is marked "Check first" in the list; the explanation is given once
  above it instead of in a long sentence on every such row.
- The dialog for unused suggestions says that they are lost if the form is saved now. "Back to the suggestions"
  (before: "Back to the form") comes first and stands out, and goes to the first suggestion not used, also in a folded box;
  "Save without them" and "Use them all as shown, and save" follow, the last as a plain link, since
  every suggestion is for the editor to read.
- The release workflow also makes the GitHub release, with the version's section of this file as its text, and stops before it
  publishes if the section is missing.

## [0.4.5] - 2026-12-15

### Fixed

- The setup check finds [ckanext-requirement-levels](https://pypi.org/project/ckanext-requirement-levels/) (plugin
  `requirement_levels`, option `ckanext.requirement_levels.file`), the published name of the companion extension that
  was developed as ckanext-field-levels. 0.4.4 looked for the plugin `field_levels`, so with the published extension
  it never said when the landing page field is hidden or optional. The schema keys `field_level` and `field_hidden`
  are unchanged.

### Changed

- Background jobs are queued with `toolkit.enqueue_job`. Every import from CKAN's internal modules (outside
  `ckan.plugins`) is listed with its reason in `ckan-imports-allowed.txt`, and CI checks the list.
- The release workflow runs the tests on CKAN 2.10, 2.11 and 2.12 before it publishes to PyPI, and its actions are
  pinned to a commit.

## [0.4.4] - 2026-12-13

### Added

- `ckan ai-metadata review-all --public-only` leaves private datasets out, so their texts are not sent to the AI
  service. Each dataset is read again from the database before it is queued.

### Changed

- Allows ckanext-ai-connector 0.4 (`>=0.3,<0.5`), whose daily limits for the portal and each extension then apply to
  this extension's calls as well.

### Fixed

- The forms on this extension's own pages are checked the same way on CKAN 2.10, 2.11 and 2.12.
- A daily limit of ckanext-ai-connector 0.4 reaches the editor in its own words (which limit, who can change it), not
  as a general failure of the AI service.
- The synchronous review and page-reading actions do not wait between tries inside the web request; the background
  jobs still do.
- **The actions that call an AI service take POST only, and count against the limits.** `ai_metadata_ai_review_dataset`
  and `ai_metadata_read_landing_page` could be called with GET, and ran outside the limits per person and for the
  portal. A request run in the web request, when no worker listens, now also counts against the limits per person.
- A web address in a finding was linked with the quote after it, so the link did not work.
- **With ckanext-fluent, the panel reads and writes the metadata language's box** of title and description, not the
  first one in the form (they differ when the metadata language is not listed first).
- The catalogue overview and `ckan ai-metadata review-all` skipped datasets when the site's `ckan.search.rows_max` was
  below the page they asked for, and counted ckanext-harvest's sources as datasets. A `limit` that is not a number is a
  validation error, not a server error.

## [0.4.3] - 2026-12-11

### Fixed

- **A theme field without choices is not checked against a vocabulary.** In ckanext-dcat's `dcat_ap_full` the theme is
  free text, so the rule check called every theme invalid, also the EU's own (on a test portal, 168 of 172 datasets),
  and the AI was told about that false finding. The check now needs the field's choices in the schema.
- **No theme suggestion for a theme field without choices.** The AI was told not to suggest a theme there but also got
  the guideline to choose one or two (and, for an empty recommended theme, the finding about it), and a theme it gave
  anyway went into the field as text. It no longer gets the guideline or the finding, and a theme suggestion there is
  left out, also from a review prepared before the upgrade.
- **A row of the catalogue overview is not headed by one dataset's text.** A rule that names a value of the dataset (a
  theme, a keyword, an address, a distribution, a word count) headed the row with the first dataset's text, so a row
  about 42 datasets named one distribution. When the texts differ, the row now has a general text; a row about the
  addresses of distributions says so.
- **Long addresses break on a narrow screen.** A theme URI or a link in the form's panel was cut off, and in the
  overview it made the table wider than the screen. The finding keeps a readable width; what does not fit scrolls
  sideways.

### Upgrading from 0.4.2

Raise the LiteLLM pin to 1.113.2 if you have one (`pip install "ckanext-ai-metadata==0.4.3" "litellm==1.113.2"`):
ckanext-ai-connector 0.3.8 needs it, and with an older pin pip quietly keeps connector 0.3.7.

Nothing else to run. On a portal whose theme field has no choices, the AI no longer gets the theme guideline, nor a finding
about the theme. A prepared review that was made with either is not reused: it is made again when the editor asks, and
the next `review-all` prepares it again, one AI call for each such dataset (with the built-in guidelines on, which is
the default, that is every dataset). Reviews on a portal whose theme field has choices are kept.

## [0.4.2] - 2026-12-10

### Added

- **CKAN 2.10.** The assistant runs on the newest CKAN 2.10, and the test suite runs there too. Two things worked only
  with the libraries of CKAN 2.11 and later: reading the result of a finished AI request (rq 1.11) and reading a landing
  page (urllib3 1.26). On CKAN 2.10 a page is read as it arrives too, so the time and size limits are the same.

### Fixed

- **An empty description is a finding.** On a portal without a schema (CKAN's own fields), or with a schema that marks
  no fields as recommended, a short description was flagged but an empty one was not. The description is now among the
  fields recommended by default (`notes`, `tag_string`, `license_id`, `url`).
- **A title keeps its subject when a page covers a whole series.** For "Tenure – Statistics for the districts" with a
  page about all the districts' statistics, the AI suggested the series' title alone, every time. The rule that goes
  with a page now says that a suggested title keeps the words of the form's title that name the subject, and the AI
  leaves out one that does not. Measured with Claude Haiku, 11 reviews of three such datasets: none widened (before
  the change, 3 of 3 for one of them).
- **"Try on a dataset" takes part of a title.** The field's list offers the typed text first, so a quick Enter tried
  "bicycle" and found no dataset. One dataset whose name or title has the text is now the one tried; several are
  listed to choose from.
- **The trial names the fields as the form does** ("Description", not `notes`).
- **A page that stops sending halfway is an error with a reason.** The body is read from urllib3 directly, and its own
  errors were not caught: the request failed without saying why.
- **The test of the time limit for a slow page measured nothing:** with a limit of one second the fetch stopped before
  it asked. It now waits for a page that sends a byte at a time.

### Upgrading from 0.4.1

Nothing to run. The rule that goes with a page has changed, so a review made with a page is not reused: it is made again
when the editor asks, and the next `review-all` prepares it again, one AI call for each dataset with a page. So is a
review of a dataset with an empty description on a portal without a schema, or whose schema marks no recommended
fields, since the empty description is now a finding the AI is told about. Other reviews of datasets without a page are
kept. The default AI instructions are unchanged.

## [0.4.1] - 2026-12-04

### Fixed

- **A page about more than the dataset no longer widens it.** A documentation page often covers a whole series or a
  source's statistics. The AI now keeps the place, period and subject the form gives, uses from the page only what
  concerns this dataset, and asks the editor where the page disagrees with the form. The rule goes with every page,
  last, after the material, and before any other instruction, also where the portal has its own AI instructions.
- The panel names the page it reads, and the one that could not be read: the documentation, the page of a
  distribution or, when several are tried, a page about the dataset. Before, it always said the landing page.
- The help text of *Download the page again*, the notice when the AI could not read the page itself, and *How it works*
  in the panel no longer say only the landing page.
- The setup check says that the AI reads the first address *that can be read*, and counts its workers, requests and
  prepared reviews in the singular when there is one.
- The reasons the server gives when a page cannot be read say "the page", not "the landing page": the panel's text
  before them names the page.

### Upgrading from 0.4.0

Nothing to run. A review made with a page before 0.4.1 is not reused, since it may have widened the dataset: it is made
again when the editor asks, and the next `review-all` prepares it again, one AI call for each dataset with a page.
Reviews of datasets without a page are kept. The default AI instructions are unchanged.

## [0.4.0] - 2026-12-03

### Added

- **The AI reads the page your portal has, not only the landing page.** A portal names the fields the AI looks in for a
  page about the dataset, in order: `page_fields` on the *Settings* page, by default `url documentation`, so a dataset
  without a landing page has its documentation read. A field of the portal's own schema can be named (one portal keeps
  the landing page in `landing_page`). The first address that can be read is read, one page per review; a page that
  cannot be read gives way to the next. `access_url` (the distributions' access addresses) can be named, and is read
  only when it answers with a web page; download addresses are never read. The panel says which sort of page was read,
  and the setup check lists the fields.

### Changed

- The button *Download the landing page again* is *Download the page again*.
- `ai_metadata_job_start` with `kind` `landing` takes `pages` and answers with `page`; `ai_metadata_ai_review_dataset`
  takes `landing_page_url` and `landing_page_kind` with an extract.

### Upgrading from 0.3

Nothing to run. With the default `page_fields` (`url documentation`), a dataset with no landing page but with
documentation now has its documentation read: an AI call when the form opens (`read_page_on_open`) and in
`review-all`. At the next `review-all` the review is prepared again for each dataset with more than one page address
(the other addresses are now part of what makes a prepared review up to date): one AI call each. Datasets with only a
landing page are as before. `page_fields` = `url` keeps the behaviour of 0.3. Restart the worker with CKAN.

### Fixed

- The setup check of the landing page looked for the field `url` among all the schema's labels, the resources' too, so
  a schema with a file address (a resource's `url`) and no landing page for the dataset was told to mark a field it
  did not have as recommended. It now looks among the dataset fields and says the field is missing.

## [0.3.4] - 2026-12-03

### Changed

- `doctor`, the *Settings* page and `ai-metadata queue` say how long ago the worker silent longest showed a sign of life,
  and that a worker counts as gone after more than 90 s of silence; one silent for more than 60 s is a note that it has
  probably stopped. A worker in a container that was just replaced was counted as listening without a word.
- The text under a suggestion starts with "Why:", since it is the AI's reason, and the request asks for a reason that
  says what the suggestion changes in this dataset's text instead of repeating the field's guidelines.
- The README says that CKAN's own form already has the landing page field (as "Source"), that in a ckanext-scheming
  schema it is recommended by default unless the schema names its recommended fields (then `url` goes among them), and
  names ckanext-field-levels only as an unpublished companion.

### Fixed

- When the AI service limits the calls (429) or is overloaded (503) and a worker waits to try again, the panel says so
  ("The AI service asked us to wait. Trying again in 15 s…"), also when the AI reads the landing page and for a request
  queued behind the waiting one, instead of standing on "Waiting for its turn with the AI…". The job status carries
  `retry_in` for that. A read of the landing page made when the form opens no longer writes a status text.
- With ckanext-field-levels on, the setup check now says when the landing page field is hidden or optional: it asked
  field-levels with the field's name instead of the schema's field, which always failed quietly.

## [0.3.3] - 2026-12-02

### Changed

- The panel's *How it works*, the help page and the README say that suggestions also start by themselves when a field the AI looks at,
  the landing page among them, is changed and left, in a new dataset's form too.
- The README says that `ai_metadata_read_landing_page` needs `url` also with `id`, that `license_missing` checks only
  a licence field the schema has, where the install lines go in ckan-docker's `ckan/Dockerfile`, and the plugin order
  with ckanext-ai-translation. Its upgrade steps say that the example schema of ckanext-ai-translation holds only the
  fields that extension needs.
- The README starts the worker in ckan-docker from a file in `ckan/docker-entrypoint.d/`, so it starts with every new
  container (also after a rebuild) and again if it stops; `docker compose exec` is left for a quick try.

## [0.3.2] - 2026-12-01

### Changed

- The README says, for CKAN's Docker images, to set a fixed `SECRET_KEY` in `.env` (else keys entered on the AI
  settings page can no longer be read after a rebuild) and to run `doctor` once the container is up. Without a worker, raising uWSGI's limit is not enough behind
  ckan-docker's nginx, which stops at 60 seconds unless `proxy_read_timeout` is raised too; in ckan-docker the worker is started inside the CKAN container (the Compose service example
  had an incomplete `ckan.ini` there).
- The README says how to install in CKAN's Docker images (in `ckan/Dockerfile`, as `ckan-sys`, with `envvars` last in
  `CKAN__PLUGINS`), uses `$CKAN_INI` in its commands, and says that suggested keywords are added to the ones there.
- The README links a short video of the extension at the top.

### Fixed

- The worker command starts on CKAN 2.11 too: rq 1.16 there calls the worker's time to live `default_worker_ttl` and
  refused `worker_ttl` ("unexpected keyword argument"). The name is now taken from the installed rq.
- The reading of a landing page is capped (summary 1,000 characters, coverage and update frequency 300, at most 12
  contents, 15 keywords and 6 notes of 200 characters each). A model caught in a loop had written one field as 23,497
  characters of repeated text, and all of it went into every review of the dataset.

## [0.3.1] - 2026-11-29

### Changed

- The README and the package description put the AI suggestions first, ask early for a landing page (what the AI has
  most to go on), and say that ckanext-ai-connector is a separate extension with its own plugin, installed with this
  one or kept if already installed, in the same words as ckanext-ai-translation's README.
- Known limitations asks for reports from AI services other than Gemini and Claude.
- *More fields* in the README starts with why: the portal's own fields, from its schema, ckanext-dcat or another
  extension, can get AI suggestions too; the links to it are named as the section.
- Requires ckanext-ai-connector 0.3 (`>=0.3,<0.4`, was `>=0.2,<0.4`), as ckanext-ai-translation does.

## [0.3.0] - 2026-11-29

### Changed (breaking)

- **Renamed from ckanext-metadata-assistant to ckanext-ai-metadata**, next to ckanext-ai-connector and
  ckanext-ai-translation. Nothing is carried over from the old name, and the names below up to 0.2.1 are the old ones.
  The interface still calls it "Metadata assistant". New names: the package `ckanext-ai-metadata`, the module
  `ckanext.ai_metadata`, the plugin `ai_metadata`, the options `ckanext.ai_metadata.*`, the actions and auth functions
  `ai_metadata_*`, the pages `/ai-metadata/…` and `/ckan-admin/ai-metadata/…`, the commands `ckan ai-metadata …`, the
  consumer `ai_metadata` in ckanext-ai-connector (purposes `review` and `landing_page`), the schema block `ai_metadata:`,
  the queues `ai_metadata` and `ai_metadata_bulk`, the Redis keys `ai_metadata:…` and the translation domain
  `ckanext-ai-metadata`.
- **A new migration history.** `ckan db upgrade -p ai_metadata` creates the table `ai_metadata_review_cache` (migration
  `ai_metadata_001`). The old tables (`metadata_assistant_review_cache`, `metadata_assistant_translation_proposal`,
  `metadata_assistant_alembic_version`; open translation proposals do not carry over) and the old `system_info` rows (`ckanext.metadata_assistant.*`, `ckanext.ai_connector.purpose.metadata_assistant.*`) are not
  read; an installation that ran 0.2 can drop them.
- **The AI needs a signed-in user.** The AI review and the landing page read (the actions and the jobs) refuse an
  anonymous caller even where `ckan.auth.anon_create_dataset` lets anyone create a dataset: an AI request is a paid call
  counted per user. Commands run as the site user. The rule check is unchanged.
- With ckanext-ai-translation's plugin on (its API 1), the catalogue overview also counts its findings about missing and
  outdated translations, and the review uses its source language; without it, the metadata language is
  `ckan.locale_default`. The assistant does not need it.

### Removed (breaking)

- **Translation moved to [ckanext-ai-translation](https://github.com/bjornhagstrom/ckanext-ai-translation).** The
  assistant is metadata review only. Gone: the panel's translate button and its suggestions, the translate action and the
  job kind `translate`, the translations page and its admin tab, the translation half of the instructions page and its
  option, the purpose `translate`, the rule about missing or outdated translations and the `languages` setup check, the
  validators for translation state and ckanext-fluent, the stand-in helper `scheming_missing_required_fields`, the
  commands `propose-translations` and `migrate-multilingual`, the schema block keys `translation_source` and
  `translation_level`, and the example schema `examples/multilingual_migration_schema.yaml`. ckanext-ai-translation has
  all of it under its own names (`ai_translation_*`, schema block `ai_translation`), with its own settings, model, queue,
  limits and proposals table. A schema that names the old validators stops CKAN from starting: install
  ckanext-ai-translation and rename them as the README's "Upgrading from ckanext-metadata-assistant" says.
- **The command `migrate-ai-settings`** and the setup check "AI settings from before": they moved settings kept under
  the old name, which this version does not read.
- The `[ai]` extra, which added nothing since 0.1.0.

### Added

- **AI suggestions for more fields.** Besides title, description, keywords and theme, the AI can suggest values for
  further fields of the schema that the portal turns on, one at a time: on the *Settings* page (*AI suggestions
  for more fields*, a box per field), with `ckanext.ai_metadata.suggest_fields`, or with `ai_suggest` on the field in
  the schema, in that order. Short and long texts and lists of choices written in the schema are supported; the kind
  is read from the schema. The AI gets each field's label, help text, current value and choices; a suggestion outside
  the choices, of the wrong shape, too long or unchanged is dropped on the server. At most 8 fields, 60 choices per
  field and 150 in all. Without further fields the request, the prompt and the cache are as before, except for a
  schema that gives a role to a field of its own (`description_field: abstract` …): its guidance and rule findings now
  go to the AI under the model's names (`notes`), so its prepared reviews are asked for once more.
- **Sensitive fields are pointed out, not blocked:** a field whose name suggests personal data, confidentiality, rights,
  a licence or the law can be turned on, and the page and the setup check say so. `ckanext.ai_metadata.blocked_fields`
  (names or patterns) keeps fields from the AI whatever is turned on.
- **`ckanext.ai_metadata.api` (version 1)** for other extensions: `describe_fields` says how the AI should treat a field
  an extension owns (`kind`, `guidance`, `max_length`, or `never`); it never turns a field on.
- Further fields of three more kinds: fields in several languages (ckanext-fluent; the AI writes the metadata
  language's box), lists of texts (`multiple_text`, at most 20 items) and a time period (a repeating field with `start`
  and `end`, such as ckanext-dcat's `temporal_coverage`; full dates only, never guessed).
- The setup check lists the further fields sent to the AI service, those turned on but left out and why, and those with
  a sensitive name.

### Changed

- **The completeness check names missing and out-of-date translations** when ckanext-ai-translation's plugin is on,
  with that extension's own check (`ai_translation_check`), so both say the same; before, it said "nothing to remark
  on" above a list of missing translations. Only for someone who may edit the dataset;
  without the extension nothing changes.
- The text while a request waits for the AI says so ("Waiting for its turn with the AI…"), not "Waiting for a free place…",
  which editors did not understand.
- The help page says an AI review usually takes up to half a minute, not a few seconds (20–30 s with Claude Haiku).
- The sysadmin pages are called **Metadata assistant** (was *Metadata check*), with the tabs *Catalogue overview*,
  *Settings* (was *Check settings*), *Instructions to the AI* and *AI settings (shared)*. The panel names the further
  fields it may send; the question about unused suggestions lists them; "Use the server defaults" asks first and says
  that it resets the whole page; CKAN's licence box is explained as the editor's choice.
- A suggestion's `field` may be any field the request names (`FieldSuggestion.field` is a string; the answer's schema
  sent to the model lists the request's fields). The panel's note for a list says "The value is chosen in the list in the
  form" instead of naming themes.

### Fixed

- The review action answers a `dataset` that is not an object (a JSON text, a list) with a validation error, not a
  server error.
- **A suggestion used no longer starts a new review** when the editor leaves a field, which replaced the suggestions
  not used yet ("the panel changes by itself"). A theme suggestion is one theme for a plain select (two set it to the
  last one) and is left out when the theme is chosen already; a keyword holds only what CKAN saves in a tag. The AI is
  asked to leave out a suggestion that changes nothing. The status line names a field as the form does.
- **Language codes follow one rule** (`language_codes.py`, the same as ckanext-ai-translation's): `pt-BR` is `pt_BR`;
  `sv_SE` finds `sv`, and `sv` its one regional variant; `pt_PT` and `pt_BR` stay two languages. Labels, the fluent
  form draft (`title_translated-pt-BR`, as ckanext-fluent writes it) and the panel follow it.
- **A field of the schema's own for a role** (`description_field`, `keywords_field`, `title_field`, `theme_field`) gets
  the AI's suggestions. The model answers with the contract's names (`notes`, `tag_string`…), and the suggestions now
  come back under the schema's names, checked as for CKAN's own fields (an unchanged text and keywords the dataset has
  are dropped, Markdown follows the setting); before, the panel found no field for them. The guidance and the rule
  findings the AI gets name the field as the model knows it. The panel is given the fields as a list (name, kind:
  `data-fields`) and writes a suggestion by the field's kind, under its own translated name for the field. Nothing
  changes for a schema that keeps CKAN's names: the same request, prompt and cache. The API's `field` is the schema's
  name, and a suggestion for a role the schema has no field for is dropped.
- The AI's summary, reasons and questions are in the language of the page the editor reads them on, when that is not
  the metadata language; the suggested values stay in the metadata language. A page in the metadata language gets the
  same request, and the same cached reviews, as before. A review kept for one page language is not shown on a page in
  another; `review-all` prepares them in `ckan.locale_default`, so where that is not the metadata language, the
  prepared reviews are made once more.
- The rule check no longer reads the name of a standard in *Conforms to* ("EU Air Quality Directive 2008/50/EC") as an
  address with spaces in it; text with spaces and no `://` is only checked as an address in `url`.
- The panel counts only the suggestions it shows, and with none says so instead of "AI suggestions are ready". The AI
  is asked to name fields by their labels, not by technical names. The settings page says what applies without a value
  set on it.

## [0.2.1] - 2026-11-21

### Changed

- Works with ckanext-ai-connector 0.3 (`>=0.2,<0.4`).
- With ckanext-ai-connector's API 3, the AI settings page names the assistant ("Metadata assistant") over its purposes,
  not by its short name. Older versions of the connector work as before.

## [0.2.0] - 2026-11-20

### Added

- **A model per kind of work:** the review, the translation and the reading of landing pages are the purposes
  `review`, `translate` and `landing_page` of ckanext-ai-connector's API 2, so each can have a model of its own on the AI
  settings page. Prepared reviews and page reads are kept per model. Needs ckanext-ai-connector 0.2.

## [0.1.0] - 2026-11-20

The first public release.

### Added

- **A review panel in CKAN's dataset form.** A rule check without AI (required and recommended fields, themes outside the
  vocabulary, short descriptions, duplicate keywords, a missing licence, address slips, missing or outdated translations,
  and more), under its own heading and run again as the form changes; and, optionally, AI suggestions for the title,
  description, keywords and theme, each applied by the editor or not at all.
- **Translation suggestions** for title, description and keywords into the schema's other languages (ckanext-fluent),
  in the form and in bulk (`propose-translations`), stored as proposals that an editor reads and applies.
- **The portal's own languages:** labels, help texts and theme labels given per language follow the page's language and
  the portal's main language (`ckan.locale_default`), and landing pages are asked for in the metadata's language; no language is
  preferred by default.
- **Landing pages as material:** the portal fetches a public https page itself (or the AI service does, for models that
  can), summarises it once and reuses the summary; a page that was not used says why.
- **Administration pages** for sysadmins: the check settings with a setup check (including the landing page field and
  the AI connection), the instructions to the AI (editable, with a trial on a dataset), a catalogue-wide overview of
  what the rules find, and the translation proposals page for editors.
- **Background jobs and limits** for many editors at once: a worker (`ckan metadata-assistant worker`), queues, limits
  per user and site, and a breaker for a failing AI service; without a worker the requests run in the web request.
- **Commands:** `doctor`, `worker`, `queue`, `review-all`, `propose-translations`, `migrate-multilingual` and
  `migrate-ai-settings`.
- **The AI connection through [ckanext-ai-connector](https://github.com/bjornhagstrom/ckanext-ai-connector)** (`>=0.1,<0.2`),
  shared with other extensions: model, key, own AI server and time limits are set there. A review or translation that
  fails says why (the service busy, too slow, or out of quota).
- English source texts with a Swedish catalogue (`sv`, `sv_SE`).

### Upgrading from a development version

Development versions kept their AI settings under this extension's own names. `ckan metadata-assistant
migrate-ai-settings [--dry-run]` copies them to ckanext-ai-connector once, and `--remove-old` removes the old rows; the
setup check says when something still waits. See the README, "Upgrading from the settings this extension had".

# ckanext-ai-metadata

AI suggestions for better dataset metadata, in CKAN's dataset form. A language model reads the dataset and a page
about it (its landing page, its documentation, or the field where your portal keeps such a page), and suggests a clearer title, description, keywords and themes in the portal's metadata
language. An editor reads every suggestion, changes it if needed and applies it: nothing is saved or published by
itself. A rule check without AI runs alongside the suggestions, and works on its own while no AI service is connected.

**Video (1½ minutes):** [Let AI draft your metadata in CKAN: the metadata assistant](https://youtu.be/_HFiw8rbAcY)

**Give the AI a page to read.** A page about the dataset is what the AI has most to go on. With it, the suggestions
can say what the data contains, what it covers and how often it is updated; without it, the AI has only the texts in
the form and mostly asks the editor questions. Since 0.4.0 the AI does not depend on the landing page (`url`) alone:
you name the fields it looks in, in order (`page_fields`, by default `url documentation`), and it reads the first
address that can be read. A dataset without a landing page has its documentation read; a portal that keeps the page
in a field of its own names that field; the distributions' access addresses can be named too, and are read only when
they answer with a web page. CKAN's own form has the landing page field (as "Source"); with ckanext-scheming, keep it
in your schema and recommended (see [Landing pages](#landing-pages-1) and [Which page is read](#which-page-is-read)).

The AI connection (service, model, key) is a separate extension,
[ckanext-ai-connector](https://github.com/bjornhagstrom/ckanext-ai-connector), installed with this one (see
[Installation](#installation)). Translating metadata into the portal's other languages is another,
[ckanext-ai-translation](https://github.com/bjornhagstrom/ckanext-ai-translation), which works with this one or on its
own.

Until 0.3.0 the extension was called ckanext-metadata-assistant. Nothing is carried over from it: see
[Upgrading from ckanext-metadata-assistant](#upgrading-from-ckanext-metadata-assistant) and the
[changelog](CHANGELOG.md) for the names that changed.

> **Status: alpha (`0.4.5`).** It is developed against CKAN 2.12, and its test suite runs on
> the newest CKAN 2.10, 2.11.1, the newest 2.11 and 2.12. It has not had a formal security audit, and the database schema may still change
> between 0.x releases. The AI connection has been run against Gemini and Claude models; other services reached
> through LiteLLM, and an AI server of your own, have not been tested against real services (see
> [Known limitations](#known-limitations)). Try it on a test installation first.

## What it does

The extension adds a panel to CKAN's dataset edit form and a few administration pages.

![The review panel in a dataset's edit form: the landing page has been read, the AI's suggestions are ready, and the first, a clearer title, waits for the editor](docs/images/review-panel.jpg)

- **AI suggestions.** A language model reads the title, description, keywords, theme and a page about the dataset,
  and suggests better versions, each next to the text it would replace (see [AI suggestions](#ai-suggestions)). The
  page gives the AI the facts the form lacks; without one, the suggestions rest on the form's texts alone.
- **The page your portal has.** The AI looks for that page in the fields you name, in order: the landing page, the
  documentation, a field of your own schema, or the distributions' access addresses. One page per review, so the cost
  stays that of one page (see [Which page is read](#which-page-is-read)).
  Suggested keywords are added to the ones in the form, never replacing them.
- **Rule check, no AI.** Deterministic checks of the dataset: missing required or recommended fields, a theme that is
  not in the vocabulary, a very short description, duplicate keywords, a missing licence, address slips, and more (see
  [The rule check](#the-rule-check-1)). It runs in the browser form by itself, costs nothing and needs no
  configuration, so the panel is useful before an AI service is connected.
- **Multilingual schemas.** A schema with ckanext-fluent fields (`title_translated` and so on) is reviewed in the
  metadata language. Translating is [ckanext-ai-translation](https://github.com/bjornhagstrom/ckanext-ai-translation)'s
  (since 0.3.0); with its plugin on, the catalogue overview also counts its findings about missing and outdated
  translations (see [Multilingual schemas](#multilingual-schemas)).
- **Administration.** For sysadmins: the AI connection and keys, the instructions given to the AI, a catalogue-wide
  overview of what the rules find, and a worker setup for many editors at once.

### The standing principle: an editor approves everything

Every text the AI suggests must be read and applied by a person. This is how the code works:

- The AI actions only *return* suggestions. They never call `package_update`, `package_patch` or any other write.
  The edit form puts a suggestion into a form field when the editor presses *Use suggestion*; the dataset changes
  only when the editor saves the form as usual.
- The extension also stores AI *results* (not metadata): the latest review per dataset in a cache table. See
  [Data handling](#data-handling).

![One suggestion up close: the proposed description, with what it adds marked, can be edited before the editor uses it with the button](docs/images/ai-suggestion.jpg)

## Requirements and compatibility

- **CKAN 2.10, 2.11 and 2.12.** It is developed against 2.12 and used there; the test suite runs on the newest 2.10,
  2.11.1, the newest 2.11 and 2.12 (continuous integration). The CKAN project itself no longer supports 2.10 (no
  security fixes since 2.12 was released); run its newest patch release. The optional extensions the assistant works
  with (link-check, ai-translation and others) may not support 2.10. Earlier CKAN versions are not supported.
- **Python 3.10 or newer** (`python_requires` in `setup.py`). It has been run on Python 3.14; other versions have not
  been tested.
- **PostgreSQL**, as required by CKAN: the extension adds one table.
- **Redis**, which CKAN already requires: used for the background job queue, the limits across workers and the
  landing page cache. Without a reachable Redis the extension still works, runs AI requests inside the web request,
  and applies no limits.
- Installed with the extension: [ckanext-ai-connector](https://github.com/bjornhagstrom/ckanext-ai-connector) 0.4
  (0.3 works too: `>=0.3,<0.5` while its API may still change; see [Installation](#installation)), which brings LiteLLM and
  `cryptography`, and `pydantic>=2,<3`. CKAN itself provides the other libraries the code imports (Flask, Click,
  Babel, PyYAML, requests, Redis and RQ). LiteLLM brings many dependencies of its own, so install into a test
  environment first and run `pip check`.
- **The `ai_connector` plugin** must be in `ckan.plugins` for the AI features (the rule check works without it, and the
  setup check says what is missing).
- **Optional, detected at runtime:**
  - [ckanext-scheming](https://github.com/ckan/ckanext-scheming): the rule check reads your dataset schema from it.
    Without it the check uses CKAN's own fields.
  - [ckanext-fluent](https://github.com/ckan/ckanext-fluent): multilingual fields; a fluent form is reviewed in the
    metadata language.
  - [ckanext-ai-translation](https://github.com/bjornhagstrom/ckanext-ai-translation) (plugin `ai_translation`, its API 1):
    the catalogue overview counts its translation findings, the completeness check names a dataset's missing or out-of-date
    translations (to someone who may edit it), and its source language is the metadata language.
  - ckanext-link-check (plugin name `link_check`; not yet on PyPI, install it from a checkout or wheel): adds the latest
    link check results to the review, and enables the optional live address check.
  - `actor_registry`, `data_service_registry` and ckanext-dcat fields (`hvd_category`, `access_services`): only some
    rules look at them, and only if they exist (see the rule table).

## Installation

Install it into the same Python environment as CKAN:

```console
pip install ckanext-ai-metadata
```

This also installs [ckanext-ai-connector](https://github.com/bjornhagstrom/ckanext-ai-connector) 0.4, a separate
extension with its own plugin (`ai_connector`), settings page (`/ckan-admin/ai`) and README. It holds the AI
connection (service, model, key, time limits, the call itself) that the AI extensions share, so the model and key
are set once for all of them. If 0.3 is already installed, for example with ckanext-ai-translation, pip keeps it; `pip install -U
ckanext-ai-connector` gives 0.4, with daily limits.

or from a checkout of the source:

```console
pip install .                # as above
pip install -e .             # editable, for working on the extension
```

The wheel contains everything the extension needs at runtime: templates, JavaScript and CSS (including a bundled
CodeMirror), the compiled Swedish catalogues and the database migrations. Nothing has to be compiled after installing.

Then:

1. Add both plugins to `ckan.plugins` in your CKAN configuration file (the rule check works without `ai_connector`,
   the AI suggestions do not):

   ```ini
   ckan.plugins = ... ai_connector ai_metadata
   ```

   Neither needs a particular position in the list. With ckanext-ai-translation, `ai_connector` is listed once:
   `ckan.plugins = ... ai_connector ai_metadata ai_translation fluent scheming_datasets ...`. With
   CKAN's Docker images, keep `envvars` last (see [With CKAN's Docker images](#with-ckans-docker-images)).

2. Create the extension's tables:

   ```console
   ckan -c $CKAN_INI db upgrade -p ai_metadata
   ```

   The plugin keeps working if the tables are missing (the AI request and the cache check answer instead of failing),
   but prepared reviews need them, and the setup check reports the missing tables.
   CKAN's Docker images run `db upgrade` for the plugins when the container starts, so there this step only
   confirms.

3. Restart CKAN. Editors now see the review panel
   on the dataset form, and sysadmins find **AI settings** (ckanext-ai-connector) and **Metadata assistant** in the
   administration area (`/ckan-admin`).

4. Check the setup. This calls no AI service and never shows a key:

   ```console
   ckan -c $CKAN_INI ai-metadata doctor
   ```

   The same list is at the top of the *Settings* page (`/ckan-admin/ai-metadata/check`) and is returned by
   the action `ai_metadata_status`. `doctor` exits with status 1 if any check is an error.

5. Set a model and an API key on ckanext-ai-connector's page `/ckan-admin/ai` (see [AI suggestions](#ai-suggestions)),
   and, with ckanext-scheming, make the landing page a recommended field (see [Landing pages](#landing-pages-1)).
   Something not working?
   See [TROUBLESHOOTING.md](TROUBLESHOOTING.md): every message, its cause and what to do.

Without an AI model configured, the panel's rule check works, and the AI step reports that the model is missing from
the configuration.

### With CKAN's Docker images

In [ckan-docker](https://github.com/ckan/ckan-docker), install the package in `ckan/Dockerfile`, anywhere after its
`FROM` line (the end of the file is fine). The image runs as the user `ckan`, but its Python packages belong to
`ckan-sys`, so switch user for the install (pin LiteLLM too, see ckanext-ai-connector's README):

```dockerfile
USER ckan-sys
RUN pip3 install --no-cache-dir "ckanext-ai-metadata==0.4.5" "litellm==1.113.2"
USER ckan
```

Add the plugins in `.env`, before `envvars`, which stays last (CKAN lets the plugins read the configuration in reverse
order, and `envvars` must copy the environment into it before the others read it; for ckanext-scheming, an `envvars`
earlier in the list means that no schema is loaded):

```env
CKAN__PLUGINS="image_view text_view datatables_view datastore datapusher ai_connector ai_metadata envvars"
```

Then rebuild the image and recreate the container (`docker compose up -d --build ckan`). Options go in `.env` as
`CKANEXT__AI_METADATA__...`; one that does not begin with `CKAN` gets the prefix `CKAN___`
([ckanext-envvars](https://github.com/okfn/ckanext-envvars)).

**Set a fixed `SECRET_KEY`.** The image writes a new, random `SECRET_KEY` into `ckan.ini` in every new container, and
it applies unless the environment gives one (ckanext-envvars puts that one before the file's). API keys entered on
ckanext-ai-connector's settings page are encrypted with a key derived from it, so without a fixed one they can no longer
be read after a rebuild (and everyone is logged out). Put a long random value in `.env`, once, and keep it:

```env
CKAN___SECRET_KEY=<a long random value>
CKAN___WTF_CSRF_SECRET_KEY=<another long random value>
```

`doctor` reads `ckan.ini`, which the image completes while the container starts: run it once the container is up (a
"SECRET_KEY: Missing value" right after the start means it was too early).

For the background worker in these images, see [Many editors at once](#many-editors-at-once-background-jobs).

### Upgrading from ckanext-metadata-assistant

0.3.0 is a new package under a new name, and reads nothing the old one stored.

1. `pip uninstall ckanext-metadata-assistant`, then `pip install ckanext-ai-metadata`, and for translation also
   `pip install ckanext-ai-translation`.
2. In `ckan.plugins`, replace `metadata_assistant` with `ai_metadata` (and add `ai_translation` before `fluent` for
   translation). Rename the options `ckanext.metadata_assistant.*` to `ckanext.ai_metadata.*`; the translation options
   are ckanext-ai-translation's.
3. In a schema from 0.2, rename the validators: `metadata_assistant_fluent_from_core`, `…_fluent_to_core`,
   `…_fluent_tags_strip` and `…_fluent_tags_output` become `ai_translation_fluent_from_core`, `…_fluent_to_core`,
   `…_fluent_tags_strip` and `…_fluent_tags_output`, and `metadata_assistant_translation_state` becomes
   `ai_translation_state`. The schema block `metadata_assistant:` becomes `ai_metadata:`, and its translation keys
   `translation_source` and `translation_level` become `ai_translation: {source, level}`.
4. `ckan -c $CKAN_INI db upgrade -p ai_metadata` (and `-p ai_translation`).
5. Set again what was saved on the pages in 0.2: on the *Settings* page Markdown, the address check, reading the
   landing page and reading it when the form opens (`markdown`, `check_addresses`, `landing_page_fetch`,
   `read_page_on_open`; unset they are back at their defaults), the instruction to the AI, and on `/ckan-admin/ai`
   any model of its own for the purposes (the consumer is now `ai_metadata`).
6. A worker started as `ckan metadata-assistant worker` is now `ckan ai-metadata worker` (queues `ai_metadata` and
   `ai_metadata_bulk`); with `jobs = on` and no worker, requests wait in the queue. The example schema
   `ckanext.metadata_assistant.examples:multilingual_migration_schema.yaml` is gone: use
   `ckanext.ai_translation.examples:fluent_schema.yaml`, which holds only the fields ckanext-ai-translation needs (a
   save in the form empties CKAN's licence, version, author and maintainer when the schema lacks them; see its
   [installation](https://github.com/bjornhagstrom/ckanext-ai-translation#installation)).

The old tables (`metadata_assistant_review_cache`, `metadata_assistant_translation_proposal`,
`metadata_assistant_alembic_version`) and `system_info` rows are not read, and can be dropped. Open translation
proposals in them do not carry over: make new ones with `ckan ai-translation propose`.

## Configuration

Set options in the CKAN configuration file, or with CKAN's environment variables (for example
`CKANEXT__AI_METADATA__MARKDOWN` for `ckanext.ai_metadata.markdown`). All options start with
`ckanext.ai_metadata.`.

Options marked **UI** can also be changed by a sysadmin on the administration pages. A value saved there is stored in
the database with CKAN's `config_option_update`, applies at once in every worker without a restart, and goes before
the server's value. Only values that differ from the server's are saved, and *Use the server's configuration* removes
them. Options not marked **UI** are read from the server's configuration only.

### The rule check

| Option | Default | Meaning |
|---|---|---|
| `profile` | `auto` | Which schema the rule check uses: `auto`, `schema_file`, `scheming` or `ckan_core` (see [Profiles](#profiles-which-schema-is-used)). |
| `schema_file` | none | Path to a ckanext-scheming schema YAML file. The file is read once per process: restart CKAN after changing it. |
| `markdown` (UI) | `auto` | `auto`, `on` or `off`. Whether descriptions are Markdown. `auto` follows the schema (a Markdown form snippet on the description field). Off tells the AI to write plain text and turns any Markdown that comes back into plain text. |
| `check_addresses` (UI) | `off` | `on` lets the panel ask ckanext-link-check about an address the editor has just typed or changed. Needs the `link_check` plugin; has no effect without it. See [Checking the addresses](#checking-the-addresses). |
| `suggest_fields` (UI) | none | Other fields the AI suggests values for, by name (`frequency provenance`), or `none`. When not set, the fields marked `ai_suggest` in the schema. See [More fields](#more-fields). |
| `blocked_fields` | none | Fields never sent to the AI (see [More fields](#more-fields)), by name or pattern (`*personal* access_rights`), whatever is turned on. Nothing is blocked by default. The built-in fields (title, description, keywords, theme) are always sent. |

### The AI connection

The connection (model, key, own AI server, time limits) is set in [ckanext-ai-connector](https://github.com/bjornhagstrom/ckanext-ai-connector), under
`ckanext.ai_connector.*`, and on its page *AI settings* (`/ckan-admin/ai`). The model must be able to answer with structured
JSON (`response_format` of type `json_schema`).

### The instructions to the AI

| Option | Default | Meaning |
|---|---|---|
| `ai_review_instructions` (UI) | built-in text | The instruction given to the AI for a review, at most 12000 characters. Saved on the *Instructions to the AI* page. |

### Landing pages

| Option | Default | Meaning |
|---|---|---|
| `landing_page_fetch` (UI) | `auto` | Who fetches a dataset's landing page: `auto` (the portal first, then the AI service if the portal cannot read the page), `own` (the portal only), `provider` (the AI service only). See [Landing pages](#landing-pages-1). |
| `read_page_on_open` (UI) | `on` | When an editor opens a dataset that has an https address of a page about it (the first of `page_fields`), read the page in the background so the suggestions come sooner. **This is one AI call for every page not read recently, also when the editor never asks for suggestions.** Set `off` to avoid that, and on a site with few web processes and no worker. |
| `page_fields` (UI) | `url documentation` | The fields the AI looks in for a page about the dataset, in order; the first address that can be read is read, one page per review. `access_url` (the distributions' access addresses) only when named, and only web pages. See [Which page is read](#which-page-is-read). |
| `landing_page_cache_hours` | `6` | How long the reading of a page is kept in Redis, per address. `0` turns the cache off. |
| `page_user_agent` | `ckanext-ai-metadata/1.0 (+<ckan.site_url>)` | The User-Agent the portal sends when it fetches a landing page. |

### Background jobs and limits

| Option | Default | Meaning |
|---|---|---|
| `jobs` | `auto` | `auto` queues an AI request when a worker is listening and otherwise runs it in the web request; `on` always queues; `off` never does. |
| `ai_max_concurrent` | `4` | Most AI calls at the same moment, across all workers. `0` is no limit. |
| `ai_max_per_minute` | `0` | Most AI calls per minute, across all workers. Set it to your provider's tier. `0` is no limit. |
| `ai_max_jobs_per_user` | `3` | Most queued or running requests per user. `0` is no limit. |
| `ai_max_per_user_per_day` | `0` | Most requests per user per day (UTC). `0` is no limit. |
| `ai_retry_pauses` | `5 15 45` | Seconds to wait before each new try after a rate limit or an overloaded service (space or comma separated); meanwhile the panel says that the AI service asked us to wait. Inside a web request there are no pauses. |
| `ai_breaker_failures` | `5` | Failures within a minute that open the circuit breaker. `0` turns the breaker off. |
| `ai_breaker_seconds` | `30` | How long all calls stop while the breaker is open. |
| `ai_slot_wait_seconds` | `120` | How long a worker waits for a free place before giving up. Zero inside a web request. |

The limits apply to every request that calls an AI service: queued, run in the web request when no worker listens, and
the synchronous actions `ai_metadata_ai_review_dataset` and `ai_metadata_read_landing_page`.

The extension also reads CKAN's own `ckan.site_url`, `ckan.site_title` (sent to the AI as the catalogue's name) and
`ckan.locale_default` (the metadata language when the schema does not say).

## The rule check

![The rule check in the panel, without AI: a keyword given twice and a description that is too short](docs/images/rule-check.jpg)

The rule engine (`ckanext.ai_metadata.rules`) takes a dataset (the shape of `package_show`) and a *profile*
and returns findings: a severity (`error`, `warning` or `info`), a stable code, a message in the page's language and
the field it concerns. It has no network access and changes nothing. Individual rules cannot be switched off; only the
thresholds below can be changed, through the schema.

| Code | Severity | What it says |
|---|---|---|
| `required_field_missing` | error | A field with `required: true` (or `fluent_required_language`) has no value. |
| `recommended_field_missing` | warning | A recommended field has no value. |
| `theme_not_in_vocabulary` | error | A theme value is not one of the schema field's `choices`. Only when the field has `choices` in the schema. |
| `duplicate_keywords` | warning | The same keyword twice. |
| `keywords_not_separated` | warning | A single keyword of five or more words (a phrase typed without commas). |
| `few_keywords` / `many_keywords` | info | Exactly one keyword; more than 15 keywords. |
| `description_repeats_title` | warning | The description equals the title. |
| `description_too_short` | warning | Fewer words than `min_description_words` (default 8). |
| `description_could_be_longer` | info | Fewer words than `description_tip_words` (default 25). |
| `license_info_in_wrong_field` | warning | A well-known licence link (Creative Commons, Open Data Commons, EU licence vocabulary) in the description while the licence field is empty. Like `license_missing`, only when there is a licence field. |
| `license_missing` | warning | No licence, when there is a licence field (`license_id` in the schema, or the one named by `license_field`) that the schema does not already recommend or require. With neither, nothing is checked. |
| `title_looks_like_a_file_name` | info | A title in capitals, ending in a file extension (`.csv`, `.xls`, `.xlsx`, `.json`, `.zip`, `.shp`, `.xml`, `.geojson`) or containing an underscore. |
| `description_contains_html` | info | HTML tags in a description that is not Markdown. |
| `no_resources` | warning | A saved dataset that lists no resources. Never raised for an unsaved form draft. |
| `link_has_spaces`, `link_without_scheme` | warning | A space in an address, or an address without `http://` or `https://`. |
| `link_not_secure` | info | A plain `http://` address (not asked of `conforms_to` links). |
| `link_forwards`, `link_broken` | warning | What ckanext-link-check found at its latest run: an address that forwards (with the better address) or does not work. Only with `link_check` installed and only for addresses still in the dataset. |
| `link_forwards_now`, `link_use_https_now`, `link_forwards_unclear`, `link_broken_now` | warning or info | The same from a live check of an address just typed. Only with `check_addresses = on`. |
| `api_without_service` | warning | A distribution that looks like an API (format, address or specification link) but has no data service. Needs a resource field `access_services` in the schema. |
| `service_on_file` | info | A data service on a distribution whose address looks like a plain file. |
| `hvd_licence` | error | A dataset with `hvd_category` set must have the licence CC0 or CC BY 4.0. |
| `hvd_service_without_contact` | error | A dataset with `hvd_category` and a data service needs a contact point for the service. |

The address fields that are checked are `url`, `conforms_to` and `documentation` on the dataset, and `url`,
`access_url`, `download_url`, `conforms_to` and `documentation` on resources. The data service, high-value-dataset
and `access_services` rules follow DCAT-AP conventions as implemented by ckanext-dcat, and only apply if the schema
uses those fields.

The rule check also runs on its own, without a browser: `GET /dataset/<id>/ai-metadata/review` returns the
findings as JSON, and the action `ai_metadata_review_dataset` does the same.

### Profiles: which schema is used

The profile is not tied to any particular schema. It is built from a ckanext-scheming schema, and
`ckanext.ai_metadata.profile` chooses which one:

| Mode | What is used |
|---|---|
| `auto` (default) | The file in `schema_file` if set, else the schema ckanext-scheming has loaded, else `ckan_core`. |
| `schema_file` | The file in `schema_file`. An error that says what is missing if the option is not set. |
| `scheming` | The dataset schema ckanext-scheming has loaded. An error if there is none. |
| `ckan_core` | CKAN's own fields (title, description, tags, licence, source, maintainer, maintainer email), for a portal without a schema. |

What is particular to a catalogue goes in an optional top-level `ai_metadata:` block in the schema, never in
this extension. All keys are optional:

| Key | Meaning |
|---|---|
| `name` | The profile's name, shown with each finding. |
| `recommended_fields` | Fields that should have a value. Without it: fields with `field_level: recommended`, else `notes`, `tag_string`, `license_id` and `url` where the schema has them. |
| `theme_field`, `keywords_field`, `license_field`, `title_field`, `description_field` | Which fields play those roles. Defaults: `theme`, `tag_string`, `license_id`, `title`, `notes` where present. |
| `min_description_words`, `description_tip_words` | The thresholds for the two description rules (8 and 25). |
| `guidance_markers` | Strings that end a help text's instruction: what follows is a note for the editor, not for the AI. |
| `markdown` | `true` or `false`: whether descriptions are Markdown. Without it, the description field's form snippet decides. |
| `baseline_guidance` | `false` leaves out the built-in guidance (below) for fields whose help text says nothing. |

The field help texts in the schema are given to the AI as the catalogue's guidelines for each field, so the AI and
the editor work from the same text. For a field without a help text, a short built-in baseline of guidance (written for
any catalogue) is used. When a label or help text is given per language, the one in the page's language is shown to the
editor, and the one in the portal's main language (`ckan.locale_default`) is given to the AI; else English, else the
first one.

A multilingual field (ckanext-fluent: a name ending in `_translated`) stands for the core field it holds: its label and
help text are those of `title`, `notes` and so on, and `fluent_required_language` makes the core field required. Which
languages to translate into, and whether a translation is missing or out of date, is ckanext-ai-translation's (its own
`ai_translation:` block and validators); see [Multilingual schemas](#multilingual-schemas).

## AI suggestions

The AI part reviews title, description, keywords and theme, and the other fields the portal turns on (see
[More fields](#more-fields)). A suggestion's `field` is the schema's name of the field: for the four built-in ones the fields that play those
roles (`title_field`, `description_field`, `keywords_field`, `theme_field`; by default `title`, `notes`, `tag_string`,
`theme`). Themes, and the values of any list, are only chosen from the schema's choices: a theme field without
`choices` in the schema (ckanext-dcat's `dcat_ap_full`, or choices from a `choices_helper`) gets no theme suggestion. The AI never decides about
confidentiality, personal data, classification, legal basis, licence or whether something may be published: its
instruction says so, and a review adds nothing about the licence.

### More fields

Most portals have fields beyond CKAN's title, description, keywords and theme: from their own schema
(ckanext-scheming), from ckanext-dcat (such as `frequency`, `provenance`, `temporal_coverage` and `hvd_category`) or
from another extension that adds fields to the form. The AI can suggest values for these too, from the dataset's texts and
its landing page, so the editor gets help also with the fields that are easy to leave empty.

Nothing is on until the portal turns it on, one field at a time, in one of three ways (the first that says something
applies):

1. **The *Settings* page of the Metadata assistant** (*AI suggestions for more fields*): a list of the schema's fields with a box to tick.
2. **The server's configuration:** `ckanext.ai_metadata.suggest_fields = frequency provenance` (or `none`), for a
   schema you do not own, such as ckanext-dcat's.
3. **The schema:** `ai_suggest: true` on the field, or a mapping when something needs saying:

   ```yaml
   - field_name: frequency
     preset: select
     ai_suggest: true
   - field_name: provenance
     ai_suggest: {kind: long_text, max_length: 2000, guidance: "How the data was collected ..."}
   ```

What the AI can do with a field is read from the schema: a list of choices (`select`, `radio`, `multiple_select`,
`multiple_checkbox`, with `choices` in the schema) is a choice, a Markdown or text area box is a long text, a plain box
a short text. The field's help text is the AI's guideline, as for the built-in fields. Further kinds:

- **A field in several languages** (ckanext-fluent: `fluent_text`, `fluent_markdown`, `fluent_core_translated`, or a
  `fluent_*` form snippet): the AI gets its text in the metadata language and suggests in that language; the panel
  writes into that language's box (`provenance-sv`); a field with no box for the metadata language gets no suggestion
  written into another language's box (the first box is used only when the metadata language is unknown). The other languages are
  ckanext-ai-translation's.
- **A list of texts** (`multiple_text`): the AI suggests the whole list, at most 20 short plain texts; the panel fills
  the list's boxes and adds or takes away boxes. In the edit box, one item per line.
- **A time period**: a repeating field with `start` and `end` (ckanext-dcat's `temporal_coverage`). The AI suggests one
  period, full dates YYYY-MM-DD or an open end, only when the material states it; the panel writes the first period's
  date boxes. Changed in the form, not in the panel.

Not supported: lists whose choices come from a helper (`choices_helper`: they are read from the database and may hold
names of people), single dates, addresses, JSON, other repeating fields, lists in several languages (`fluent_tags`)
and fields with no box in the form. A
field with a form snippet of its own can say what it is with `ai_suggest: {kind: text}`. At most 8 fields, 60 choices
per field and 150 in all; a field over the limits is left out, and the setup check says so.

**Sensitive fields are pointed out, not blocked.** The schema's licence field, and a field whose name suggests
personal data, confidentiality, rights, a licence or the law (`personal`, `confidential`, `classification`, `secrecy`, `rights`, `legal`,
`legislation`, `license`) can be turned on: whether its values may go to the AI service is for the portal to judge
(where the service runs, the agreement with it, the law that applies), and an AI server of your own changes the
answer. The page and the setup check point such a field out. To keep fields from the AI whatever is ticked, list them
in `ckanext.ai_metadata.blocked_fields`. The instruction still tells the AI not to *decide* such matters.

The suggestions appear in the panel like the others, are written into the form only when the editor uses one, and are
saved with the form. A change in such a field starts a new review, as for the built-in fields.

**For other extensions.** An extension that adds fields can say how the AI should treat them, when the schema alone
does not say enough, with `ckanext.ai_metadata.api` (version 1). It never turns a field on:

```python
try:
    from ckanext.ai_metadata import api as ai_metadata
except ImportError:
    ai_metadata = None

if ai_metadata is not None:
    ai_metadata.describe_fields({
        "hvd_category": {"kind": "multiple_choice", "guidance": "The high-value dataset category, if any."},
        "internal_note": {"never": True},
    })
```

The properties are `kind` (`text`, `long_text`, `choice`, `multiple_choice`, `multiple_text` or `period`; a field's
own kind cannot be changed into another sort, e.g. a list into a text), `guidance`, `max_length` and `never` (the AI
never gets the field). The portal's schema
(`ai_suggest`) goes before what an extension says.

### Connecting a model

Set a model and an API key in ckanext-ai-connector, either in the server's configuration (`ckanext.ai_connector.model`,
`ckanext.ai_connector.api_key_env`) or on its *AI settings* page (`/ckan-admin/ai`, sysadmins only; the old address
`/ckan-admin/ai-metadata` leads there). The page also has *Test the connection*, which makes one short call with
the values in the form, without saving them.

The assistant does two kinds of work, and each can have a model of its own: *Metadata review* and *Reading landing
pages* (the purposes `review` and `landing_page`). They are set under *Models for different purposes* on the same page; a
purpose without a model of its own uses the default model. A cheaper model for reading pages and a stronger one for the
review is a typical choice. Prepared reviews and page readings are kept per model, so changing a model does not reuse
what another model made. (Translation, from 0.3.0 ckanext-ai-translation's, has a purpose of its own there.)

The model field suggests text models from LiteLLM's own catalogue (shipped with the package) for the services whose
key is set; the field stays free text, because the catalogue lags behind new models.

The model's prefix decides what the model can do with a landing page:

| Model prefix | Page handling |
|---|---|
| `gemini/` | The portal's own fetch, or the model reads the page itself; without a stored reading, a review may also hand the model the page (the review's model then reads it, also when *Reading landing pages* has a model of its own). |
| `anthropic/` | The portal's own fetch, or the model reads the page itself (in a call of its own, never inside a review). |
| anything else | The portal's own fetch only. |

Whether a model can read pages is ckanext-ai-connector's `page_read` capability; how it is done (Google's URL Context,
Anthropic's web fetch) is that extension's detail.

### API keys

The keys are ckanext-ai-connector's: where they come from (an environment variable from an allowlist, or entered on its page
and stored encrypted), what the page shows of them and how they are protected is described in its README. This extension
never reads, stores or shows a key.

### Your own AI server

An organisation with its own server (vLLM, Ollama, LM Studio or similar) can use it so that nothing leaves its network:

1. Set the address in the server's configuration: `ckanext.ai_connector.api_base` (or `CKANEXT__AI_CONNECTOR__API_BASE`). It
   cannot be changed in the interface, on purpose: an address a sysadmin could change would receive every key.
2. Write the model with the right LiteLLM prefix on the AI page. For a server that speaks the OpenAI protocol (vLLM,
   LM Studio): `openai/<model name>`, with `/v1` at the end of the address (for example `http://llm.internal:8000/v1`).
   For Ollama: `ollama_chat/<model>` and an address such as `http://host:11434`. For vLLM there is also
   `hosted_vllm/<model>`. Details belong to LiteLLM:
   [OpenAI-compatible servers](https://docs.litellm.ai/docs/providers/openai_compatible),
   [vLLM](https://docs.litellm.ai/docs/providers/vllm) and [Ollama](https://docs.litellm.ai/docs/providers/ollama).
3. `api_key_env` must still be set to a name (the connection refuses an empty name), but **no key is needed** when an
   address is set: a placeholder is sent only when no key is found. A key entered on the AI page is used first, then the
   environment variable that `api_key_env` names; if that variable exists on the server, its value is sent to your own
   AI server. Point `api_key_env` at an unused name (or an empty variable) when your server needs no key. If it wants
   one, enter it on the AI page like any other.
4. The server must be able to answer with structured JSON (`response_format: json_schema`), or the review fails. Not
   every model can, and it cannot be seen in advance: try *Test the connection* and a real review.
5. Your own model has no page fetch of its own: the portal fetches landing pages itself. Pages on an internal network
   are never read (see [Landing pages](#landing-pages-1)).

This has been tested end to end against a simulated OpenAI-compatible server (the address is followed, the model name
is sent without its prefix, a structured answer is requested, no key is needed). It has not been tested against a real
vLLM or Ollama server.

### The instruction to the AI

*Instructions to the AI* (`/ckan-admin/ai-metadata/instructions`) shows the whole instruction for a review, as
plain text a sysadmin can edit. The built-in texts (in English, which the AI follows best) are only
defaults: until something is saved, the default applies (or the server's configuration, if it sets
`ai_review_instructions`). A saved empty text sends no instruction at all. What the
text cannot remove is technical: every request asks for JSON that follows a schema, and carries the material the
instruction refers to (the dataset's texts, each field's help text, the catalogue's and the owner organisation's name,
whether Markdown is allowed, the landing page). With a page goes one rule the text cannot remove either: the form keeps
the place, period and subject it gives, and where the page disagrees, the AI asks the editor. The AI answers in the metadata language: ckanext-ai-translation's source
language when its plugin is on, else `ckan.locale_default`, else English. Its summary, reasons and questions are in
the language of the page the editor reads them on, when that is another one (a review prepared with `ckan ai-metadata
review-all` uses `ckan.locale_default`); the suggested values stay in the metadata language. *Try on a dataset* runs the AI with the texts in the form, without saving
them.

### Landing pages

![The panel's status: the landing page has been downloaded, and the AI's suggestions are ready](docs/images/landing-page.jpg)

**Make the landing page a recommended field.** The page is what the AI has most to go on: with it, the suggestions can
say what the data contains, covers and how often it is updated; without it, the AI has only the texts in the form and
mostly asks the editor. Without ckanext-scheming there is nothing to do: CKAN's own form has the field, as "Source".
With ckanext-scheming, keep a `url` field in the dataset schema. It is recommended by default, unless the schema says
which fields are: then put `url` among them, with `field_level: recommended` on the field (where the schema marks other
fields so), or in `recommended_fields` of the schema's `ai_metadata:` block (see [Profiles](#profiles-which-schema-is-used)). Many
schemas have the landing page as optional (it is in DCAT-AP), and a form that folds optional fields away hides it. (A
portal that sets requirement levels with
[ckanext-requirement-levels](https://github.com/bjornhagstrom/ckanext-requirement-levels) sets `url: recommended`
under `dataset:` in the file named by `ckanext.requirement_levels.file`.) The setup check on the *Settings* page says
when the field is missing or not recommended, and with ckanext-requirement-levels when it is hidden or optional.

#### Which page is read

![The setting on the Settings page: the fields where the AI looks for a page about the dataset, in order, here the default url documentation](docs/images/page-fields.jpg)

The AI reads one page per review: the first address in the fields of `page_fields` (on the *Settings* page, by default
`url documentation`) that can be read. A page that cannot be read (it does not exist, is not public https, or is not a
page) gives way to the next; a limit or a fault of the AI service does not, since the next page would meet the same.
With `landing_page_fetch` = `provider` the service fetches the page, and a page it cannot read counts as a fault of
the service: only an address that is missing or not https gives way. Pages after the first are read by the portal's own
fetch only, and no new page is begun after 120 seconds (40 in a web request). A page read when the form opens is only
the first one.

- `url`: the landing page (CKAN's own field, `dcat:landingPage` in ckanext-dcat).
- `documentation`: the documentation (`foaf:page` in ckanext-dcat's DCAT-AP schemas), when there is no landing page.
- A field of the portal's own: a portal that keeps the landing page elsewhere (one keeps it in an extra `landing_page`)
  names that field, first. Such a field is not exported as `dcat:landingPage` unless the portal's DCAT profile maps it.
- `access_url`: the distributions' access addresses, off unless named. Such an address is as often the service itself
  (an API), so it is read only by the portal's own fetch and only when it answers with a web page (HTML).
- Download addresses and a resource's `url` are files (data), never read.

The panel says which sort of page was read ("Documentation downloaded …"), and the AI is told too. The setup check
lists the fields the AI reads, and warns when a field named in the setting is not in the schema.

If a dataset has such an address and it is a public https address, it can be used as a source of facts.
A page is read once and the reading (a short structured summary, `LandingPageExtract`) is reused: for a few hours
(`landing_page_cache_hours`) and by every later review. Everything on the page is treated as untrusted data and fenced
in the prompt, never as instructions.

- **The portal's own fetch** (`landing_page_fetch` = `auto` or `own`): https only; no address that is not public,
  checked for every hop of a redirect (a name that does not resolve is refused too); at most 5 redirects, 2 MB and 20
  seconds; HTML and text (a response without a content type is also read); no proxy or `.netrc` from the environment; the first 12 000 characters of text are given
  to the AI, and a page with less than 200 characters (it is built in the browser, or is an error page) counts as not
  readable. Then the AI model summarises the text.
- **The AI service's fetch** (`provider`, or `auto` when the portal could not read the page, except for a page that does
  not exist): Gemini's URL Context or Anthropic's web fetch fetch the page on the service's side. Sites sometimes keep
  these fetchers out, which is why the portal's own fetch comes first in `auto`.
- A model with neither capability can only use the portal's own fetch.
- A review request that carries the landing page address but no previous reading lets a `gemini/` model fetch the page
  itself with URL Context, whatever `landing_page_fetch` says; `landing_page_fetch` governs the separate page-reading
  step the form uses before it asks for a review.
- If the reading fails, the review goes on with the form's own text only, and the panel tells the editor that the page
  could not be read.
- A page read ahead of time (`read_page_on_open`) uses only the portal's own fetch, a 30 second model limit, one such
  reading at a time, and a page that failed is not tried again for ten minutes.

### What data leaves the server, and when

Only the following is sent to the AI service, and only when an AI model is configured:

- **A review:** the title, description, keywords and theme values; the list of allowed themes (address and label);
  the language; the help text of the fields the AI suggests for; the name of the dataset's owner organisation and the
  catalogue's name (`ckan.site_title`); whether Markdown is allowed; the codes (not texts) of rule findings the AI may
  take care of; the instruction; and the page about the dataset (the first of `page_fields` that could be read: the
  landing page, else the documentation, or the field the portal names): the *address* if the service fetches the page
  itself, otherwise the reading of the page. For every other field the portal has turned on (see [More fields](#more-fields)): its name, label, help text,
  current value and, for a list, all its choices (value and label). The setup check lists those fields.
- **A page reading:** with the portal's own fetch, up to 12 000 characters of the page's text; with the service's
  fetch, the address. Only the first page of a reading may go to the service's fetch.
- **The connection test:** one fixed single word.

Only the fields listed above are sent: never data files, resources (except a distribution's access address and its
page, when `page_fields` names `access_url` and the address is a web page) or metadata fields the portal has not turned on. The text is what the editor
wrote and what the landing page contains; nothing filters it for personal data, so do not enter any. Only the portal's server contacts the AI service; the
editor's browser talks to CKAN only. The portal itself makes an outbound request to the address of a page about the dataset (a
landing page, documentation or, when named, a distribution's access address; the portal's own fetch, with the
protections above). With `ckanext.ai_connector.api_base` set, the AI calls go to your own server
instead of an AI company.

When it happens:

- **When an editor asks:** pressing the AI button or *Get new suggestions*.
- **Automatically in the form** (a new dataset too): when the editor leaves a field the AI looks at (title, description,
  keywords, theme, the landing page, and the other fields turned on) and its text has changed since the last review, the panel starts a review by itself, after a short delay.
  Nothing is changed in the form by this; the suggestions appear in the panel.
- **When the form opens**, if `read_page_on_open` is on: the page about the dataset is read (the first of `page_fields`).
- **Without an editor present:** `review-all` sends the datasets' texts to the AI for every dataset it processes and
  reads their pages (the first of `page_fields` that can be read). Private datasets are included unless `--public-only`
  is given. These are paid calls: start with a small `--limit`.

Every AI call is a paid call at your provider. The limits above, the caches and `--dry-run` options exist to keep that
under control.

### The AI work in code

`ckanext.ai_metadata.llm.assistant.MetadataAI` asks the shared client (`api.client("ai_metadata")` of
ckanext-ai-connector) for the review and the readings of a landing page; its prompts are in `prompts.py` and
the shapes of the answers in `contracts.py`. There is no adapter registry of its own any more: another AI service is
reached through LiteLLM's model names, or through an own server (`api_base`). Failures are raised as `ProviderError`,
`ProviderConfigurationError` or `ProviderResponseError` (ckanext-ai-connector's errors under this extension's names), and
their messages are shown to the editor, so they never contain secrets or request data.

## Many editors at once: background jobs

An AI request takes seconds (a review) to minutes (reading a landing page). Run inside the web request it holds one web
worker for all that time, so a few editors working at once can block the site. With a **job worker**, the web request
only checks access and queues the request, and a separate process does the slow part.

**Without a worker, check the web server's time limits.** CKAN's Docker images run uWSGI with `--harakiri 50` (their
environment sets `UWSGI_HARAKIRI=50`), which ends a request after 50 seconds, and a review that reads a landing page can
take longer. Raising it (for example `UWSGI_HARAKIRI=200`) is not enough behind a proxy with a limit of its own: nginx, as
in ckan-docker, gives up after 60 seconds unless `proxy_read_timeout` is raised too. A worker avoids both.

- **Nothing to configure for a small site.** With `jobs = auto` (default), requests are queued while a worker is
  listening and otherwise run in the web request. Start a worker and requests are queued; stop it and they run in the
  page again. A worker silent for 90 seconds counts as gone. `jobs = on` always queues (and the setup check reports an
  error if no worker is listening); `off` never does.
- The extension cannot start processes itself. Run the worker as a service, with the same code and environment as CKAN
  (it shares CKAN's database and Redis and has no web interface):

  ```console
  ckan -c $CKAN_INI ai-metadata worker
  ```

  Start as many as your AI service allows at once; `ai_max_concurrent` caps them all. It serves the extension's two
  queues (`ai_metadata` and `ai_metadata_bulk`) and must be started with this command: a worker started
  any other way sends its sign of life too rarely to be counted as listening, so `auto` mode would not queue requests
  for it. Restart workers when CKAN is upgraded.

  **In [ckan-docker](https://github.com/ckan/ckan-docker)**, let the CKAN container start it. ckan-docker copies the
  files in `ckan/docker-entrypoint.d/` into the image, and the image runs each `*.sh` there once the configuration is
  complete (`SECRET_KEY` and more), just before the web server. Add a file such as
  `ckan/docker-entrypoint.d/20_ai_workers.sh`:

  ```sh
  # The AI workers, started with CKAN in every new container; each is started again if it stops.
  (while true; do ckan -c "$CKAN_INI" ai-metadata worker || true; sleep 5; done) &
  # With ckanext-ai-translation too:
  (while true; do ckan -c "$CKAN_INI" ai-translation worker || true; sleep 5; done) &
  ```

  Then rebuild: `docker compose up -d --build ckan`. The workers then start with every new container, also after a
  rebuild, and write to the container's log (`docker compose logs ckan`); a worker that cannot start (its plugin not in
  `CKAN__PLUGINS`, say) shows there as the same error every five seconds. To stop them, remove the file and rebuild. To
  try one without rebuilding: `docker compose exec -d ckan ckan -c /srv/app/ckan.ini ai-metadata worker` (it stops with
  the container). A Compose service of its own with the same image would skip the image's start script and so have an
  incomplete `ckan.ini`. The *Settings* page and `doctor` say whether a worker listens, and how long ago the
  one silent longest showed a sign of life: a worker counts as gone after more than 90 s of silence, so one that died
  with its container is still counted until then, and one silent for more than 60 s (it beats about every 45 s) is
  noted as probably stopped. `ckan -c $CKAN_INI ai-metadata queue` shows the longest silence too.

- **Limits across all workers** (Redis): concurrency, calls per minute, jobs per user, requests per user per day, retry
  pauses after a rate limit or an overloaded service, and a circuit breaker (by default 5 failures within a minute stop
  all calls for 30 seconds, and editors get a clear message at once instead of each waiting for a timeout). See the
  options above.
- **One call serves many.** The reading of a landing page is kept per address in Redis. The latest review of each dataset
  is kept in the database (`ai_metadata_review_cache`) until any of its texts, the guidelines, the instruction or
  the model changes. The reasons are in the page's language, so the kept review is for one page language: a review
  asked for on a page in another language replaces it. *Get new suggestions* always makes a new review.
- **Prepared suggestions.** `ckan -c $CKAN_INI ai-metadata review-all` queues a review for every dataset without a
  current one, on a second queue that workers serve after editors' requests. When an editor opens such a dataset the
  panel shows the prepared suggestions ("Suggestions prepared 10:45") without any AI call. They are prepared with the
  reasons in `ckan.locale_default`, so they are shown on pages in that language. Run it before a training
  session or from cron at night.
- A job's status can be read only by the person who started it and by sysadmins. An answer waits 15 minutes to be
  fetched; a job may run for at most 5 minutes.

## Command line

All commands are `ckan -c $CKAN_INI ai-metadata <command>`:

| Command | What it does |
|---|---|
| `doctor` | The setup check: database tables, AI model, library and key, schema, landing page, guidelines, background work. Calls no AI. Exit status 1 on an error. |
| `worker [--burst]` | Runs queued AI requests. `--burst` stops when the queues are empty. |
| `queue` | The queues, workers listening, calls in progress, limits reached today, breaker state, prepared reviews and the mode. |
| `review-all [--organization X] [--limit N] [--public-only] [--dry-run]` | Queues reviews to have suggestions ready (see above). |

## Multilingual schemas

A schema with ckanext-fluent fields is reviewed in the metadata language: a fluent form posts `title_translated-sv`,
`title_translated-en` and so on, and the review reads the metadata language's text as `title` (falling back to the first
language posted). Suggestions go into that language's input.

Translating is not this extension's any more (0.3.0). [ckanext-ai-translation](https://github.com/bjornhagstrom/ckanext-ai-translation)
has the translation suggestions in the dataset form, proposals for the whole catalogue, the rule about missing and outdated
translations, the validators ckanext-fluent needs (`ai_translation_fluent_*`, `ai_translation_state`), and
`migrate-multilingual`. The two extensions do not need each other. When both are on, the assistant uses
ckanext-ai-translation's public API (`ckanext.ai_translation.api`, version 1 or later) for its source language as the
metadata language and its findings about each dataset's translations in the catalogue overview, and its action
`ai_translation_check` for the same findings in the completeness check of one dataset (only for someone who may edit it).

## Checking the addresses

The rule check looks at the text of the addresses of a dataset (spaces, a missing `http://` or `https://`, plain
`http://`) without asking the network. When ckanext-link-check is installed it also shows what its latest check found
about each address (an address that forwards, with the better address, or one that does not work).

Optionally the panel checks an address the editor has just typed or changed (`check_addresses = on`, or the same setting
on the *Settings* page; off by default). The server then requests the address through the link check, which has its
own protection against private networks, for at most three addresses and twelve seconds per review. Addresses the page
opened with are not checked.

## Administration pages

![The catalogue overview: what the rule check finds across all datasets, with how many datasets each finding concerns](docs/images/catalogue-overview.jpg)

All for sysadmins, under `/ckan-admin/`:

| Page | Address | What it does |
|---|---|---|
| AI settings (ckanext-ai-connector) | `/ckan-admin/ai` | The connection (model, key, time limits), keys and *Test the connection*. `/ckan-admin/ai-metadata` leads there. |
| Instructions to the AI | `/ckan-admin/ai-metadata/instructions` | Edit and try the instructions. |
| Settings | `/ckan-admin/ai-metadata/check` | The setup check (including the state of background work and the AI connection), Markdown, live address check, how landing pages are read, read-ahead. |
| Catalogue overview | `/ckan-admin/ai-metadata/overview` | Runs the rules (no AI, no address checks) on every dataset, and shows how many datasets each finding concerns, with the datasets listed. With ckanext-ai-translation on, its findings about missing and outdated translations are counted too. Nothing is changed. |

Other pages: `/ai-metadata/help` (a page of text for editors, public, with no data).

## API actions and access control

Actions are called as `POST /api/3/action/<name>`; those marked GET-able are also available with GET.

| Action | Who | What it does |
|---|---|---|
| `ai_metadata_review_dataset` (GET-able) | Anyone who may read the dataset (`id`); for an unsaved draft (`dataset`), someone who may edit that dataset or create datasets | The rule findings, and with ckanext-ai-translation the missing or out-of-date translations for someone who may edit the dataset. Never calls an AI service. Optional `check_addresses` (list of at most three). |
| `ai_metadata_ai_review_dataset` | Someone who may edit the dataset (`package_update`), or create one for a draft | AI suggestions for title, description, keywords and theme. Optional `landing_page_extract`, with `landing_page_url` and `landing_page_kind` (`landing`, `documentation` or `distribution`) for the page it was read from; without them the dataset's first page counts. Saves nothing. |
| `ai_metadata_read_landing_page` | As above | Reads one page and returns the structured reading, to pass back as `landing_page_extract`: the first of `pages` (`[{"url", "kind"}]`), else `url`. One of them is required, also with `id`: the page is not looked up from the dataset. |
| `ai_metadata_job_start` | As above, according to `kind` (`landing`, `review`) | Starts the request as a job (or answers at once from a cache, or runs it in the request when no worker listens). Options `fresh`, `cache_only`. For `landing`, `pages` (as above): the first that can be read is read, and the result carries `page`. Returns `state`: `done`, `queued` (with `job_id` and `position`) or `none`. |
| `ai_metadata_job_status` (GET-able) | The person who started the job, and sysadmins | `queued`, `running`, `done` (with `result`) or `failed`; `queued` and `running` carry `retry_in` (seconds) while the AI service has asked the job, or the one ahead of it, to wait. |
| `ai_metadata_render_markdown` (GET-able) | Any signed-in user | The text as the site renders Markdown, for the preview. Stores nothing. |
| `ai_metadata_status` | Sysadmins | The setup check. Calls no AI. |
| `ai_metadata_ai_settings_reset` | Sysadmins | Forgets the metadata check's settings saved in the interface (the AI connection's are ckanext-ai-connector's, `ai_connector_reset`). |
| `ai_metadata_catalogue_overview` (GET-able) | Sysadmins | The catalogue-wide rule counts (optional `limit` of datasets listed per finding, default 50). |

AI actions need a signed-in user: an anonymous visitor is refused even where `ckan.auth.anon_create_dataset` lets them
create a draft. They need edit rights, not just read rights, because they spend the organisation's money and send metadata to a
third party. Sysadmin-only actions use the auth function `ai_metadata_ai_settings`, which denies everyone except
sysadmins (who pass every CKAN check).

### Data handling

- The extension adds one table: `ai_metadata_review_cache` (the latest AI review per dataset, as JSON). It holds
  AI output derived from dataset texts, including those of private datasets: treat it like the datasets. The cache is
  cleared per dataset when a newer review replaces it.
- Redis holds job state, limit counters and the landing page readings (keyed by a hash of language and address).
- Encrypted API keys, the names of keys added on the page, and values saved on the admin pages are in CKAN's
  `system_info` table.
- The server log has no request data, dataset text or key; adding and removing a key logs the key's name and the user.
- The extension's forms carry CKAN's CSRF token, which the extension checks itself on every CKAN version; the calls
  from the browser go through CKAN's API, which checks it too.

## Interface languages

The source texts of the interface are English. The extension ships Swedish catalogues (`sv` and `sv_SE`, identical),
registered through CKAN's `ITranslation`, and CKAN picks the one that matches the visitor's language. The AI's own
texts (prompts, suggestions) are not interface texts and are not translated. The compiled `.mo` files are included, so
there is no build step to use the extension; a site that wants `sv_SE` must list it in `ckan.locales_offered`.

To change or add a string, edit the `.po` file, and compile it. From the extension's directory (Babel and Jinja2
needed):

```console
PYTHONPATH=. pybabel extract -F babel.cfg -o ckanext/ai_metadata/i18n/ckanext-ai-metadata.pot .
pybabel compile -d ckanext/ai_metadata/i18n -D ckanext-ai-metadata
```

The extraction uses the template tag shims in `babel_ckan_tag_shims.py` (referenced from `babel.cfg`), so CKAN's
`{% asset %}`, `{% snippet %}` and `{% ckan_extends %}` do not make Babel drop a template's strings silently. Both files
are in the source repository only, not in the wheel.

## Known limitations

What does **not** work today, on purpose or not yet, so that nobody has to find out by trying.

- **Pages on an internal network are not read** (an intranet, an internal web server, any address that is not public).
  This is a decision, not an oversight: the portal fetches only public https addresses and checks every hop of a
  redirect, the AI services' own fetch cannot reach your network, and what is read on a page goes to the AI provider.
  The editor sees that the page is not on a public address and the review goes on with the form's texts. This holds with
  an AI server of your own too: the page's text would then stay in your network, but the portal still does not fetch
  internal addresses that an editor types in, or a form field could be used to reach internal services (server-side
  request forgery, SSRF). Not decided and not built: an allowlist of internal host names, or letting the editor paste the
  text of the page. Pages that need a login are not read at all.
- **The check that an address is public is made before the request**, with a separate name lookup for the request itself.
  A name that resolves differently at the two moments (DNS rebinding) is not excluded. Only editors can supply the
  addresses.
- **Pages that build their content in the browser with JavaScript** cannot be read by the portal's own fetch.
- **An AI server of your own** is set in the server's configuration only, has no field in the interface, and is tested
  only against a simulated server (see above).
- **Models for a key you add yourself** have to be typed in the model box; they are not offered in the list.
- **Only Gemini and Claude models have been tested.** Many other services are reachable through LiteLLM (in
  ckanext-ai-connector); none of them has been tested against the real service. Reports are welcome: open an
  [issue](https://github.com/bjornhagstrom/ckanext-ai-connector/issues) with the service, the model and what worked or
  did not.
- **The AI suggests for title, description, keywords, theme and the other fields the portal turns
  on** (see [More fields](#more-fields)), of the kinds listed there. Single dates, addresses, other repeating fields, lists in several languages and
  lists read from the database get rules, not suggestions. Only the first period of a time period field is
  suggested. Resource fields get none.
- **Individual rules cannot be switched off**, and the keyword limit (15) is fixed.
- **No purge command** for the review cache table.
- **Alpha:** the interface texts, options and the database schema may change between 0.x releases.

## Testing

Part of the suite runs without CKAN; the rest needs a CKAN test environment.

**Without CKAN.** Install `pydantic` and ckanext-ai-connector (`pip install pydantic ckanext-ai-connector`; its testing
helpers stand in for the AI service), then from the extension's directory:

```console
python -m unittest ckanext.ai_metadata.tests.test_rules ckanext.ai_metadata.tests.test_profiles ckanext.ai_metadata.tests.test_llm
```

These cover the rule engine, the profile builder and the AI calls with a fake model, and need no CKAN, database or
network. The JavaScript tests of the panel use Node's built-in test runner and have no other dependency:

```console
node --test ckanext/ai_metadata/tests/js/test_review.js
```

**The full suite** uses pytest and needs a CKAN source or development environment with CKAN's test database and Solr,
because the integration tests use CKAN's plugin fixtures. Redis is needed too: the job and limit tests use Redis
database 3 on the host from `CKAN_REDIS_URL` (default `redis://redis:6379/1`), and skip themselves if Redis cannot be
reached. The i18n test also needs Babel and Jinja2, and reads `babel.cfg`.

1. Install CKAN (2.12 recommended) with its development requirements (which provide the pytest plugin), and the
   extension in editable mode (`pip install -e .`, which brings ckanext-ai-connector), in the same environment.
2. Make `test.ini` point at your CKAN's test configuration. Its `use =` line is `config:../../src/ckan/test-core.ini`,
   a path relative to the file that fits only one directory layout; change it to the real path of CKAN's
   `test-core.ini`. Make sure the test database and Solr that file names exist (see CKAN's own testing documentation).
3. From the extension's directory:

   ```console
   pytest --ckan-ini=test.ini ckanext/ai_metadata/tests
   ```

Do not run the tests against a database or a Solr index that holds data you want to keep: CKAN's test setup resets what
it is pointed at.

The wheel includes the Python tests, but not `test.ini`, `babel.cfg`, `babel_ckan_tag_shims.py` or the JavaScript tests.
Run the tests from a source checkout.

## Changelog

See [CHANGELOG.md](CHANGELOG.md).

## License

MIT. See [LICENSE](LICENSE).

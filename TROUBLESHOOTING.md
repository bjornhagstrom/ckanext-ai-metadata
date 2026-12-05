# Troubleshooting

Every message the assistant shows, what causes it and what to do. Start with the setup check: the top of the check
settings page (`/ckan-admin/ai-metadata/check`), or `ckan -c $CKAN_INI ai-metadata doctor`. The AI connection
(model, key, time limits) is set on the AI settings page of ckanext-ai-connector (`/ckan-admin/ai`). The setup check calls no
AI service and never shows a key.
`ckan -c $CKAN_INI ai-metadata queue` shows the queues, workers, limits reached today and prepared reviews.

Messages appear in the portal's language; the English text is given here. The server log has the technical detail
(never a key, never the dataset's text).

## Setup check

| Message | Cause | What to do |
|---|---|---|
| The assistant's tables are missing or out of date. | The database was not upgraded after installing or updating the extension. | `ckan -c $CKAN_INI db upgrade -p ai_metadata` |
| No AI model is set, so nothing that needs the AI works. | `ckanext.ai_connector.model` is empty. | Choose a model on the AI settings page (`/ckan-admin/ai`). |
| The AI connection (the ai_connector plugin) is not switched on. Add ai_connector to ckan.plugins. | ckanext-ai-connector is installed but its plugin is not loaded. | Add `ai_connector` to `ckan.plugins` and restart. |
| The AI features need ckanext-ai-connector, which is not installed. | The extension was installed without its dependencies. | `pip install ckanext-ai-connector`, add `ai_connector` to `ckan.plugins`, restart. |
| Software that the AI connection needs is not installed: … | LiteLLM or cryptography is missing. | `pip install ckanext-ai-connector`, then restart. |
| No API key is found for the chosen key name. | Neither a key entered on the page nor the environment variable of that name exists. | Enter the key on the page, or set the variable on the server and restart. |
| A stored key cannot be read (the portal's secret has changed). | Keys entered on the page are encrypted with the portal's `SECRET_KEY` (else `beaker.session.secret`), which changed. In CKAN's Docker images it changes with every new container unless `CKAN___SECRET_KEY` is set in `.env` (see the README, "With CKAN's Docker images"). | Set a fixed `CKAN___SECRET_KEY` if it is missing, then enter the key again. |
| The AI has no guidelines for any field, so it judges by its own taste. | Neither help texts in the schema nor the built-in baseline apply (`baseline_guidance: false`). | Add help texts, or remove that setting. |
| Unknown profile '…'. / Config option not set. / ckanext-scheming has no dataset schema loaded. | `ckanext.ai_metadata.profile` or `schema_file` is wrong. | Use `auto`, or point `schema_file` at the schema YAML the portal uses. |
| Redis is not reachable, so AI requests run in the page. | CKAN's Redis is down or misconfigured. | Check `ckan.redis.url`. Reviews still work, without queue, limits or landing page cache. |
| Requests are queued but no worker is listening. | `jobs = on`, but no worker runs. | Start a worker, or set `jobs` to `auto`. |
| No worker: AI requests run in the page… | Normal without a worker. | Nothing, unless several editors work at once; then start a worker (README, "Many editors at once: background jobs"). |
| The AI service has failed repeatedly; requests wait N seconds. | The breaker is open after repeated failures. | Wait. Check the AI service's status and the key's quota. |
| Limits reached today (…) | See "Limits" below. | Use a stronger model or plan, or raise the limits. |
| … one silent this long has probably stopped. | The worker silent longest has not shown a sign of life for more than 60 s; it beats about every 45 s. A worker that died with its container is still counted for up to 90 s. | If it has stopped, start it again (`ckan -c $CKAN_INI ai-metadata worker`); a worker started from `ckan/docker-entrypoint.d/` starts again by itself. |

## While reviewing

| Message | Cause | What to do |
|---|---|---|
| The AI review could not be completed. | A generic failure; the details are in the log. | Try again. If it repeats, press “Test the connection” on the AI settings page. |
| The AI provider could not complete the review. | The AI service answered with an error or not at all (timeout, rate limit, overload). Tried twice, and a worker tries again after 5, 15 and 45 seconds. | The message says which: busy (wait and try again), too slow (a faster model, or raise the time limit on the AI settings page of ckanext-ai-connector), or out of quota (the service's own limit: see "Limits"). |
| The AI provider returned an invalid review response / page summary. | The model's answer did not follow the required format. | Try again. If it repeats, choose a more capable model. |
| The environment variable '…' is missing or empty. / The name of the environment variable for the AI key is missing. | The key setting points at a variable that does not exist in the CKAN process. | Set the variable where CKAN runs (not only in your shell) and restart, or enter the key on the page. |
| The AI model is missing from the configuration. | No model set (`ckanext.ai_connector.model`). | Set it on the AI settings page. |
| LiteLLM is not installed. Install ckanext-ai-connector again with its dependencies. | As above. | `pip install ckanext-ai-connector` |
| The AI timeout must be a number of seconds. / greater than zero. | A bad value. | Enter a positive number. |
| The chosen AI provider cannot read landing pages. | The provider lacks the capability (reading pages with the service's own fetch needs a Gemini or Claude model; with `landing_page_fetch` = `auto` or `own` the portal fetches the page itself and any model can read the text). | Choose another model, or work without that feature. |
| The page must be a public https address. | The address is http, local, private or has credentials in it. The page is read by the AI service or fetched by the portal, and must be public. | Use the public https address. |
| The landing page could not be read. (Or the documentation, the page of the distribution, or none of the pages about the dataset, when the page read is not the landing page.) | The page is slow, down, or forbids robots. The review then runs without the page. | Try again later, or describe the page's content in the description yourself. |
| The page took too long to answer. / could not be reached. / answered with an error (code). / is not a web page or a text. / forwards too many times. / has no text to read. | The portal's own fetch (`landing_page_fetch` = `auto` after the service's fetch failed, or `own`) could not read the page: slow, down, an error, a PDF or image, a redirect loop, or a page built in the browser with JavaScript (no text in the HTML). | Try again later, or describe the page's content in the description yourself. |
| The address is not a web page (it answers with something else, such as data or a service). | A distribution's access address (`access_url` in `page_fields`) answered with something other than HTML, often an API or a file. Such an address is only read when it is a web page. | Nothing to do if the dataset has no other page; give it a landing page (`url`) or documentation, which are read first. |
| The page is not on a public address (an internal or private network, or a name that does not exist). Such pages are not read. | The address resolves to a private or internal address, or to nothing. Internal pages are not read, on purpose (see "Known limitations" in the README). | Use a public address, or describe the page's content in the description yourself. |
| Invalid page summary. | A page summary sent by the browser is malformed. | Reload the page. |
| This does not look like an API key. / Choose one of the allowed keys. / Keys cannot be stored on this portal. | A key was entered wrongly, or the key name is not in `api_key_envs`, or storing keys is disallowed. | Check the key; ask the server administrator to add the variable name to the allowed list. |
| Dataset not found. / Not authorized. / You may not edit this dataset. | The dataset is gone, or the user may not edit it. AI suggestions need edit rights. | Sign in as an editor of the dataset's organization. |

## Limits and queue

| Message | Cause | What to do |
|---|---|---|
| The AI service is busy. Try again in a minute. | All `ai_max_concurrent` places were taken for longer than `ai_slot_wait_seconds`, or `ai_max_per_minute` is reached. | Try again. If common, raise the limits or use a stronger plan. |
| The AI service is not answering right now. Try again in N seconds. | The breaker is open: 5 failures within a minute. | Wait N seconds. Check the service and the key's quota. |
| You already have N AI requests waiting or running. | The per-user limit (`ai_max_jobs_per_user`). Applies when a worker is running. | Wait for one to finish. |
| The daily limit of AI requests is reached. | `ai_max_per_user_per_day`. | Try tomorrow, or raise the limit. |
| Waiting in line: N before you… | Normal with a worker: the queue is longer than the free places. | Wait, or start more workers (they never exceed `ai_max_concurrent`). |
| The AI service asked us to wait. Trying again in N s… | The AI service limited the calls (429) or was overloaded (503), for this request or for the one a worker runs ahead of it, and the worker waits before the next try (`ai_retry_pauses`). | Wait. If it is common, use a stronger AI model or plan, or set `ai_max_per_minute` to the plan's limit. |
| The AI request is no longer there. Start it again. | The answer waited more than 15 minutes, or Redis was emptied. | Press the button again. |
| The AI request did not finish. Try again. | The worker process was stopped or killed while it had the job. | Try again. Check that a worker is running (`queue`). |
| The AI did not answer in time. / The connection was lost. | The browser waited 6 minutes, or the network dropped. | Try again. |
| Unknown kind of AI request. | A call to the API with a wrong `kind`. | Use `landing` or `review`. Translation is ckanext-ai-translation's (0.3.0). |
| The AI request failed. | Anything else, including a job that ran over its 5 minutes; see the log (`Metadata assistant job failed`). | Try again, and report with the log line if it repeats. |

## Common situations

- **The AI used an old version of the landing page.** Pages are kept for up to 6 hours (`landing_page_cache_hours`). Press
  “Download the page again” to read it anew and get new suggestions.

- **CKAN does not start after the upgrade to 0.3: a validator `metadata_assistant_fluent_…` or
  `metadata_assistant_translation_state` is not found.** (A schema from 0.2 names them so.) Translation moved to ckanext-ai-translation. Install it, add
  `ai_translation` to `ckan.plugins`, and rename the validators in the schema to `ai_translation_fluent_…` and
  `ai_translation_state` (see the changelog).
- **The translate button and the translation proposals page are gone.** They are ckanext-ai-translation's now, with a
  part of the dataset form of their own.
- **Nothing is suggested.** The AI found nothing to change (the panel says so), or a keyword it suggested was already
  there or was a place name. This is not a fault.
- **"Suggestions prepared 10:45" shows old suggestions.** They come from `review-all` and are valid until any text of
  the dataset, the guidelines, the instruction or the model changes. "Get new suggestions" always asks again.
- **The first page load after a restart is slow.** CKAN warms up on the first request; it is not the assistant.
- **Several editors, and the site stalls.** Start a worker (README, "Many editors at once: background jobs"). Without one every request holds a web
  worker for the length of the AI call.
- **The worker does nothing.** It must be started with `ckan … ai-metadata worker` (not `ckan jobs worker`),
  in the same environment as CKAN, and restarted after an upgrade. `queue` shows whether it is seen.
- **Everything runs in the page though a worker exists.** The worker is not seen: it has not beaten for 90 seconds
  (stopped, or no Redis connection), or it was started the other way.

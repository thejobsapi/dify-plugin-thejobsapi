# Privacy policy

This plugin connects Dify to [The Jobs API](https://thejobsapi.com), a job search API. It is maintained by The Jobs API.

## What the plugin sends, and where

The plugin contacts one host, `https://api.thejobsapi.com`, over HTTPS.

**Sample connections** send a literal title fragment, optional US state and remote filters, page size and cursor to `/v1/demo/jobs`. City matching happens in the plugin. No API key or account identifier is sent. Sample validation requests one record without filters.

**Account connections** send the following data.

- **Your API key**, in the `Authorization` header, to identify your account.
- **The search filters of each tool run**: keywords, job title, country, city, state or region, remote work, employment type, stated pay, time window, source systems, the number of jobs wanted and the cursor.

It sends nothing else. In particular it does not send the conversation, prompts, files, variables of other nodes, or any information about the people using your Dify app. If a user's own words are passed into the Keywords or Job title field by your workflow or agent, those words are sent as the search filter.

No data is sent to any third party other than The Jobs API. The plugin has no analytics, telemetry or tracking.

## What the plugin collects and stores

Nothing. The plugin does not collect personal data, does not write files, does not keep a cache or a log of requests or results, and does not log the API key. Error messages never include the key.

For account access, Dify stores the key as a secret credential in your workspace and supplies it to the plugin for each run. If you choose Dify Cloud, The Jobs API authorizes Dify Cloud to store and use that key on your behalf for this plugin under the [Dify Cloud permission](https://github.com/thejobsapi/dify-plugin-thejobsapi#dify-cloud-permission). If you self-host Dify, your deployment stores it instead. Search results go to your Dify app. Your Dify settings determine who can access them and how long they are kept.

To stop access, [revoke the dedicated Dify key](https://thejobsapi.com/dashboard/keys) and remove the credential from your Dify workspace.

## What The Jobs API does with the requests

The Jobs API handles the requests under its own [privacy policy](https://thejobsapi.com/privacy) and [terms](https://thejobsapi.com/terms). As described there, for each API request it logs the endpoint, the parameters, the status, the number of jobs and the size, to count the request toward your plan, together with the IP address and user agent the request came from, to keep the API safe and to help with support. Those request logs are deleted after 90 days; daily and monthly usage totals are kept for billing. API keys are stored only as hashes.

The requests come from your Dify server (or from Dify Cloud), so the IP address The Jobs API sees is that server's, not your users'.

## The data returned

Results are job postings that employers published on their public career sites: titles, employer names, locations, pay when the employer stated it, and links. They are not personal data about your users.

## Contact

Questions about this policy or about your data: contact@thejobsapi.com.

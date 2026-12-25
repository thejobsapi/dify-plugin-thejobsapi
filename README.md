# The Jobs API for Dify

Search active job postings inside Dify workflows, chatflows and agents.

The [Jobs API](https://thejobsapi.com) collects jobs from employers' own career sites and hiring systems (Workday, Greenhouse, iCIMS and [more than 110 others](https://thejobsapi.com/sources)) in the United States, Canada, the United Kingdom, Australia and Germany. Every job links to the original posting.

## Setup

Install **The Jobs API** in Dify, open **Authorize** and choose an access mode. You can save separate connections for testing and full search.

### Try with free sample jobs

Choose **Try with free sample jobs**, leave the API key blank and save. Dify checks the connection with one sample job. No signup with The Jobs API is needed. Sample connections never send a key or use your plan.

Run **Search jobs** with `limit` set to `3` and all filters blank. The [shared sample](https://thejobsapi.com/docs#us-preview) contains 500 US postings refreshed daily at midnight UTC. JSON includes `sample.size` and the Markdown response labels the sample. Follow `next_cursor` with the same filters. After a refresh, start again without a cursor.

To filter, enter a literal title fragment in **Job title** or **Keywords**, one two-letter state code in **State, province or region**, or a remote preference. The plugin matches an optional city locally, for example `Austin, TX`. Turn on **Include description** for posting text. Other filters need account access. A narrow search may have no matches in the sample.

### Connect your account

Choose **Connect your account** for full searches. [Start a free 14-day trial](https://thejobsapi.com/sign-up) without a card, or use your existing account. Continued access after the trial requires a [subscription](https://thejobsapi.com/pricing). Create a key on the [API keys page](https://thejobsapi.com/dashboard/keys) and paste it into Dify without the word `Bearer`. Existing connections retain account access.

Dify checks the key with one request to `GET https://api.thejobsapi.com/v1/stats`. That request returns no job records, so it uses one request and no jobs from your plan. A key that is wrong or revoked (401), or whose trial ended with no plan (402), is refused with the reason.

### Credentials

| Field | Required | Where to get it |
| --- | --- | --- |
| The Jobs API key | Account only | [thejobsapi.com/dashboard/keys](https://thejobsapi.com/dashboard/keys) |

For account access, create a separate key for Dify. Enter it in the plugin's **Authorize** dialog. Keep it out of prompts, workflow inputs and shared app exports. The plugin sends the key to `api.thejobsapi.com` in the `Authorization` header. You can [revoke the key](https://thejobsapi.com/dashboard/keys) without affecting your other keys.

### Dify Cloud permission

The Jobs API expressly permits customers to let Dify Cloud store their API key as a secret credential in their workspace and use it on their behalf to run this plugin. This is a specific exception to the own-server and key-sharing restrictions in sections 3 and 9 of [The Jobs API terms](https://thejobsapi.com/terms). All other terms still apply.

## Tool: Search jobs

Returns active jobs in one country, newest first. All filters combine with AND, and all of them are optional.

| Parameter | What it does |
| --- | --- |
| Keywords (`q`) | Words to find in the title, employer and description. All words must match unless you write `OR`. Also `"exact phrase"`, `-exclude` and `prefix*`. |
| Job title (`title`) | The same syntax, matched against the title only. |
| Country (`country`) | `US`, `CA`, `GB`, `AU` or `DE`. One country per search; no other country is covered. Left empty, the search uses your plan's country: the United States, or Canada on a Canada-only plan. |
| City (`city`) | A city in that country, ideally with its region: `Toronto, ON`, `Houston, TX`, `Glasgow, Scotland`, `München`. |
| State, province or region (`region`) | Needs **Country**. Codes or names, comma-separated: US states (`NY,TX`), Canadian provinces (`ON,BC`), UK nations (`ENG`, `SCT`, `WLS`, `NIR`), Australian states (`NSW`, `VIC`), German Länder (`BY`, `NW`). |
| Remote work (`remote`) | Remote jobs only, or exclude remote jobs. Empty means both. |
| Employment type (`employment_type`) | One or more of `FULL_TIME`, `PART_TIME`, `CONTRACTOR`, `TEMPORARY`, `INTERN`, `VOLUNTEER`, `PER_DIEM`. |
| Stated pay (`has_salary`) | Only jobs whose employer stated the pay, or only jobs without it. Empty means both. |
| First seen within (`window`) | `1h`, `24h`, `7d`, `30d` or `6m`. Empty means all active jobs. |
| Source systems (`source`) | Only jobs from these hiring systems, for example `workday,greenhouse`. |
| Include descriptions (`include_description`) | Adds each job's description as plain text, cut at 6,000 characters. Off by default. |
| Maximum jobs (`limit`) | 1 to 100, default 10. |
| Cursor (`cursor`) | The `next_cursor` of the previous result, to continue the same search. |

The full search syntax is in the [job search documentation](https://thejobsapi.com/docs/jobs).

### Output

The tool returns a JSON object and a short Markdown summary with one linked line per job.

```json
{
  "jobs": [
    {
      "id": 1,
      "title": "Enterprise Account Executive, West",
      "organization": "Example Health",
      "url": "https://careers.example.com/jobs/40528552",
      "apply_url": null,
      "locations": [{ "label": "Vancouver, BC", "city": "Vancouver", "region": "BC", "country": "CA" }],
      "remote": true,
      "work_arrangement": "remote",
      "employment_types": ["FULL_TIME"],
      "salary": { "min": 102960, "max": 120120, "currency": "CAD", "period": "YEAR" },
      "posted_at": "2026-09-28T17:18:27.000Z",
      "first_seen_at": "2026-10-09T04:34:47.000Z",
      "updated_at": "2026-10-09T04:34:47.000Z",
      "source": "rippling",
      "source_type": "ats",
      "status": "active"
    }
  ],
  "count": 1,
  "next_cursor": "1834",
  "country": "CA",
  "pages_fetched": 1,
  "skipped_records": 0,
  "duplicates_removed": 0
}
```

- `url` is the original posting. Show it with every job you display; the [terms](https://thejobsapi.com/terms) ask you to keep that link.
- `salary` is the pay the employer stated, in its own currency and period (`HOUR`, `DAY`, `WEEK`, `MONTH` or `YEAR`), or `null`. A zero minimum with a positive maximum is shown as “up to” with `min: null`. Pay is never estimated, converted or turned into a yearly figure.
- `next_cursor` is `null` when the search is finished. When it is set, more jobs may match, even if this result is short or empty: run the tool again with the same filters and that value as **Cursor**.

## Usage

**In a workflow or chatflow:** add a **The Jobs API → Search jobs** node, fill in the filters (for example Keywords `"registered nurse"`, Country `Canada`, State, province or region `ON`, First seen within `Last 7 days`) and use the node's `json` output in the next node, or its `text` output directly in an answer.

**In an agent:** enable the **Search jobs** tool and ask, for example: "Find remote data engineer jobs in Germany from the last 7 days that state the pay." The agent chooses the filters; **Maximum jobs** and **Include descriptions** are set by you in the tool settings.

### Usage and cost

Sample connections use no account allowance. On the free trial and the monthly plans, every request counts once and every job returned counts once ([how usage counts](https://thejobsapi.com/docs/errors)). To keep that predictable, one run of this tool:

- returns at most 100 jobs (10 unless you change **Maximum jobs**);
- reads at most 3 pages, and asks each page only for the jobs still missing;
- retries at most twice, and only on a short rate-limit wait or a temporary 502, 503 or 504.

When your allowance is used up the API answers 429 until the next period starts; the tool reports it and does not retry.

### Errors

The tool stops with a readable message, and never includes your key in it.

| Status | Meaning |
| --- | --- |
| 400 | A filter is invalid, for example an unknown city. The message says which one. |
| 401 | The key is missing, incomplete or revoked. Check it on the [API keys](https://thejobsapi.com/dashboard/keys) page. |
| 402 | The free trial ended and no plan is active. See [pricing](https://thejobsapi.com/pricing). |
| 403 | The country is not in your plan, or access is suspended. |
| 429 | The rate limit was reached (retried after a short wait), or the plan's allowance is used up (not retried). |
| 502, 503, 504 | Temporary. Retried, then reported. |

## Connection requirements

The Dify server needs outbound HTTPS access to `api.thejobsapi.com` (port 443). No other host is contacted, redirects are not followed, and every request is a read-only `GET` with a 15-second timeout. The plugin needs Dify 1.16.0 or later.

## Privacy

See [PRIVACY.md](PRIVACY.md). In short: the plugin sends your key and your search filters to The Jobs API and nowhere else, and stores nothing.

## Source and support

- Source repository: https://github.com/thejobsapi/dify-plugin-thejobsapi
- API documentation: [thejobsapi.com/docs](https://thejobsapi.com/docs)
- Questions and problems: contact@thejobsapi.com or the [contact page](https://thejobsapi.com/contact)

## Development

The tests run offline against invented employers; no API key is needed.

```bash
python -m venv .venv && .venv/bin/pip install -r requirements.txt "pytest>=8,<10" "ruff>=0.9,<1"
.venv/bin/python -m pytest
.venv/bin/ruff check . && .venv/bin/ruff format --check .
```

## License

[The Jobs API](https://thejobsapi.com) maintains this plugin under the [MIT License](LICENSE). The license covers the plugin code and documentation. The API service and job data remain subject to [The Jobs API terms](https://thejobsapi.com/terms).

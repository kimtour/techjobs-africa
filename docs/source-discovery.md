# M0 Source Discovery

Generated: 2026-09-28T08:57:53.082250+00:00
Environment: local

> This is a technical probe only. Terms of Service review still requires manual confirmation.

## Current M0 decisions

- **LinkedIn:** disabled. LinkedIn's User Agreement prohibits scraping, bots, and copying or distributing Service content without consent. The supplied job-search URL will not be probed or ingested. Its Job Posting API is partner-only and designed to post/manage an employer's jobs, not to retrieve general search results.
- **OpenedCareer:** approved by the source owner for fair-use, attributed access during a phone call on 2026-09-28. Use public endpoints only and do not persist descriptions.
- **Elevolt:** approved by the source owner for fair-use, attributed access during a phone call on 2026-09-28. Use public endpoints only and do not persist descriptions.
- **Greenhouse:** approved for attributed access. The configured generic search URL still redirects to a MyGreenhouse sign-in page, so it remains a discovery aid only; production ingestion requires verified company Job Board API boards.
- **MyJobMag:** approved by the source owner for minimal, attributed link-out aggregation through its advertised detailed XML feed. Do not persist descriptions.
- **Corporate Staffing:** approved by the source owner for fair-use, attributed access through its public WordPress jobs API. Do not persist descriptions.

### Kenya Moja

On 10 December 2026 the user reported verbal authorization from Kenya Moja's
partnership manager. TechKaziBot received HTTP 200 for the jobs index, ICT
listing, pagination and individual vacancies. The public robots rules allow
the jobs pages. The adapter follows up to 15 ICT pages and checks two recent
general pages for technical jobs listed under other industries. It checks up to
185 individual vacancies for dates and application destinations. For ambiguous
titles, classification also checks the vacancy’s own duties using the shared
technical evidence rules. Only attributed listing metadata is exported.

### Newly approved source routes

- **OpenedCareer:** its public WordPress API exposes `https://openedcareer.com/wp-json/wp/v2/job_listing`, with stable IDs, dates, titles, and original listing links.
- **Elevolt:** the approved Software/IT page uses public JSON at `https://api.elevolt.co.ke/api/jobposts/filter`. It accepts the JSON request body `{"skill":"software_it","page":1}` and returned 22 listings across two pages during verification. The data includes stable `jid`, title, slug, location, type, and created date.

### GitHub Actions confirmation

The required hosted-runner probe completed successfully on 2026-09-28 in [run 36403117088](https://github.com/kimtour/techjobs-africa/actions/runs/36403117088).

- **MyJobMag, Corporate Staffing, and Greenhouse:** HTTP 200, `ACCESSIBLE`, and allowed by their current `robots.txt` paths.
- **LinkedIn, OpenedCareer, and Elevolt:** `SKIPPED` because they are disabled in `config/sources.yaml`; the probe made no request to them.
- The GitHub result matches the local technical baseline for every active source.

### Corporate Staffing public-feed confirmation

- RSS: `https://www.corporatestaffing.co.ke/category/it-jobs-in-kenya/feed/` returned HTTP 200, `application/rss+xml`, and 40 entries.
- Public JSON: `https://www.corporatestaffing.co.ke/wp-json/wp/v2/job?categories=10` is a standard WordPress jobs endpoint. A one-record check returned HTTP 200 and pagination headers (`X-WP-Total: 1986`, `X-WP-TotalPages: 1986`).
- Confirmed useful fields: stable `id`, `date_gmt`, `link`, rendered `title`, `employment_type`, and `hiring_organizations`.
- Status: approved by the source owner for fair-use, attributed access. Use the public WordPress jobs endpoint; do not persist descriptions.

### MyJobMag public-feed confirmation

The `/feeds/` page is HTML, but it explicitly publishes XML feed URLs.

- Summary feed: `https://www.myjobmag.co.ke/jobsxml.xml` returned HTTP 200, `application/xml`, and 100 entries.
- Detailed feed: `https://www.myjobmag.co.ke/jobsxml_by_categories.xml` returned HTTP 200, `application/xml`, and 100 entries.
- Confirmed useful detailed-feed fields: `title`, `company`, `location`, `industry`, `position`, `pubDate`, `expiryDate`, and `link`.
- Status: approved by the source owner for minimal, attributed link-out aggregation. Use the detailed XML feed; do not persist descriptions.

| Source | HTTP | Access | Format | Redirects | Robots allowed? | Bytes |
|---|---:|---|---|---:|---|---:|
| myjobmag | 200 | ACCESSIBLE | html | 0 | True | 125213 |
| corporate_staffing | 200 | ACCESSIBLE | html | 0 | True | 339411 |
| openedcareer | 200 | ACCESSIBLE | html | 0 | True | 267197 |
| elevolt | 200 | ACCESSIBLE | html | 0 | True | 326071 |
| greenhouse | 200 | ACCESSIBLE | html | 2 | True | 7292 |

## Per-source details

### myjobmag

- Requested URL: `https://www.myjobmag.co.ke/jobs-by-field/information-technology`
- Final URL: `https://www.myjobmag.co.ke/jobs-by-field/information-technology`
- Access: `ACCESSIBLE`
- HTTP: `200`
- Content-Type: `text/html; charset=UTF-8`
- Format hypothesis: `html`
- Redirects: `0`
- Retry-After: `None`
- robots.txt: `https://www.myjobmag.co.ke/robots.txt`
- robots HTTP: `200`
- robots allowed for configured agent/path: `True`
- Response bytes: `125213`
- Clues: `{"has_job_schema": false, "has_next_data": false, "has_pagination_words": false, "mentions_rss": false, "mentions_wp_json": false}`
- Error: `None`

Sanitized first 500 chars:

```text
<!doctype html> <html> <head> <meta http-equiv="Content-Type" content="text/html; charset=utf-8" /> <meta http-equiv="Content-Language" Content="en" /> <base href="https://www.myjobmag.co.ke/" /> <title>ICT / Computer Jobs in Kenya 2026 - ICT / Computer Vacancies in Kenya | MyJobMag</title> <meta name="description" content="See all latest ICT / Computer jobs in Kenya today. Check latest and verified vacancies in Kenya. Jobs for ICT / Computer professionals and jobseekers." /> <link rel
```

Manual ToS / permission review: **REVIEWED — public feed found; automation permission is not explicit**

### corporate_staffing

- Requested URL: `https://www.corporatestaffing.co.ke/category/it-jobs-in-kenya/`
- Final URL: `https://www.corporatestaffing.co.ke/category/it-jobs-in-kenya/`
- Access: `ACCESSIBLE`
- HTTP: `200`
- Content-Type: `text/html; charset=UTF-8`
- Format hypothesis: `html`
- Redirects: `0`
- Retry-After: `None`
- robots.txt: `https://www.corporatestaffing.co.ke/robots.txt`
- robots HTTP: `200`
- robots allowed for configured agent/path: `True`
- Response bytes: `339411`
- Clues: `{"has_job_schema": false, "has_next_data": false, "has_pagination_words": true, "mentions_rss": true, "mentions_wp_json": true}`
- Error: `None`

Sanitized first 500 chars:

```text
<!doctype html><html lang="en-US" prefix="og: https://ogp.me/ns#" class="no-js" ><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width, initial-scale=1, minimum-scale=1"><title>IT Jobs In Kenya 2026 | Latest Vacancies</title><meta name="description" content="Browse the latest IT Jobs In Kenya. Explore today&#039;s job vacancies. Over 50 IT Jobs In Kenya posted this week. Find your next job here."/><meta name="robots" content="follow, index, max-snippet:-1, max-video-previ
```

Manual ToS / permission review: **PENDING**

### openedcareer

- Requested URL: `https://openedcareer.com/job-category/computer-science/`
- Final URL: `https://openedcareer.com/job-category/computer-science/`
- Access: `ACCESSIBLE`
- HTTP: `200`
- Content-Type: `text/html; charset=UTF-8`
- Format hypothesis: `html`
- Redirects: `0`
- Retry-After: `None`
- robots.txt: `https://openedcareer.com/robots.txt`
- robots HTTP: `200`
- robots allowed for configured agent/path: `True`
- Response bytes: `267197`
- Clues: `{"has_job_schema": false, "has_next_data": false, "has_pagination_words": true, "mentions_rss": true, "mentions_wp_json": true}`
- Error: `None`

Sanitized first 500 chars:

```text
<!DOCTYPE html> <html lang="en-US" prefix="og: https://ogp.me/ns#" class="no-js"> <head> <meta charset="UTF-8"> <meta name="viewport" content="width=device-width"> <link rel="profile" href="//gmpg.org/xfn/11"> <!-- Google tag (gtag.js) consent mode dataLayer added by Site Kit --> <script id="google_gtagjs-js-consent-mode-data-layer"> window.dataLayer = window.dataLayer || [];function gtag(){dataLayer.push(arguments);} gtag('consent', 'default', {"ad_personalization":"denied","ad_sto
```

Manual ToS / permission review: **PENDING**

### elevolt

- Requested URL: `https://jobs.elevolt.co.ke/jobs/category/software-it?page=1&location=&type=&qualification=&search=`
- Final URL: `https://jobs.elevolt.co.ke/jobs/category/software-it?page=1&location=&type=&qualification=&search=`
- Access: `ACCESSIBLE`
- HTTP: `200`
- Content-Type: `text/html; charset=utf-8`
- Format hypothesis: `html`
- Redirects: `0`
- Retry-After: `None`
- robots.txt: `https://jobs.elevolt.co.ke/robots.txt`
- robots HTTP: `200`
- robots allowed for configured agent/path: `True`
- Response bytes: `326071`
- Clues: `{"has_job_schema": true, "has_next_data": true, "has_pagination_words": true, "mentions_rss": false, "mentions_wp_json": false}`
- Error: `None`

Sanitized first 500 chars:

```text
<!DOCTYPE html><html class="min-h-full w-full" lang="en-ke"><head><meta charSet="utf-8"/><meta content="IE=edge" http-equiv="X-UA-Compatible"/><meta content="width=device-width,initial-scale=1,minimum-scale=1,maximum-scale=1,user-scalable=no" name="viewport"/><meta content="#034C9D" name="theme-color"/><meta content="h3bj4cl0tszs6nmbyjxgoyjo7s4ng9" name="facebook-domain-verification"/><title>Jobs in Software It | Latest Software It Vacancies | Elevolt</title><meta name="robots" content="index,fo
```

Manual ToS / permission review: **PENDING**

### greenhouse

- Requested URL: `https://my.greenhouse.io/jobs/search?location=Kenya&lat=0.554064&lon=37.903148&location_type=country&country_short_name=KE&work_type[]=remote`
- Final URL: `https://my.greenhouse.io/users/sign_in`
- Access: `ACCESSIBLE`
- HTTP: `200`
- Content-Type: `text/html; charset=utf-8`
- Format hypothesis: `html`
- Redirects: `2`
- Retry-After: `None`
- robots.txt: `https://my.greenhouse.io/robots.txt`
- robots HTTP: `200`
- robots allowed for configured agent/path: `True`
- Response bytes: `7292`
- Clues: `{"has_job_schema": false, "has_next_data": false, "has_pagination_words": true, "mentions_rss": false, "mentions_wp_json": false}`
- Error: `None`

Sanitized first 500 chars:

```text
<!DOCTYPE html> <html lang="en"> <head> <title>MyGreenhouse</title> <meta name="viewport" content="width=device-width,initial-scale=1"> <meta name="description" content="Take control of your job hunt by autofilling applications and getting new roles delivered to your inbox." /> <link rel="icon" type="image/x-icon" href="https://job-seekers.cdn.greenhouse.io/assets/favicon-db928f695ac699a6677db69398dccbdf12615243618f00e5a9d6e94b0c6fdd0f.ico" /> <meta name
```

Manual ToS / permission review: **PENDING**

## HiringCafe, 5 December 2026

The site owner reported written republication permission and requested the
normal TechKazi refresh schedule. The documented public HiringCafe MCP
search endpoint was accessible locally and on the
[hosted discovery run](https://github.com/kimtour/techjobs-africa/actions/runs/47517476735).
The public robots file does not disallow that endpoint.

Each refresh searches Kenya onsite, Kenya hybrid, Kenya remote and Africa
remote. A second query per group uses HiringCafe's technical department
filters to improve coverage. The connector returns up to 25 candidates per
search and does not expose pagination. Because results can include other
workplace and country combinations, TechKazi checks each listing's own labels
and removes duplicate HiringCafe IDs. Africa and worldwide remote labels
qualify. Remote posts limited to another country and posts labelled EMEA alone
do not qualify. HiringCafe results use the same technical-role and category checks as the
other TechKazi sources. No publication-age filter is applied.

Keep only minimal job metadata and link to HiringCafe. Full descriptions never
enter the stored export. Results missing from a bounded search do not count
as closures.

## Public job page changes, 5 December 2026

[Hosted M0 discovery](https://github.com/kimtour/techjobs-africa/actions/runs/47528018340)
confirmed the four requested entry URLs were accessible from GitHub Actions.
Elevolt provides paginated job metadata in the public page's embedded data.
OpenedCareer now serves rendered job cards and redirects the legacy WordPress
endpoint to HTML. Its published country picker links to Kenya with
`country=KE`. BrighterMonday's all-jobs page exposes job cards and a next-page
link. These sources use bounded discovery and the shared technical classifier.
A listing missing from a bounded scan does not count as closed.

The TechKazi owner confirmed Wellfound authorization by corporate email.
The standard ingestion runner accessed the public Africa page and verified
listing identities and pagination in [hosted discovery](https://github.com/kimtour/techjobs-africa/actions/runs/47531175686).
The production adapter reads only the public page's embedded job cards and
keeps technical jobs with supported African location evidence. An explicit
empty country list under Wellfound's remote-only or onsite-or-remote mode
can represent "Everywhere". Regional labels or title restrictions take
precedence over that fallback. EMEA and Wellfound's Emeabiam label are shown
with country eligibility to verify. A security
challenge or failed scan leaves previously accepted listings intact.

## MyJobMag homepage refresh, 7 December 2026

The [homepage probe](https://github.com/kimtour/techjobs-africa/actions/runs/47870130741)
confirmed HTTP 200, server-rendered job cards and an allowed robots path on the
hosted runner. The homepage exposes public next-page links under `/page/`.
The previous IT category crawl returned recent jobs, but its accepted-history
count check prevented new results from reaching the site. The homepage crawl
uses a bounded 20-page, 30-day discovery window. Accepted jobs outside the
scan are kept. Apply TechKazi's technical category checks before publishing.

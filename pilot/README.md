# ATS Direct branch pilot

Open the generated `.ats-pilot/preview.html` in a browser for the replacement view. The preview and local replay use independent state. See Production cutover below for the hosted path. The existing group has presentation ID `linkedin` and combines Careerjet, JSearch, Expertini, Camunda, Blacksmith and Social Discovery Group. Some historical cards also have the literal LinkedIn source.

## Local use

Run from the repository root with Python 3.11 or newer. Keep the same working directory and cache for every refresh, including retries. The cached HTML is the fixed baseline for the comparison. Capture a new baseline only when starting a new comparison.

```sh
mkdir -p .ats-pilot
python3 -m venv .ats-pilot/venv
.ats-pilot/venv/bin/pip install -r pilot/requirements.txt
test -s .ats-pilot/snapshot.html || curl --fail --location https://techkazi.pages.dev/ -o .ats-pilot/snapshot.html
.ats-pilot/venv/bin/python -m pilot.refresh
.ats-pilot/venv/bin/python -m pilot.replay
.ats-pilot/venv/bin/python -m pytest tests/adapters/test_ats_direct_boards.py
open .ats-pilot/preview.html
```

The background command is suitable for a six-hour invocation after approval. The per-board lock and persisted next-attempt time apply before networking. Workable has a rolling 24-hour limit including failures. Preserve this state across runners before enabling any hosted schedule. Restarting with an empty cache would lose the request history. A timeout, invalid payload or incomplete XML keeps the last accepted board snapshot. No raw XML or descriptions are saved. Each successful run replaces that board's records and reruns suppression against the protected snapshot. Point the comparison at a newly accepted full site snapshot to detect vacancies subsequently picked up by protected feeds.

Workable directs partners to consume its compressed XML and preserve its vacancy links for attribution. Requests use gzip, the preview credits Workable, and URL normalization is used for matching only. [Workable XML feed guidance](https://help.workable.com/hc/en-us/articles/4420464031767-Utilizing-the-XML-job-feed) · [Job board terms](https://jobs.workable.com/terms)

## 8 December 2026 pilot report

The fixed public site contained 4,358 All Jobs cards. The proposed replacement contains 3,798. Of the old panel's 638 cards, 50 also occur by ID in a protected panel. Removing the other 588 and adding 28 ATS Direct cards produces a net reduction of 560. This arithmetic measures published coverage, not whether the 588 employers still accept applications.

| ATS | Fetched | Confirmed protected duplicates | Internal duplicates | Held for review | Unique publishable |
|---|---:|---:|---:|---:|---:|
| Ashby | 121 | 3 | 0 | 9 | 2 |
| Greenhouse | 614 | 0 | 0 | 112 | 26 |
| Workable | Incomplete stream | Unknown | Unknown | Unknown | 0 accepted |
| Completed boards | 735 | 3 | 0 | 121 | 28 |

Reviewed records include ambiguous locations and potential matches to protected vacancies with different URLs. The rest of the fetched records failed the tech, eligibility, listing or deadline filters. Job texts and boards change between reads. Figures use the final accepted board responses replayed in memory.

| ATS | Kenya onsite | Kenya hybrid | Kenya remote | Kenya unspecified | Africa-eligible remote | Unique |
|---|---:|---:|---:|---:|---:|---:|
| Ashby | 0 | 1 | 0 | 0 | 1 | 2 |
| Greenhouse | 0 | 0 | 26 | 0 | 26 | 26 |
| Combined | 0 | 1 | 26 | 0 | 27 | 28 |

**Additions and overlap.** 26 publishable records had no URL or normalized employer/title match in the old panel. Blacksmith's AI Engineer is a confirmed carryover. Canonical's Senior Site Reliability Engineer has a possible title/employer match to an old LinkedIn listing, with different links. Two representative additions are [M-KOPA Head of Workplace Engineering](https://jobs.ashbyhq.com/M-KOPA/114cabfd-5570-4d29-87c8-487a4bb151f4) and [Canonical Linux Kernel Engineer](https://job-boards.greenhouse.io/canonical/jobs/5151903).

**Duplicates.** OpenedCareer's application links matched the exact Ashby requisitions for [M-KOPA Senior Backend Engineer II](https://openedcareer.com/jobs/34944/senior-backend-engineer-ii-net-m-kopa), [Senior Backend Engineer III](https://openedcareer.com/jobs/34945/senior-backend-engineer-iii-net-m-kopa) and Senior Manager, Credit and Analytics. The backend titles also appeared in HiringCafe and Himalayas. Where publisher links differ and requisition identity is unconfirmed, the report holds the match for review.

**Deadline check.** One Acre Fund's [Tupande Automation Engineering Lead](https://oneacrefund.org/vacancies/?gh_jid=8029869) listed Nairobi without specifying a work arrangement, but gave an application deadline of 26 September 2026. The similarly named AI Engineering Lead gave the same deadline. Both were excluded.

**Verified losses.** At least two old-feed vacancies are still publicly listed by the employer and absent from the proposed replacement. Camunda's [Senior Software Engineer, Backend – Data Streaming](https://jobs.ashbyhq.com/camunda/ffd8bcc4-f714-48cc-91a0-ad14e57bde98) and [Senior Product Designer](https://jobs.ashbyhq.com/camunda/a29de600-f2b1-4b7d-806b-0c3758cd34d9) have broad remote or EMEA labels without confirmed African hiring countries. The open/closed status of every remaining legacy aggregator listing has not been established. The machine-readable report and preview are local, not public.

**Protected snapshot.** The preview compared the ordered tuples of job ID, vacancy URL, title, employer and location before and after replacement for every card, including hidden pages. Counts were Corporate Staffing 1,694, Fuzu 406, BrighterMonday 251, Himalayas 275, Wellfound 44, MyJobMag 780, OpenedCareer 179, Elevolt 85 and HiringCafe 57. All matched. Snapshot SHA-256: `0a56b2bf9e77d63a25e49a5d051599209fc2f0277e6ff6c0a715ee6cf0d3dfce`.

**Verification.** Complete board inputs replayed twice with stable job IDs and counts. Local report and preview replayed byte-for-byte. Pilot tests exercise eligibility, deadline and tracking URL handling, prior-state preservation on timeouts and truncated XML, the retry gate and complete-board absence. Repository Python tests, frontend tests, Astro check and build passed. Chrome verified ten visible initial pilot cards, loading ten more and finding the Nairobi hybrid example in both panels. A complete live Workable import remains outstanding. The first eligible retry is 9 December at 11:14:41 EAT. The complete compressed fixture passed, including exact preservation of the supplied job URL. The published Workable documentation describes partner use and attribution. It does not establish separate TechKazi-specific syndication terms.

## Production cutover

Production uses the approved board manifest through `python -m ingest.main --source ats-direct --output-dir CANDIDATE_DIR`. GitHub Actions schedules ATS Direct every six hours and uses the same private-state checkout, deployment verification and concurrency group as the nine existing feeds. The Cloudflare Worker continues to dispatch those feeds at their existing times. The private state holds board checkpoints and accepted metadata. Failed boards retain their last completed snapshots.

The legacy group and its constituent sources are retired from production. Existing protected identities keep precedence. ATS candidates with ambiguous geography or a possible protected match are omitted from public data. The board manifest remains the production allowlist. The local discovery command can propose additions for review.

## Google discovery dry run

The discovery command searches Google through SerpApi and checks each result against
the employer ATS. It verifies the exact posting, confirms location and technical
category, and checks the ATS publication timestamp against the trailing seven days
in the report. A Greenhouse update timestamp alone cannot qualify a posting.
The report excludes matching posting IDs and URLs from the accepted TechKazi jobs.
It also holds normalized employer/title matches out of the verified total.

The command checks the account before searching and requires an active $0 Free plan.
It sends two searches per ATS without pagination and uses a 200-search cap
against account usage for the billing month. Supply `SERPAPI_API_KEY` as an environment
variable locally or as a GitHub Actions secret for the hosted run. The authenticated
Account API confirms usage without consuming a search.

Use an accepted TechKazi data checkout so the duplicate check covers all published
jobs. The Workable verifier uses the existing private checkpoint from a completed
download within the previous 24 hours. Workable leads remain pending when that
checkpoint is unavailable. The discovery command does not request the XML feed.

```sh
python -m pilot.search_discovery --data-dir .private-data \
  --report .ats-pilot/serpapi-report.json --include-direct-boards
```

The hosted equivalent is the existing M0 Source Discovery workflow with
`serpapi_dry_run=true` on the discovery branch. The JSON report includes counts
and direct ATS links, with separate and overlapping Kenya and Africa-remote
totals. This workflow only reads accepted records and produces a report.

### Expanded provider coverage

The production board manifest supports JazzHR XML, Lever Posting API, Teamtailor RSS
and Breezy HR career-site JSON in addition to Ashby, Greenhouse and Workable.
The four new feed adapters check each host's robots policy before fetching.
The expanded dry run checks 20 ATS and employer search families with a Kenya query
and an Africa-remote query for each. Other providers are verified using JobPosting
structured data on the public vacancy page when its published date and geography
are explicit. Search hits alone do not qualify. The 40-query dry run is manually
dispatched because running it daily would exceed the free allowance.

# atspoll

Polls public applicant-tracking-system APIs for early-career software engineering
roles, classifies each posting from the requisition text, and ranks the result by
how recently it was posted.

It exists to fix two specific failure modes in an F-1/OPT job search:

1. **Funnel timing.** Applying two or three weeks after a posting goes live puts
   you behind candidates already at final round. The tool reads boards daily and
   flags what was first seen in the last 24 hours, so a second poll the same day
   does not wipe the NEW column.
2. **Sponsorship guesswork.** H-1B tracker data describes a company's past, not
   this requisition's policy. The tool classifies from the primary source and
   always stores the clause it matched, so you read the sentence yourself.

No scraping of employer career HTML, no auth, no paid APIs. Greenhouse, Lever, and
Ashby expose public JSON boards. Workday career sites that expose the same
unauthenticated CXS jobs JSON the portal uses are also polled. Amazon.jobs and
Netflix (Phenom) publish their own search JSON. Apple, Google, and Tesla have no
public jobs JSON; their early-career apply links are pulled from the public
[SimplifyJobs/New-Grad-Positions](https://github.com/SimplifyJobs/New-Grad-Positions)
`listings.json` on GitHub (not from careers.google.com / jobs.apple.com /
tesla.com). Meta and Microsoft still have no usable public feed. iCIMS (Arm)
still has no public jobs JSON.

Target profile encoded in `config.yaml`: MS grad, F-1 OPT, graduation `2026-05`.
Anywhere in the United States is in scope, including US-remote.

## Install

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

Requires Python 3.11+.

## Files

| Path | Role |
| --- | --- |
| `config.yaml` | Your overrides: graduation date, company slugs, HTTP identity |
| `src/atspoll/defaults.yaml` | Packaged patterns (titles, sponsorship, ITAR, region, YOE) |
| `atspoll.db` | SQLite store: postings, runs, triage state |
| `.cache/atspoll` | Raw board responses, 1-hour TTL |

`config.yaml` is merged over the packaged defaults. Lists replace wholesale, they
do not merge: an override of `titles.exclude` must restate every phrase you want
to keep. `atspoll config dump` prints the effective merged config.

## Daily use

```bash
atspoll poll                    # fetch every configured board, classify, print
atspoll serve                   # local triage UI at http://127.0.0.1:8765
```

Typical morning: `poll`, then `serve`. The UI and CLI share `atspoll.db`.

```bash
atspoll poll --days 30          # widen the recency window (CLI default 14)
atspoll poll --csv out.csv      # also write a spreadsheet
atspoll poll --no-cache         # ignore the on-disk response cache
atspoll show                    # reprint from SQLite without fetching
atspoll show --new-only         # only rows first seen in the last 24 hours
atspoll show --evidence         # print the matched sponsorship clause inline
atspoll show --verdict NO       # include refusals / ITAR / clearance
atspoll show --all-regions      # include non-US locations
atspoll detail greenhouse:samsara:1234567
atspoll mark greenhouse:samsara:1234567 applied
atspoll dismiss greenhouse:samsara:1234567
atspoll dismiss greenhouse:samsara:1234567 --undo
atspoll stats
atspoll config dump
atspoll config companies
atspoll cache clear
```

Logs go to stderr, results to stdout, so `atspoll show --csv /dev/stdout` pipes
cleanly. Status values: `not_applied`, `applied`, `screening`, `rejected`,
`offer`.

## What a run looks like

First-day poll of 178 boards, 15 Aug 2026: **23,007** fetched, **1,141** kept,
**21,866** dropped. Kept verdicts: **YES 36 / SILENT 636 / NO 469**. Almost every
`NO` is `clearance_gated` (ITAR, citizenship, or clearance), which is why that
axis shrinks the pile more than the sponsorship clause. 65 T1/T2 rows have
`yoe_conflict` (2 explicit new-grad titles, 63 FDE/MTS) and sit at the bottom
instead of vanishing. The UI default (YES+SILENT, T1–T3, last 7 days) is **39
rows** — a morning pile, not a firehose. Title/region/YOE are aggressive on the
way in; what you actually triage is small.

Poll of 586 boards, 24 Aug 2026: **42,753** fetched, **2,159** kept. The UI
default is **94 rows** over 7 days and **213** over 14. The jump over the
15 Aug run came from three changes rather than from adding boards alone:

- Workday pagination stopped truncating. Tenants like Morningstar report the
  real total on the first page and `0` on every page after, and the list loop
  believed the later value, so every large Workday board stopped at one page.
  NVIDIA went from a partial page to 2,000 listed / 709 software postings.
- `tier_3_untitled` learned the titles it was missing: `software development
  engineer` (the standard SDE title), the AI-native roles (`ai engineer`,
  `applied ai engineer`, `applied scientist`, `research scientist`), quant
  (`quantitative developer`), and specialisms like `firmware engineer` and
  `performance engineer`. Worth ~12% more kept postings on the same fetch.
- Boards that answer `200` with an empty list are now reported (see below).

Sources are lopsided by design: SpaceX, Anduril, Palantir, and RocketLab are a
fifth of the database and almost entirely `NO`/`clearance_gated`. They cost
nothing to keep — the default view hides them — but they are why `kept` is much
larger than what you actually triage.

### CLI filters

`poll` and `show` take the same filters. Repeatable flags can be passed more than
once.

| Flag | Default |
| --- | --- |
| `--days N` | 14 |
| `--verdict` | everything except `NO` |
| `--tier` | T1–T4 (not internships / senior) |
| `--region` | `US` and unspecified / bare `Remote` |
| `--all-regions` | off |
| `--grad` | all |
| `--company`, `--source` | all configured |
| `--search` | substring on title, company, location |
| `--sort` | `default` (YOE conflict and outside-cohort sink, then recency, then sponsorship). `applied` is applied-date descending |
| `--new-only` / `--all` / `--include-dismissed` | live, not dismissed. `--new-only` is a 24-hour `first_seen_at` window, not "this run" |

## Web UI

`atspoll serve` binds `127.0.0.1:8765` (`--host`, `--port`, `--reload` if you
are editing templates). Two tabs share the same SQLite file:

- **Inbox** is the morning pile: sponsorship `YES` or `SILENT`, tiers 1–3,
  posted in the last 7 days, newest first, US plus unspecified locations,
  not yet applied.
- **Tracker** is the application log: applied, screening, rejected, and
  offer. All time, all verdicts and tiers, including jobs that have left
  the board. Sorted by applied date.

Filter state lives in the URL, so bookmark what you actually use. Marking a
row applied moves it from Inbox to Tracker.

- Sponsorship and tier are chip toggles; company and grad window sit under
  **More filters**. Tracker adds status chips.
- Rows first seen in the last 24 hours are marked **NEW**. A second poll the
  same day does not clear that flag.
- Click a row to read the matched sponsorship clause, stated years of
  experience, and graduation-window text. **Open posting** is in that panel.
- A T1/T2 row with a 3+ year bar stays visible, YOE marked with `!`, sorted
  to the bottom. Tiers 3/4 with that bar are dropped at poll time.
- Status and dismiss write to the same SQLite file the CLI uses. Recruiter and
  hiring-manager names appear in the row panel when the board publishes them
  (Greenhouse custom fields, occasionally the req itself). Most boards do not.
  The panel also has LinkedIn and Google searches scoped to that company,
  city, and role.
- The top bar shows live counts and how many rows match the current filters.
- Polling still belongs on the CLI or cron. **Poll now** is a convenience
  refresh.

Dark by default. No separate frontend build.

## What happens to a posting

Title tagging runs first and drops the large majority of a board (senior,
intern, and similar). Then, in order:

1. **Region.** Foreign-only locations are dropped. Any US city or "United
   States" keeps the posting, even on a mixed list.
2. **Years of experience.** A stated bar of 3+ **drops** tiers 3 and 4.
   Tiers 1 and 2 are **demoted** (`yoe_conflict`): kept, flagged, sorted low.
   A false-positive extractor must not silently delete a new-grad row.
3. **Sponsorship / ITAR / clearance.** Verdict and evidence are recorded.
   Structural gates are `NO` and hidden from the default view, not dropped from
   the database.
4. **Graduation window.** Recorded and used for sort order. Never dropped.

Kept rows are upserted into SQLite. Re-polling never overwrites triage state
(status, applied date, dismissals). `first_seen_at` is set once. **NEW** means
that timestamp is inside a 24-hour window (`runtime.new_window_hours`), not
"first seen in the latest run."

## Sponsorship taxonomy

Searching for the word "sponsorship" is useless on its own: it appears in
affirmative and negative clauses equally often. Every posting resolves to exactly
one of four verdicts, and negatives are evaluated first so that a posting carrying
both boilerplate goodwill and a specific refusal comes out as `NO`.

| Verdict | Meaning | What to do |
| --- | --- | --- |
| `YES` | Explicit commitment: "sponsorship available", "we sponsor H-1B", "will consider candidates requiring sponsorship" | Apply first |
| `SILENT` | Neither set matched. The most common outcome | Apply, and ask the recruiter early. Not a no |
| `CONFLICTED` | Both sets matched | Read the stored snippets before spending time |
| `NO` | Explicit refusal, or a structural gate: US-citizenship, security clearance, FedRAMP access tied to citizenship, or ITAR / export-control / US-person language | Excluded from the default view |

Two things worth stating plainly:

- **`SILENT` is not `NO`.** Most requisitions say nothing at all. Treating silence
  as refusal would discard the majority of the real opportunity set.
- **Vague goodwill is not a commitment.** A benefits line about "relocation and
  immigration support" classifies as `SILENT`, not `YES`. It is an HR perk blurb,
  not a statement about work authorization for this requisition.

### ITAR, citizenship, and clearance

I built a poller against public ATS JSON feeds — Greenhouse, Lever, Ashby, and
Workday CXS — because the interesting filter in an F-1 search is not the word
"sponsorship."
Most requisitions are silent on visas. The harder filter is export-control
language: ITAR, EAR, US-person, green card, the 8 U.S.C. refugee/asylee
boilerplate. That is not a sponsorship policy. It is a structural gate. An F-1
student cannot become a US person by filling out a form, and "eligible to obtain
authorizations from the State Department" is not a realistic OPT path. So that
clause is a hard no. The sentence is stored so I can read it, and those rows
are hidden from the morning view. Citizenship and clearance requirements go in
the same bucket. The sponsorship classifier is still there, but the thing that
actually shrinks the pile is export control.

They force verdict `NO`, set `clearance_gated`, and show as `NO itar` or
`NO clr`. Caught language includes US citizenship required, must be a US person,
active or obtainable clearance (Secret, TS/SCI), FedRAMP access that "may
include U.S. citizenship", ITAR / International Traffic in Arms / EAR, "lawful
permanent resident", refugee/asylee under 8 U.S.C., and "required
authorizations from the U.S. Department of State". "Experience with FedRAMP"
as a skill is not a gate. "No security clearance required" is not a gate.
Welcoming language ("US citizens and green card holders encouraged") stays
`SILENT`.

## Location (United States only)

| Classification | Examples | Fate |
| --- | --- | --- |
| `US` | `San Francisco, CA`, `Remote - US`, `Anywhere in the US`, `Europe, Canada, New York` | Kept |
| `NON_US` | `Prague`, `London, United Kingdom`, `Remote (Canada)`, `EMEA` | Dropped at poll time |
| `UNKNOWN` | bare `Remote`, `Hybrid`, `Unspecified`, empty | Kept (many US employers omit the country) |

If the location string mentions a US city, state, or "United States" **at all**,
it is `US`. NY + London and Europe + New York stay in because there is a US seat
to apply to. Prague-only does not.

`atspoll show --all-regions` and the UI checkbox **include non-US** surface the
foreign rows if you want to inspect them. Default queries are `US` + `UNKNOWN`.

## Early-career tiers

Titles are matched case-insensitively. Exclusions run first, then tiers in order,
first match wins.

- **Excluded** (`NOT_EARLY_CAREER`, dropped): senior, staff, principal, lead,
  manager, director, architect, `III`/`IV` as standalone tokens, and all
  internships, co-ops and apprenticeships. Apprenticeship programs almost
  universally exclude sponsorship and often bar applicants who already hold a
  bachelor's degree, so they are a systematic dead end here rather than a
  near-miss. Roman numerals match as whole tokens only, so `Software Engineer III`
  is excluded while `Division` is untouched. `II` is deliberately not an exclusion.
- **`TIER_1_EXPLICIT`** — unambiguous entry level: `Software Engineer I`,
  `Associate Software Engineer`, new grad, university graduate, rotational program.
- **`TIER_2_ADJACENT`** — entry-level titles that do software work and attract a
  fraction of the applicants: `Data Engineer I`, `Implementation Engineer`,
  `Forward Deployed Engineer`, `Member of Technical Staff`, `Associate Engineer`,
  and YC-style `Founding Engineer` (kept even when the req states 3+ years;
  those rows are demoted, not dropped).
- **`TIER_3_UNTITLED`** — a bare `Software Engineer` or `Data Engineer` with no
  seniority marker at all. Often open to entry level, not always.
- **`TIER_4_STRETCH`** — `Software Engineer II` and the same `II`/`2` suffix on any
  tier 2 title. Kept, tagged, and sorted last. Hidden from the UI default view
  (tiers 1–3 only); still in the CLI default.

## Years of experience

The body is scanned for a years-of-experience requirement. Where the figure sits
decides how it is read, because a requisition states years in several places and
the numbers are not interchangeable:

- Under a **required** heading (`Basic Qualifications`, `What You'll Bring`,
  `Requirements`) the bullets are conjunctive, so the **highest** line is the
  bar. Amazon asking for "3+ years of professional development" and "1+ years of
  object oriented design" is a three-year bar, not a one-year one.
- **Within one line** the lowest figure wins, because alternatives inside a
  bullet are a choice: "a BS and 4 years, or an MS and 2 years" is two years.
- Under a **preferred** or **nice to have** heading, nothing sets the bar. A
  posting that calls a qualification optional is not asking for it.
- **Outside any section** the lowest figure in the body wins: loose prose gives
  no way to tell a bar from a passing mention.

A bar does not have to contain the word "experience" — `5+ years building
platform infrastructure` counts, as long as the activity follows the figure
directly. Company history (`formed 15 years ago`, `for 10 years we have been
building`), other people's tenure (`alongside engineers with 10+ years`), age
floors (`18 years of age`) and degree equivalencies (`4+ years in lieu of a
degree`) are all ignored. An unstated bar is kept. The value is stored in
`stated_yoe`.

- **Tiers 3 and 4** drop if the bar is 3 or more.
- **Tiers 1 and 2** are demoted: kept, `yoe_conflict` set, sorted to the bottom,
  YOE shown in red with `!`. A "new grad" req that asks for 3+ years is
  mislabeled, but a false positive in the extractor must not silently delete the
  most valuable row type in the database.

Thresholds live under `gating` in `defaults.yaml`
(`tier_N_drop_if_yoe_at_least` / `tier_N_demote_if_yoe_at_least`).

## Graduation window

New grad requisitions frequently restrict to a cohort. The body is scanned for
month or season plus year near the words graduat, degree or completion, including
seasonal forms (`Fall 2026`, `Winter 2025`) and ranges (`December 2026 through
Summer 2027`). Your graduation month lives in `config.yaml` under
`graduation.date` (currently `2026-05`). Postings resolve to `INSIDE`, `OUTSIDE`
or `NONE_STATED`. `OUTSIDE` sorts to the bottom and is never dropped, because
employers do flex.

## Adding a company

The seed list is ~570 software / infra / AI / fintech boards, including midsize
product companies, recent-batch YC companies, Amazon.jobs, Netflix, and NVIDIA
Workday. Most are Greenhouse, Lever, or Ashby. Workday entries are the
career-site host plus site path, for example
`clearwateranalytics.wd1.myworkdayjobs.com/Clearwater_Analytics_Careers`. Slugs
are frequently not the company name. Verify before trusting.

| Source | Board URL | API |
| --- | --- | --- |
| Greenhouse | `job-boards.greenhouse.io/<slug>` | `boards-api.greenhouse.io/v1/boards/<slug>/jobs?content=true` |
| Lever | `jobs.lever.co/<slug>` | `api.lever.co/v0/postings/<slug>?mode=json` |
| Ashby | `jobs.ashbyhq.com/<slug>` | `api.ashbyhq.com/posting-api/job-board/<slug>` |
| Workday | `{tenant}.{cluster}.myworkdayjobs.com/{site}` | `POST .../wday/cxs/{tenant}/{site}/jobs` (the portal's own JSON; no HTML scrape) |
| Amazon | `amazon.jobs` | `GET amazon.jobs/en/search.json` |
| Netflix | `explore.jobs.netflix.net` | `GET .../api/apply/v2/jobs` (Phenom JSON) |
| GitHub lists | slug `simplify` | `GET raw.githubusercontent.com/SimplifyJobs/New-Grad-Positions/dev/.github/scripts/listings.json` (Apple / Google / Tesla apply links only) |

Add the slug under the matching source in `config.yaml`, then run `atspoll poll`.
A slug that 404s is reported at the end of the run under **Unresolved slugs** and
never crashes the run. Fix it and re-run. Workday boards that return 401 are
blocked the same way Shopify is — the feed exists but is not public.

A slug whose company has moved to a different ATS usually does not 404. The old
board keeps answering `200` with an empty list, which is indistinguishable from a
healthy board with no openings, so it drops out of the run without saying
anything. Those are reported separately under **Empty boards**. Unlike a 404 they
do not fail the run, because a board can legitimately be empty for a day. If one
persists, look the company up again: it has usually moved. Reddit, Vercel,
Mercury, Airtable, Marqeta, and JetBrains had all moved to Greenhouse.

To find a Workday board without guessing, note that the CXS endpoint answers
`422` for an unknown tenant/cluster but `404` for a known tenant with an unknown
site. Probing `https://{tenant}.{cluster}.myworkdayjobs.com/wday/cxs/{tenant}/
ZZBOGUSZZ/jobs` across clusters therefore locates the tenant first, and only then
do you have to guess the site path.

The value of the tool scales with company count and costs nothing per company, so
harvest slugs in bulk: search `site:job-boards.greenhouse.io` and
`site:jobs.lever.co` for your target verticals and take the slug out of each URL.
Two hundred slugs is a better use of this than twenty. For Workday, copy the
`myworkdayjobs.com` host and the site path from the public career URL. Large
Workday boards (GE Vernova, Palo Alto Networks, NVIDIA) paginate the list and
only fetch requisition text for software-shaped titles, so a 2,000-job board
does not download every non-software req. Amazon.jobs is queried for software
engineer / intern / new-grad titles; Netflix is the same idea on Phenom.

Apple, Google, and Tesla apply links come from the SimplifyJobs new-grad JSON,
not from those employers' career sites. Those rows have no requisition text, so
sponsorship stays `SILENT` until you open the apply URL. Closed listings on the
GitHub file are skipped. Meta and Microsoft are still out: no public jobs JSON
and they are not on that filtered GitHub slice.

## Adding a source

Subclass `BaseAdapter`, implement `url(slug)` and `parse(slug, payload)` returning
`Posting` records, and register the class in `src/atspoll/adapters/__init__.py`.
The pipeline, store, classifier and UI need no changes. Greenhouse, Lever, Ashby,
Workday, Amazon, Netflix, and GitHub lists are already registered. Workday and
Netflix override `collect()` to paginate; Amazon paginates `search.json`; GitHub
lists are one GET of listings.json filtered to Apple / Google / Tesla.

## Editing patterns without touching code

Title, sponsorship (including ITAR and clearance), region, years-of-experience,
and graduation patterns live in YAML (`src/atspoll/defaults.yaml`, overridable
from `config.yaml`). Entries are literal phrases matched case-insensitively with
word-boundary awareness; prefix an entry with `re:` to supply a raw regex.

`atspoll config dump` prints the effective merged config, which is the easiest
starting point for an override.

Unquoted `NO` / `YES` in YAML are booleans. Quote them (`hide_verdicts: ["NO"]`).
Sponsorship pattern groups are named `negative` / `positive` for the same reason.

Every verdict stores `matched_evidence`: the pattern that fired plus roughly 200
characters of surrounding text. The classifier is a heuristic and you should read
the clause before acting on it. That is the point of the tool, not a caveat.

## Operational notes

- Async `httpx` with a bounded semaphore, default 10 concurrent requests.
- Per-host throttle with jitter and a descriptive User-Agent. These are free
  public endpoints and the tool should stay a good citizen on them. Put a real
  contact address in `config.yaml` `http.user_agent`.
- Retries with 1s/2s/4s backoff on 429 and 5xx only. A 404 means the slug is
  wrong, so it is never retried.
- Raw responses are cached to `.cache/atspoll` with a TTL so repeated development
  runs do not re-hit the APIs. `atspoll poll --no-cache` bypasses it;
  `atspoll cache clear` deletes the files.
- SQLite is the persistent store. Schema migrations are additive (e.g. `region`).

## Non-goals

No auto-apply. No LinkedIn or Indeed scraping, both of which prohibit it and both
of which will block you. No paid APIs. No iCIMS. No HTML scraping of career
pages. Workday is polled only through the public CXS JSON the career site
already loads; boards that return 401 stay out. Apple / Google / Tesla career
HTML stays out; their GitHub-list apply links are a secondary source without
req text. Poll, classify, triage.

## Tests

```bash
pytest
```

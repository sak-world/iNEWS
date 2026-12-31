# Project iNEWS
Interactive newspaper. i = interactive.
- `tn-ta/` Tamil Nadu Tamil edition (live)
- `world-en/` Worldwide English edition (future)
- `shared/` shared astro/icons/styles
- `archive/` dated editions

## Feed registry

Edit sources through Admin DB or `collector/feed-directory.json`. The registry holds one entry per URL. The inventory ID links health reports to each source. The configured ID preserves the ID used in collection history. Keep both stable.

| Route | Collection |
| --- | --- |
| main | Enabled sources contribute to the existing pool. The Live Wire flag controls candidate selection. |
| district | Tamil Google searches run for the selected districts. |
| samayam | Enabled district supplements run in GitHub Actions for selected, enabled districts. |
| regional | Verified Tamil newspaper listing pages support district discovery only. |
| review | Discovery and manual evaluation only. |
| reference | Informational links only. |

Admin updates the registry and generates `collector/feeds.json` for legacy readers. Never edit the generated file by hand. After a manual change run `python3 collector/registry.py --export` and review both files. Run `python3 collector/registry.py` to verify compatibility without writing. The district catalog still defines geographic mappings. Markdown and OPML imports do not override saved settings.

Samayam and unconfigured sources never enter the main pool. Disable a district supplement to pause it without affecting the Google search. Disabling the district search also stops its supplements. Re-enabling a previously configured Samayam URL skips the local network probe because access can differ by region. A changed URL still requires validation.

## Local source editor

From the repository root, run `python3 collector/dev_server.py` and open
[Admin DB](http://127.0.0.1:8001/admin/). Python 3.12 or newer works with
the standard library.

1. Open **Manage feeds**. Add a feed or choose **Edit** to change, disable
   or remove one. Keep the feed ID stable so the dashboard can connect it to
   past collections. Only use public HTTPS URLs without secrets.
2. **Test feed** checks for headlines with article links and publication dates.
   Saving checks new or changed sources before enabling them. Edits write to
   `collector/feed-directory.json` in this checkout. Review the diff before committing.
3. Select **Collect main feeds** to refresh Admin DB. This does not change Live Wire.
   The dashboard checks for updated files every minute. Its two clocks
   distinguish collection time from the publication time of the newest
   story in the published Live Wire file.

The editor listens on the local loopback interface. Use it on a trusted machine.
Static hosting serves the dashboard and feed configuration read-only. The
published files are public. No browser password or repository token is used.

## Collector

Run the same pipeline as the workflow with
`python3 collector/collect.py && python3 collector/livewire.py`.
Run offline tests with `python3 -m unittest discover -s collector/tests -t collector`.

- Enabled feeds contribute to the deduplicated pool. The Live Wire option
  makes a feed eligible for Tamil news selection. The main edition applies
  only its topic block and duplicate check to the published stories.
- The collector writes only `admin/snapshot.json`. Live Wire copy in
  `tn-ta/livewire.json` and `tn-ta/district-livewire.json` is written by a
  separate publisher (the Muse agent). Do not write those files here.
- The snapshot contains feed results, headlines, links, publication times
  and candidate indexes. The full pool stays local.
- Requests identify themselves as `iNEWS-RSS-Reader/1.0` and are spaced out per
  site. A busy site (HTTP 429 or 503) gets one retry. If a feed still fails, its
  stories from the last snapshot are reused for up to six hours. Admin DB shows
  the error and the number reused.
- Feeds listed in `TN_ONLY` in `collector/livewire.py` carry only Tamil Nadu
  news. Their headlines skip the place check but not the topic filter.
- If all feeds fail, the collection exits with an error and keeps the
  previous snapshot.
- The workflow runs whenever a Live Wire file is published on `main`, so each
  publish refreshes the stories for the next one. A 15-minute schedule is the
  backup, and it can also be started by hand. Runs on a branch never overlap.
- Only a run on the default branch commits the snapshot. Launching it on a
  feature branch tests the pipeline without publishing changes.

### Website listings

Choose **Manage feeds → Add feed → Website (HTML)** for a public listing
you have permission to collect. Enter its HTTPS URL and use **Test website**
to check the count, newest publication time and a sample title before saving.
Website sources use `"type": "website"` in `collector/feed-directory.json`. An omitted
type or `"type": "rss"` uses the existing RSS reader.

The reader makes one listing request and follows normal redirects. It reads
UTF-8 JSON-LD articles with `datePublished`, or HTML `article` cards with
a heading, link and `time datetime` including a timezone. It skips undated
entries and duplicates. It does not run JavaScript or crawl linked pages.
Available descriptions stay in the local pool. Muse still writes Live Wire.

## Tamil district news

In Admin DB, open **Collect districts**, select a direction, individual district,
failed feeds or all enabled districts and press **Start collection**. Opening
the dropdown makes no requests. The CLI requires an explicit selection, e.g.
`python3 collector/district_news.py --target central`. The same choices work
in GitHub Actions manual runs with `north`, `south`, `west`, `east`, `central`,
a district ID, `failed` or `all`.

Cloudflare dispatches the district workflow every three minutes, rotating
through North, South, West, East and Central once per 15-minute cycle.
GitHub accepts manual and API dispatches only. If Cloudflare is paused,
use a manual dispatch to collect districts until it resumes.
The Live Wire collector skips district IDs. District news runs independently
of Muse. Successful checks within five minutes are skipped. Each checkout
keeps its own times, failures and retry deadlines in `admin/district-status.json`.
The collector spaces requests to Google by at least three seconds.

The district catalog maps the 38 Tamil search feeds in `collector/feed-directory.json`
to files under `tn-ta/district/`. District IDs run from `GN-TA-01` through `GN-TA-38`. These are Google News
searches for the previous 24 hours. Alternate names and OR terms can produce
ambiguous matches. The collector checks titles and available descriptions
for conflicting locations. Stories with no named district can still appear.
Search coverage and indexing times vary.

The district worker also checks DailyThanthiTN and HinduTamilTN once per nonempty
batch. It reuses their enabled registry URLs and shares the downloads with
summary enrichment. A local headline takes precedence over place names in a
summary. Without a headline location, the opening of the summary must identify
a single district. Only Tamil stories with an accepted summary from the last
24 hours can enter through this path. The worker writes to selected districts
only for discovery. Its existing summary queue still covers all districts.
Run `python3 collector/hybrid_preview.py --direct --districts all --port 8008`
to compare a read-only sample at `http://127.0.0.1:8008/report.json`.
Without a selection file, the standalone district worker only enriches existing stories.

### Regional newspaper discovery

The regional collector reads enabled `regional` routes from the registry.
Dinamani, Dinamalar and Dinakaran have district listings. Maalai Malar and
Maalai Murasu provide broader pages, whose stories require local evidence.
One worker handles each publisher sequentially with three seconds between
requests. Busy responses pause that publisher and preserve the retry deadline
in the existing district cache. Other publishers and earlier stages can finish.

The workflow passes the same selected district IDs to all discovery stages.
A normal direction has a 90-second fetch budget for regional pages. Timed-out
or unavailable sources do not clear existing stories. Admin shows each page's
most recent check and the last batch's publisher comparison. Each unique count
measures which new summarized headlines drop out of the visible top 50 when
one publisher is omitted. This is headline-level attribution, not a count of
distinct real-world events. Shared and displaced headlines mean these totals
can differ from the net increase.

Start a read-only all-district sample with
`python3 collector/regional_collect.py --preview --port 8009`. Allow a few
minutes for collection. Open [Admin](http://127.0.0.1:8009/admin/#directory)
or [district popups](http://127.0.0.1:8009/tn-ta/district/). This preview
uses local history plus the direct RSS sample as the baseline. No publication
or scheduled collection is triggered. The website checks confirm parsing,
not permission to republish. Review publisher terms before public deployment.

### District history

Each successful run merges unique headlines, keeps available descriptions
and ranks eligible stories from the last seven days. The popup shows up to
50 per district, with summaries first and newest first within each group.
District JSON retains the union of the 50 selected stories and the newest
50 candidates (at most 100) so new headlines can still gain summaries.
Admin measures coverage against the visible selection. Failed requests leave
the prior file intact. A rate limit pauses further requests for that run.
The UI hides expired stories even if collection has failed. For all 38 districts,
Dinamani headlines from Google News can receive a complete description
from the corresponding publisher listing when the title matches exactly.

For Daily Thanthi and Hindu Tamil Thisai, the district collector uses the
enabled DailyThanthiTN and HinduTamilTN feeds as optional description sources.
It requires a matching publisher, headline and publication timestamp, then
tries the RSS description, a complete introductory sentence from RSS content,
and article metadata. Each batch fetches a publisher feed at most once and
checks at most three article pages per publisher. Successful descriptions are
reused from district history. Admin coverage counts only visible stories.
These lookups never introduce new headlines or require the Live Wire collector.

Thanthi TV and Maalai Malar use dated Tamil Nadu listing cards. Dinakaran
uses its advertised district pages where available. Dinamalar uses its RSS, dated district listings
and, when the excerpt is incomplete, a title-checked public article lead.
These four lookups run only for Google results credited to that publisher.
They require an exact cleaned headline and publication second. Dinamalar
also accepts a unique match one, two or three minutes earlier in its RSS.
Dinamalar district listing times are compared at minute precision in IST.
Ambiguous matches are skipped. The batch reuses each listing and caps
article requests at three per publisher. A failed lookup leaves the headline
subject to the usual quality filters.

### District background enrichment

Headline collection writes Google News article references to the ignored
`collector/.district-state/` directory. Reader JSON never needs the publisher
or URL. Keep that directory out of static deployments. The local Admin server
wakes a single worker after a successful district batch and every 15 minutes
while running. On the command line, run `python3 collector/district_worker.py`
after district collection. GitHub Actions runs enrichment after collection and
publishes headlines and summaries in a single commit when files change.
If enrichment fails, collected headlines can still be published.
The Actions cache provides best-effort persistence. Cache
eviction can lose pending retries. New collection rebuilds references.

The worker uses the publisher, original Google URL, cleaned headline and
publication second for reuse. It rechecks district visibility after enrichment.
Only supported publishers are queued. An exact listing match can supply a
publisher URL for later metadata checks if the listing changes. Failed
lookups retry after 15 minutes, 1 hour, 4 hours and then every 12 hours,
respecting longer publisher pauses. Entries expire seven days after publication.
Each run starts at most 80 lookups within a 60-second window. In-flight
requests can finish later. Admin reports queued entries per district including
hidden headlines. Repeated stories can share one lookup across districts.

The collector marks unanswered questions and incomplete price, weather,
outage and restriction notices as suppressed when no description is available.
These rows can remain among the newest candidates. Admin reports the hidden
count. The popup filters them before pagination. A later summary restores visibility.

Kanniyakumari requires a district or known local place name in the headline
or description. New unmatched results are excluded before the history limit.
Older unmatched rows are hidden until they expire.

Open a district from the direction selector to see ten articles per page.
An open, visible popup checks for changes every five minutes and on returning
to the tab. The district website badge remains available on empty or failed
feeds. There is no external archive in this phase.

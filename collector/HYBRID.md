# Local district pilot

Run from the repository root with Python 3.

    python3 -B collector/hybrid_preview.py --opml collector/tests/publishers.opml

Open http://127.0.0.1:8004/tn-ta/district/ and select Chengalpattu, Dindigul, Nilgiris or Tirunelveli. Compare visible summaries at http://127.0.0.1:8004/report.json. Candidates are counted before merging and suppression. Each restart collects once. Other districts use their checked-in JSON.

Replace the sample path with a local Feeder OPML export outside the repository. Remove private subscriptions before use. Nested folders are supported. Only public HTTPS RSS 2.0 feeds matching enabled non-Google sources are selected automatically. For additional public sources, review each URL and repeat `--approve-url https://example.org/news.rss` for each exact URL in the export. Disabled configured sources stay disabled. Never pass secrets on the command line. The export contains subscriptions and does not sync automatically.

Use `--districts nilgiris,dindigul` to narrow the run. The `all` option requests publisher pages across all enabled districts and can take several minutes. Publisher listings run separately from OPML. A source with zero parsed rows needs review before relying on it.

Only new Tamil candidates from the last 24 hours with usable publisher text are merged into the seven-day local history. The preview reuses existing suppression, duplicate checks and summary-first ordering. Town matching uses Tamil stems and district context for ambiguous names. Check locality, duplicate stories, editorial quality and publisher reuse permissions before publication. No workflow writes or production scheduling are enabled.

## Feed directory and health report

From the repository root, run the following commands in order.

    python3 -B collector/registry.py
    python3 -B collector/feed_health.py
    python3 -B collector/hybrid_preview.py --admin-only --port 8007

Open http://127.0.0.1:8007/admin/#directory. The Admin preview accepts no writes and starts no workers. The directory also works in the existing local development server. Reload report reads the latest local sample without triggering requests to publishers.

The editable source list is collector/feed-directory.json. Run `python3 -B collector/feed_directory.py` to compare the optional original Markdown against the registry. This comparison only reports missing entries. It never replaces Admin edits. Repaired URLs are marked for review. The 47 references include two SACHET resources and 38 district sites.

The default audit checks enabled or unconfigured Tamil publisher RSS candidates. It skips English, Atom, reference pages and Google searches. It spaces requests per host and defers remaining requests on DNS failure, throttling or two consecutive errors. Each full audit replaces admin/feed-health.json, which Git ignores. To update up to ten Tamil RSS or search entries while keeping the other measurements, run a targeted check after any publisher cooldown.

    python3 -B collector/feed_health.py --only NEWS-TA-01 NEWS-TA-02

Fresh means a dated item in the 24 hours before sampling. Summary eligibility uses the preview's Tamil lead checks. District matches use district and town keywords. Duplicate comparison uses normalized headlines within each feed and the local district snapshots. Different wording may hide overlap. Counts are per source and should not be added to predict popup totals. Review relevance and reuse rights separately. An empty local report leaves the inventory available without measured results. These commands do not activate sources, publish news or schedule checks.

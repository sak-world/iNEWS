# Project iNEWS
Interactive newspaper. i = interactive.
- `tn-ta/` Tamil Nadu Tamil edition (live)
- `world-en/` Worldwide English edition (future)
- `shared/` shared astro/icons/styles
- `archive/` dated editions

## Local RSS editor

From the repository root, run `python3 collector/dev_server.py` and open
[Admin DB](http://127.0.0.1:8001/admin/). Python 3.12 or newer works with
the standard library.

1. Open **Manage feeds**. Add a feed or choose **Edit** to change, disable
   or remove one. Keep the feed ID stable so the dashboard can connect it to
   past collections. Only use public HTTPS RSS URLs without secrets.
2. **Test feed** checks for headlines with article links and publication dates.
   Saving checks new or changed sources before enabling them. Edits write to
   `collector/feeds.json` in this checkout. Review the diff before committing.
3. Select **Collect now** to refresh Admin DB. This does not change Live Wire.
   The dashboard checks for updated files every minute. Its two clocks
   distinguish collection time from the publication time of the newest
   story in the published Live Wire file.

The editor listens on the local loopback interface. Use it on a trusted machine.
Static hosting serves the dashboard and feed configuration read-only. The
published files are public. No browser password or repository token is used.

## Collector

Run the same pipeline as the workflow with
`python3 collector/collect.py && python3 collector/livewire.py`.
Run offline tests with `python3 -m unittest discover -s collector`.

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

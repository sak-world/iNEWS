from datetime import datetime, timezone

from feeds import POOL, fetch_feed, load_feeds, write_json


def collect(feeds):
    seen, report = {}, []
    wire = {f["id"] for f in feeds if f["livewire"]}
    for feed in feeds:
        if not feed["enabled"]:
            continue
        source = feed["id"]
        status = {key: feed[key] for key in ("id", "name", "livewire")}
        report.append(status)
        try:
            items, stats = fetch_feed(feed)
        except ValueError as exc:
            status.update(count=0, error=str(exc))
            print(source, "ERR", exc)
            continue
        status.update(stats)
        print(source, stats["count"], "items")
        for item in items:
            # A copy from a general feed must not hide a Live Wire source.
            old = seen.get(item["id"])
            if not old or (old["source"] not in wire and source in wire):
                seen[item["id"]] = item

    return {"collected_at": datetime.now(timezone.utc).isoformat(),
            "feeds": report, "count": len(seen), "items": list(seen.values())}


def collect_pool():
    pool = collect(load_feeds())
    if not pool["count"]:
        raise ValueError("No feeds delivered stories. Keeping the previous publication.")
    write_json(POOL, pool, indent=1)
    print("pool", pool["count"], POOL)
    return pool


if __name__ == "__main__":
    try:
        collect_pool()
    except ValueError as exc:
        raise SystemExit(str(exc)) from None

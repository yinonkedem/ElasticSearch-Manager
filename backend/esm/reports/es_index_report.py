#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
es_index_report.py -- Elasticsearch index-pattern inventory for air-gapped hosts.

Standard library only (Python 3.6+). No pip, no internet, no CDN.  ES Manager builds its
cluster report with this same file (from what it collects), and ships it on its own in the
bundle (tools/es_index_report.py) for hosts without the portal.

What it does
  1. Reads index metadata from Elasticsearch 7.x-9.x (_cat/indices, bytes=b, plus
     _data_stream, _cluster/health, _cat/allocation and the disk settings of
     _cluster/settings; all read-only, the monitor privilege is enough) or from a saved
     JSON dump of _cat/indices.
  2. Organises indices as  system -> subsystem pattern -> indices:
       system     = first word before the first '-' or '_'
       subsystem  = second word, without a trailing number (nnn01 -> nnn)
       aaa_xxx_2024.01.01, aaa_xxx-eu, aaa_xxx01  ->  system aaa, pattern aaa_xxx*
       bbb-yyy-000001, bbb-yyy                    ->  system bbb, pattern bbb-yyy*
       ccc-2024.01.01 (no subsystem word)         ->  system ccc, pattern ccc-*
     A data stream is one pattern, under its own name; its backing .ds- indices are its
     members.  For Elastic's naming scheme <type>-<dataset>-<namespace> (logs-, metrics-,
     traces-...) the system is the dataset's first word: logs-orders.events-prod -> orders.
  3. Per pattern and per system: index count, primary / replica / total shards, docs,
     total store (primaries + replicas), primary store, average index size, average
     primary shard size, share of cluster footprint, oldest/newest index.
  4. Writes a single self-contained HTML report (search, sort, filter, drill-down,
     CSV export) plus optional CSV / JSON.

Examples
  # live cluster, prompt for password
  ./es_index_report.py --url https://es01:9200 --user elastic --cacert /etc/es/ca.crt

  # password from env, also write CSV + JSON
  ES_PASSWORD=secret ./es_index_report.py --url https://es01:9200 --user elastic --csv --json

  # offline: dump on one host, report on another
  curl -s -u elastic 'https://es01:9200/_cat/indices?format=json&bytes=b&h=index,health,status,pri,rep,docs.count,store.size,pri.store.size,creation.date' > indices.json
  ./es_index_report.py --from-file indices.json

  # track real growth over time: run monthly with the same history file
  ./es_index_report.py --url http://es01:9200 --user elastic --history /var/lib/es-report/history.json

  # run as a small web site that refreshes every 30 minutes
  ES_PASSWORD=secret ./es_index_report.py --url http://es01:9200 --user elastic --serve --port 8080 --interval 30

  # force your own pattern for some indices (fnmatch syntax, first match wins)
  ./es_index_report.py --url http://es01:9200 --user elastic --pattern 'aaa_legacy*'
"""

import argparse
import base64
import csv
import datetime
import fnmatch
import getpass
import hmac
import http.server
import json
import os
import re
import socketserver
import ssl
import statistics
import sys
import threading
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter, OrderedDict
from typing import Any, Dict, List, Optional, Tuple

__version__ = "1.1.0"


def N_(text):
    """Marks a text of the page for translation (ES Manager shows the page in Hebrew too)."""
    return text


CAT_COLUMNS = "index,health,status,pri,rep,docs.count,store.size,pri.store.size,creation.date"

# --------------------------------------------------------------------------- #
# Elasticsearch access
# --------------------------------------------------------------------------- #


def build_ssl_context(args):
    if not args.url.lower().startswith("https"):
        return None
    if args.insecure:
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
    else:
        ctx = ssl.create_default_context(cafile=args.cacert) if args.cacert else ssl.create_default_context()
    if args.cert:
        ctx.load_cert_chain(args.cert, args.key)
    return ctx


def es_get(args, ctx, path, params=None):
    url = args.url.rstrip("/") + path
    if params:
        url += "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"Accept": "application/json"})
    if args.api_key:
        req.add_header("Authorization", "ApiKey " + args.api_key)
    elif args.user:
        token = base64.b64encode("{}:{}".format(args.user, args.password or "").encode("utf-8")).decode(
            "ascii"
        )
        req.add_header("Authorization", "Basic " + token)
    try:
        if ctx is not None:
            resp = urllib.request.urlopen(req, timeout=args.timeout, context=ctx)
        else:
            resp = urllib.request.urlopen(req, timeout=args.timeout)
        with resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = e.read()[:600].decode("utf-8", "replace")
        raise CollectError("HTTP {} from {}\n{}".format(e.code, path, body), status=e.code) from e
    except urllib.error.URLError as e:
        raise CollectError("Cannot reach {}: {}".format(args.url, e.reason)) from e
    except ValueError as e:
        raise CollectError("Response from {} is not valid JSON: {}".format(path, e)) from e
    except OSError as e:  # socket timeout, reset, ...
        raise CollectError("Connection to {} failed: {}".format(args.url, e)) from e


class CollectError(Exception):
    def __init__(self, message, status=None):
        Exception.__init__(self, message)
        self.status = status


def fetch_live(args):
    """Returns (index rows, meta, cluster raw data).  Health and disk are optional:
    a user without those privileges still gets the index report."""
    ctx = build_ssl_context(args)
    info = es_get(args, ctx, "/") or {}
    target = "/_cat/indices"
    if args.index_filter:
        target += "/" + urllib.parse.quote(args.index_filter, safe=",*")
    rows = es_get(args, ctx, target, {"format": "json", "bytes": "b", "h": CAT_COLUMNS, "s": "index"})
    meta = {
        "source": args.url,
        "cluster_name": info.get("cluster_name", "unknown"),
        "es_version": (info.get("version") or {}).get("number", "unknown"),
    }
    raw = {"warnings": []}
    for key, path, params in (
        ("health", "/_cluster/health", None),
        ("allocation", "/_cat/allocation", {"format": "json", "bytes": "b"}),
        ("settings", "/_cluster/settings", {"flat_settings": "true", "include_defaults": "true"}),
        ("data_streams", "/_data_stream", {"expand_wildcards": "all"}),
    ):
        try:
            raw[key] = es_get(args, ctx, path, params)
        except CollectError as e:
            raw[key] = None
            if key == "data_streams" and e.status in (400, 404):
                continue  # a version without data streams
            raw["warnings"].append("{}: {}".format(path, str(e).splitlines()[0]))
    raw["settings"] = disk_settings(raw.get("settings"))
    attach_streams(rows, streams_of(raw.pop("data_streams", None)))
    return rows, meta, raw


def streams_of(response: Any) -> Dict[str, Dict[str, Any]]:
    """{data stream: {"hidden", "system", "indices"}} from GET _data_stream."""
    out = {}
    for ds in (response or {}).get("data_streams") or []:
        if ds.get("name"):
            out[ds["name"]] = {
                "hidden": bool(ds.get("hidden")),
                "system": bool(ds.get("system")),
                "indices": [i.get("index_name") for i in ds.get("indices") or []],
            }
    return out


def attach_streams(rows: List[Dict[str, Any]], streams: Dict[str, Dict[str, Any]]) -> None:
    """Marks each backing index with its data stream, so it is grouped under the stream's name
    instead of being skipped as a .ds- internal index."""
    backing = {}
    for name, ds in streams.items():
        for index in ds["indices"]:
            backing[index] = name
    for r in rows:
        stream = backing.get(r.get("index") or r.get("i"))
        if stream:
            info = streams[stream]
            r["data_stream"] = stream
            r["internal"] = info["hidden"] or info["system"] or stream.startswith(".")


def load_file(path):
    try:
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except (OSError, ValueError) as e:
        die("Cannot read {}: {}".format(path, e))
    if isinstance(data, dict):  # tolerate {"indices":[...]} wrappers
        data = data.get("indices") or data.get("rows") or []
    if not isinstance(data, list):
        die("{} must contain the JSON array returned by _cat/indices?format=json".format(path))
    return data, {"source": os.path.abspath(path), "cluster_name": "from file", "es_version": "unknown"}, None


# --------------------------------------------------------------------------- #
# Parsing helpers
# --------------------------------------------------------------------------- #

_SIZE_UNITS = {"b": 1, "kb": 1024, "mb": 1024**2, "gb": 1024**3, "tb": 1024**4, "pb": 1024**5}
_SIZE_RE = re.compile(r"^\s*([\d.]+)\s*([kmgtp]?b)?\s*$", re.I)


def to_int(v):
    if v is None or v == "":
        return 0
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return 0


def to_bytes(v):
    """Accepts raw byte counts (bytes=b) and also human sizes like '1.2gb'."""
    if v is None or v == "":
        return 0
    if isinstance(v, (int, float)):
        return int(v)
    m = _SIZE_RE.match(str(v))
    if not m:
        return 0
    return int(float(m.group(1)) * _SIZE_UNITS[(m.group(2) or "b").lower()])


def human_bytes(n):
    n = float(n or 0)
    for unit in ("B", "KB", "MB", "GB", "TB", "PB"):
        if abs(n) < 1024 or unit == "PB":
            return "{:.0f} {}".format(n, unit) if unit == "B" else "{:.2f} {}".format(n, unit)
        n /= 1024.0


def iso_from_ms(ms):
    if not ms:
        return ""
    return datetime.datetime.fromtimestamp(ms / 1000.0, datetime.timezone.utc).strftime("%Y-%m-%d %H:%M")


def die(msg):
    sys.stderr.write("error: " + msg + "\n")
    sys.exit(2)


# --------------------------------------------------------------------------- #
# Pattern detection
# --------------------------------------------------------------------------- #
# Checked in priority order; the right-most match of the first regex that hits wins.
RE_DAILY = re.compile(r"(?<!\d)((?:19|20)\d{2})([-._]?)(0[1-9]|1[0-2])\2(0[1-9]|[12]\d|3[01])(?!\d)")
RE_ISOWEEK = re.compile(r"(?<!\d)((?:19|20)\d{2})[-._]?[wW](5[0-3]|[1-4]\d|0[1-9]|[1-9])(?!\d)")
RE_YEARNUM = re.compile(  # YYYY.MM or YYYY.ww -- resolved per group later
    r"(?<!\d)((?:19|20)\d{2})([-._]?)(5[0-3]|[1-4]\d|0[1-9])(?!\d)"
)
RE_YEAR = re.compile(r"(?<![\d])((?:19|20)\d{2})(?![\d])")
RE_ROLLOVER = re.compile(r"^(.*[-_])(\d{4,6})$")
RE_TRAIL_COUNTER = re.compile(r"^[-_.]?\d{1,6}$")


def _last(regex, s):
    m = None
    for m in regex.finditer(s):
        pass
    return m


def derive(name):
    """Return (pattern, kind, period_key, yearnum_value)."""
    for kind, rx in (
        ("daily", RE_DAILY),
        ("weekly", RE_ISOWEEK),
        ("yearnum", RE_YEARNUM),
        ("yearly", RE_YEAR),
    ):
        m = _last(rx, name)
        if not m:
            continue
        prefix, suffix = name[: m.start()], name[m.end() :]
        if RE_TRAIL_COUNTER.match(suffix):  # -000001 rollover counter after the date
            suffix = ""
        if kind == "yearly" and not prefix:
            continue  # a bare "2023" is not a series
        if kind == "daily":
            key = "{}-{}-{}".format(m.group(1), m.group(3), m.group(4))
            num = None
        elif kind == "weekly":
            key = "{}-W{:02d}".format(m.group(1), int(m.group(2)))
            num = None
        elif kind == "yearnum":
            key = "{}-{}".format(m.group(1), m.group(3))
            num = int(m.group(3))
        else:
            key = m.group(1)
            num = None
        return prefix + "*" + suffix, kind, key, num
    r = RE_ROLLOVER.match(name)
    if r and r.group(1).strip("-_"):
        return r.group(1) + "*", "rollover", r.group(2), None
    return name, "static", None, None


def resolve_granularity(members):
    kinds = {m["_kind"] for m in members} - {"static"}
    if not kinds:
        return "no date"
    if len(kinds) > 1:
        return "mixed"
    kind = kinds.pop()
    if kind != "yearnum":
        return kind
    nums = [m["_num"] for m in members if m["_num"] is not None]
    if nums and max(nums) > 12:
        return "weekly"
    created = sorted(m["created_ms"] for m in members if m["created_ms"])
    if len(created) >= 2:
        gaps = [(b - a) / 86400000.0 for a, b in zip(created, created[1:]) if b > a]
        if gaps and statistics.median(gaps) < 15:
            return "weekly"
    return "monthly"


# --------------------------------------------------------------------------- #
# Aggregation
# --------------------------------------------------------------------------- #

HEALTH_RANK = {"green": 0, "yellow": 1, "red": 2}


def normalise(rows, include_system):
    """Rows in the shape of _cat/indices, optionally with "data_stream" (its backing index),
    "internal" (a system or hidden index; else: a name starting with a dot), "docs_top"
    (documents without nested ones) and "owner" ({"id", "name"} of its ES Manager project)."""
    out = []
    for r in rows:
        name = r.get("index") or r.get("i")
        if not name:
            continue
        stream = r.get("data_stream") or None
        internal = r.get("internal")
        if internal is None:
            internal = (stream or name).startswith(".")
        if internal and not include_system:
            continue
        pri = to_int(r.get("pri"))
        rep = to_int(r.get("rep"))
        docs = r.get("docs_top")
        out.append(
            {
                "index": name,
                "data_stream": stream,
                "owner": r.get("owner"),
                "health": (r.get("health") or "unknown").lower(),
                "status": (r.get("status") or "open").lower(),
                "pri": pri,
                "rep": rep,
                "shards": pri * (1 + rep),
                "docs": to_int(docs if docs is not None else r.get("docs.count")),
                "store_bytes": to_bytes(r.get("store.size")),
                "pri_store_bytes": to_bytes(r.get("pri.store.size")),
                "created_ms": to_int(r.get("creation.date")),
            }
        )
    return out


RE_DATEWORD = re.compile(r"^\d[\d.wW]*$")  # 2024.01.01, 202401, 000001, 2024w05


def split_name(name, sep_re):
    """Return (system, separator, subsystem).

    aaa_xxx-2024.01.01 -> ('aaa', '_', 'xxx')
    aaa-nnn01          -> ('aaa', '-', 'nnn')      trailing number dropped
    ccc-2024.01.01     -> ('ccc', '-', '')         date/counter is not a subsystem
    customers          -> ('customers', '', '')
    """
    lead = "." if name.startswith(".") else ""
    body = name[len(lead) :]
    m = sep_re.search(body)
    if not m or m.start() == 0:
        return lead + body, "", ""
    system, sep, rest = lead + body[: m.start()], m.group(0), body[m.end() :]
    m2 = sep_re.search(rest)
    word = rest[: m2.start()] if m2 else rest
    if not word or RE_DATEWORD.match(word):
        return system, sep, ""
    return system, sep, re.sub(r"\d+$", "", word) or word


# Elastic's data stream naming scheme: <type>-<dataset>-<namespace>.
RE_STREAM_SCHEME = re.compile(r"^(logs|metrics|traces|synthetics|profiling)-([^-]+)-(.+)$")


def separators_re(separators: str = "-_") -> Any:
    return re.compile("[" + re.escape(separators) + "]")


def stream_words(stream: str, separators: str = "-_") -> Tuple[str, str]:
    """(system, subsystem) of a data stream.  In <type>-<dataset>-<namespace> the system is
    the dataset's first word (logs-orders.events-prod -> orders, events); other data streams
    follow the naming rule like index names."""
    m = RE_STREAM_SCHEME.match(stream)
    if not m:
        system, _, sub = split_name(stream, separators_re(separators))
        return system, sub
    words = [w for w in re.split("[." + re.escape(separators) + "]", m.group(2)) if w]
    system = words[0] if words else m.group(2)
    sub = ""
    if len(words) > 1 and not RE_DATEWORD.match(words[1]):
        sub = re.sub(r"\d+$", "", words[1]) or words[1]
    return system, sub


def system_of(name: str, separators: str = "-_", data_stream: Optional[str] = None) -> str:
    """The system of an index, a pattern or a data stream, by the naming rule: its first word."""
    if data_stream:
        return stream_words(data_stream, separators)[0]
    return split_name(name, separators_re(separators))[0]


def group_indices(indices, explicit_patterns, sep_re, separators="-_"):
    """Assign every index to a (system, pattern).  --pattern wins over the naming rule; a data
    stream is one pattern, under its own name."""
    groups = OrderedDict()
    for ix in indices:
        name = ix["index"]
        _, kind, key, num = derive(name)  # date info for type + ordering
        ix["_kind"], ix["_key"], ix["_num"] = kind, key, num
        stream = ix.get("data_stream")
        forced = next(
            (
                p
                for p in explicit_patterns
                if fnmatch.fnmatchcase(name, p) or (stream and fnmatch.fnmatchcase(stream, p))
            ),
            None,
        )
        sub = None
        if forced:
            pattern, stream = forced, None
            system = split_name(forced, sep_re)[0].rstrip("*") or forced
        elif stream:
            pattern = stream
            system, sub = stream_words(stream, separators)
        else:
            system, sep, sub = split_name(name, sep_re)
            if sub:
                pattern = system + sep + sub + "*"
            elif sep:
                pattern = system + sep + "*"
            else:
                pattern = name
        g = groups.setdefault(
            pattern, {"system": system, "subsystem": sub, "stream": bool(stream), "members": []}
        )
        g["members"].append(ix)

    total_store = sum(ix["store_bytes"] for ix in indices) or 1
    result = []
    for pattern, grp in groups.items():
        members = grp["members"]
        n = len(members)
        pri = sum(m["pri"] for m in members)
        rep = sum(m["pri"] * m["rep"] for m in members)
        store = sum(m["store_bytes"] for m in members)
        pstore = sum(m["pri_store_bytes"] for m in members)
        ordered = sorted(members, key=lambda m: (m["_key"] or "", m["created_ms"], m["index"]))
        if grp["stream"]:
            subsystem = grp["subsystem"] or "-"
        else:
            subsystem = pattern[len(grp["system"]) :].strip(separators + "*") or "-"
        gran = "data stream" if grp["stream"] else resolve_granularity(members)
        for m in members:
            m["_month"], m["_month_src"] = data_month(m, gran)
        health = Counter(m["health"] for m in members)
        worst = max(health, key=lambda h: HEALTH_RANK.get(h, 3))
        owners = OrderedDict()
        for m in members:
            if m.get("owner"):
                owners.setdefault(m["owner"].get("id"), m["owner"])
        result.append(
            {
                "pattern": pattern,
                "system": grp["system"],
                "subsystem": subsystem,
                "granularity": gran,
                "index_count": n,
                "pri_shards": pri,
                "rep_shards": rep,
                "total_shards": pri + rep,
                "docs": sum(m["docs"] for m in members),
                "store_bytes": store,
                "pri_store_bytes": pstore,
                "avg_index_bytes": store // n if n else 0,
                "avg_pri_index_bytes": pstore // n if n else 0,
                "avg_pri_shard_bytes": pstore // pri if pri else 0,
                "max_index_bytes": max(m["store_bytes"] for m in members),
                "pct": round(100.0 * store / total_store, 3),
                "health": worst,
                "health_counts": dict(health),
                "closed": sum(1 for m in members if m["status"] == "close"),
                "replicas": sorted({m["rep"] for m in members}),
                "first": ordered[0]["index"],
                "last": ordered[-1]["index"],
                "owners": sorted(owners.values(), key=lambda o: str(o.get("name", "")).lower()),
                "unowned": sum(1 for m in members if not m.get("owner")),
                "first_created": iso_from_ms(
                    min((m["created_ms"] for m in members if m["created_ms"]), default=0)
                ),
                "last_created": iso_from_ms(max((m["created_ms"] for m in members), default=0)),
                "members": [
                    {
                        "index": m["index"],
                        "health": m["health"],
                        "status": m["status"],
                        "pri": m["pri"],
                        "rep": m["rep"],
                        "shards": m["shards"],
                        "docs": m["docs"],
                        "store_bytes": m["store_bytes"],
                        "pri_store_bytes": m["pri_store_bytes"],
                        "created": iso_from_ms(m["created_ms"]),
                        "month": m["_month"],
                        "month_src": m["_month_src"],
                    }
                    for m in ordered
                ],
            }
        )
    result.sort(key=lambda g: g["store_bytes"], reverse=True)
    return result


# --------------------------------------------------------------------------- #
# Growth: storage per month / year
# --------------------------------------------------------------------------- #


def data_month(ix, gran):
    """Month (YYYY-MM) the index's data belongs to: the date in its name when it has
    one, otherwise its creation date.  Returns (month, 'name'|'created'|None)."""
    kind, key = ix["_kind"], ix["_key"]
    try:
        if kind == "daily":
            return key[:7], "name"
        if kind == "weekly" or (kind == "yearnum" and gran == "weekly"):
            y, w = key.split("-W") if "-W" in key else key.split("-")
            d = datetime.datetime.strptime("{}-W{:02d}-1".format(y, int(w)), "%G-W%V-%u")
            return d.strftime("%Y-%m"), "name"
        if kind == "yearnum":
            return key, "name"
    except ValueError:
        pass
    if ix["created_ms"]:
        return iso_from_ms(ix["created_ms"])[:7], "created"
    return None, None


def _next_month(ym):
    y, m = int(ym[:4]), int(ym[5:7])
    return "{:04d}-{:02d}".format(y + m // 12, m % 12 + 1)


def _bucket(period):
    return {
        "period": period,
        "store_bytes": 0,
        "pri_store_bytes": 0,
        "index_count": 0,
        "docs": 0,
        "by_system": {},
    }


def _add(b, system, m):
    b["store_bytes"] += m["store_bytes"]
    b["pri_store_bytes"] += m["pri_store_bytes"]
    b["index_count"] += 1
    b["docs"] += m["docs"]
    x = b["by_system"].setdefault(system, {"s": 0, "p": 0, "n": 0})
    x["s"] += m["store_bytes"]
    x["p"] += m["pri_store_bytes"]
    x["n"] += 1


def _finish(rows):
    """Cumulative size and change vs the previous period.  No change is given when
    either period is incomplete, since comparing 2 months with 12 means nothing."""
    cum = 0
    prev = None
    for r in rows:
        cum += r["store_bytes"]
        r["cumulative_bytes"] = cum
        ok = prev is not None and prev["store_bytes"] and not prev["partial"] and not r["partial"]
        r["change_pct"] = (
            round(100.0 * (r["store_bytes"] - prev["store_bytes"]) / prev["store_bytes"], 1) if ok else None
        )
        prev = r
    return rows


def build_timeline(groups, now):
    months, undated = {}, {"index_count": 0, "store_bytes": 0}
    src = Counter()
    for g in groups:
        for m in g["members"]:
            if not m["month"]:
                undated["index_count"] += 1
                undated["store_bytes"] += m["store_bytes"]
                continue
            src[m["month_src"]] += 1
            _add(months.setdefault(m["month"], _bucket(m["month"])), g["system"], m)
    if not months:
        return {"months": [], "years": [], "undated": undated, "sources": dict(src)}

    cur_month, cur_year = now.strftime("%Y-%m"), now.strftime("%Y")
    ordered, ym, last = [], min(months), max(months)
    while ym <= last:  # fill gaps so a quiet month shows as 0
        ordered.append(months.get(ym, _bucket(ym)))
        ym = _next_month(ym)
    years = OrderedDict()
    for r in ordered:
        y = years.setdefault(r["period"][:4], _bucket(r["period"][:4]))
        for k in ("store_bytes", "pri_store_bytes", "index_count", "docs"):
            y[k] += r[k]
        for sysname, x in r["by_system"].items():
            t = y["by_system"].setdefault(sysname, {"s": 0, "p": 0, "n": 0})
            for k in ("s", "p", "n"):
                t[k] += x[k]
    for r in ordered:
        r["partial"] = r["period"] >= cur_month
    years = list(years.values())
    for y in years:
        # incomplete: current year, or a year whose data only starts after January.  A year with no
        # data at all (a gap between older and newer indices) is a quiet year: 0, and complete.
        starts = min(
            (r["period"] for r in ordered if r["period"][:4] == y["period"] and r["index_count"]),
            default=None,
        )
        y["partial"] = y["period"] >= cur_year or (starts is not None and starts[5:] != "01")
        y["months"] = sum(1 for r in ordered if r["period"][:4] == y["period"] and not r["partial"])
    return {"months": _finish(ordered), "years": _finish(years), "undated": undated, "sources": dict(src)}


def growth_stats(rows, window):
    full = [r for r in rows if not r["partial"]]
    recent = full[-window:]
    out = {
        "avg": (sum(r["store_bytes"] for r in recent) // len(recent)) if recent else 0,
        "window": len(recent),
        "last": full[-1] if full else None,
        "prev": full[-2] if len(full) > 1 else None,
        "peak": max(full, key=lambda r: r["store_bytes"]) if full else None,
    }
    return out


def update_history(path, meta, tot, systems):
    """Append this run's totals to a JSON history file and return all snapshots
    for this cluster.  Run the tool regularly (e.g. cron, monthly) to measure real growth."""
    hist = []
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as fh:
                hist = json.load(fh)
            if not isinstance(hist, list):
                die("{} is not a history file written by this tool".format(path))
        except ValueError as e:
            die("Cannot parse history file {}: {}".format(path, e))
    same_day = [
        i
        for i, h in enumerate(hist)
        if h.get("cluster") == meta["cluster_name"] and str(h.get("time", ""))[:10] == meta["generated"][:10]
    ]
    for i in reversed(same_day):  # keep one snapshot per day: the latest
        del hist[i]
    hist.append(
        {
            "time": meta["generated"],
            "cluster": meta["cluster_name"],
            "store_bytes": tot["store_bytes"],
            "pri_store_bytes": tot["pri_store_bytes"],
            "index_count": tot["index_count"],
            "docs": tot["docs"],
            "by_system": {x["system"]: x["store_bytes"] for x in systems},
        }
    )
    d = os.path.dirname(os.path.abspath(path))
    os.makedirs(d, exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(hist, fh, indent=1)
    os.replace(tmp, path)
    return [h for h in hist if h.get("cluster") == meta["cluster_name"]]


# --------------------------------------------------------------------------- #
# Cluster health, disk and runway
# --------------------------------------------------------------------------- #

DISK = "cluster.routing.allocation.disk."
DEFAULT_LOW = 0.85  # cluster.routing.allocation.disk.watermark.low
DEFAULT_HEADROOM = 200 * 1024**3  # 8.5+: the most free space a large disk is asked to keep
RE_NUMBER = re.compile(r"^\d+(\.\d+)?$")


def disk_settings(response: Any) -> Optional[List[Dict[str, Any]]]:
    """The disk allocation settings of GET _cluster/settings?flat_settings=true (and
    include_defaults=true when available): [transient, persistent, defaults]."""
    if not isinstance(response, dict):
        return None
    return [
        {k: v for k, v in (response.get(section) or {}).items() if k.startswith(DISK)}
        for section in ("transient", "persistent", "defaults")
    ]


def parse_watermark(value: Any) -> Optional[Tuple[str, float]]:
    """'85%' or '0.85' -> ('ratio', 0.85); '500gb' -> ('bytes', 536870912000); else None."""
    text = str(value if value is not None else "").strip().lower()
    if not text:
        return None
    try:
        if text.endswith("%"):
            ratio = float(text[:-1]) / 100.0
            return ("ratio", ratio) if 0 < ratio <= 1 else None
        if RE_NUMBER.match(text):
            ratio = float(text)
            return ("ratio", ratio) if 0 < ratio <= 1 else None
    except ValueError:
        return None
    size = to_bytes(text)
    return ("bytes", float(size)) if size > 0 and not RE_NUMBER.match(text) else None


def _version(value):
    numbers = [int(n) for n in re.findall(r"\d+", str(value or ""))[:3]]
    return tuple(numbers + [0] * (3 - len(numbers)))


def low_watermark(sections: Optional[List[Dict[str, Any]]], version: Any = None) -> Dict[str, Any]:
    """The low disk watermark: {"kind": "ratio"|"bytes"|"off", "value", "headroom", "explicit"}.
    Transient settings win over persistent ones, and those over the defaults."""
    found = list(sections or []) + [{}, {}, {}]
    transient, persistent, defaults = found[0], found[1], found[2]

    def pick(key):
        for section in (transient, persistent):
            if key in section:
                return section[key], True
        return defaults.get(key), False

    enabled, _ = pick(DISK + "threshold_enabled")
    if str(enabled).lower() == "false":
        return {"kind": "off", "value": None, "headroom": None, "explicit": True}
    value, explicit = pick(DISK + "watermark.low")
    kind, number = parse_watermark(value) or ("ratio", DEFAULT_LOW)
    headroom = None
    if kind == "ratio":
        raw, raw_explicit = pick(DISK + "watermark.low.max_headroom")
        if raw is not None:
            size = to_bytes(raw) if str(raw).strip() != "-1" else 0
            # The default headroom applies only while the watermark itself is the default.
            headroom = size if size and (raw_explicit or not explicit) else None
        elif not explicit and _version(version) >= (8, 5, 0):
            headroom = DEFAULT_HEADROOM
    return {"kind": kind, "value": number, "headroom": headroom, "explicit": explicit}


def watermark_limit(total: int, watermark: Dict[str, Any]) -> int:
    """How many bytes a node may use before it reaches the low watermark."""
    if not total:
        return 0
    if watermark["kind"] == "off":
        return int(total)
    if watermark["kind"] == "bytes":
        return int(max(0, total - watermark["value"]))
    limit = total * watermark["value"]
    if watermark.get("headroom"):
        limit = max(limit, total - watermark["headroom"])
    return int(limit)


def watermark_out(watermark: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "kind": watermark["kind"],
        "pct": round(watermark["value"] * 100, 1) if watermark["kind"] == "ratio" else None,
        "free_bytes": int(watermark["value"]) if watermark["kind"] == "bytes" else None,
        "headroom_bytes": watermark.get("headroom"),
        "explicit": watermark.get("explicit"),
    }


def watermark_text(w):
    """The watermark in words, for the terminal."""
    if w["kind"] == "off":
        return "off (disk thresholds are disabled)"
    if w["kind"] == "bytes":
        return "{} free".format(human_bytes(w["free_bytes"]))
    pct = "{:g}%".format(w["pct"])
    return pct + (" or {} free".format(human_bytes(w["headroom_bytes"])) if w.get("headroom_bytes") else "")


def _parse_time(s):
    return datetime.datetime.strptime(s[:19], "%Y-%m-%d %H:%M:%S")


def growth_rate(history, timeline):
    """Bytes per day.  Prefer measured history (>= 7 days span); otherwise fall back
    to the average data per month of the last 12 complete months."""
    if len(history) >= 2:
        days = (_parse_time(history[-1]["time"]) - _parse_time(history[0]["time"])).total_seconds() / 86400
        if days >= 7:
            return (history[-1]["store_bytes"] - history[0]["store_bytes"]) / days, "measured", round(days)
    st = growth_stats(timeline["months"], 12)
    if st["window"]:
        return st["avg"] / 30.44, "data_per_month", st["window"]
    return 0.0, None, None


def allocation_nodes(allocation):
    """Data nodes and unassigned shards from _cat/allocation."""
    nodes, unassigned = [], 0
    for a in allocation or []:
        if (a.get("node") or "") == "UNASSIGNED":
            unassigned += to_int(a.get("shards"))
            continue
        total = to_bytes(a.get("disk.total"))
        if not total:
            continue
        nodes.append(
            {
                "node": a.get("node") or "?",
                "host": a.get("host") or "",
                "ip": a.get("ip") or "",
                "shards": to_int(a.get("shards")),
                "indices_bytes": to_bytes(a.get("disk.indices")),
                "used_bytes": to_bytes(a.get("disk.used")),
                "avail_bytes": to_bytes(a.get("disk.avail")),
                "total_bytes": total,
            }
        )
    return nodes, unassigned


def build_cluster(raw, history, timeline, version=None, growth=None):
    """Health, disk per data node, headroom before the low watermark, and the runway.
    raw: {"health", "allocation" (or "nodes" already built), "settings", "warnings"}.
    growth: (bytes per day, method, basis) measured elsewhere; else from history or timeline."""
    if not raw:
        return None
    if raw.get("nodes") is not None:
        nodes, unassigned = [dict(n) for n in raw["nodes"]], None
    else:
        nodes, unassigned = allocation_nodes(raw.get("allocation"))
    watermark = low_watermark(raw.get("settings"), version)
    for n in nodes:
        total = n["total_bytes"]
        n["limit_bytes"] = watermark_limit(total, watermark)
        n["limit_pct"] = round(100.0 * n["limit_bytes"] / total, 1) if total else None
        n["percent"] = round(100.0 * n["used_bytes"] / total, 1) if total else 0.0
    nodes.sort(key=lambda n: n["percent"], reverse=True)
    h = raw.get("health") or {}
    per_day, method, basis = growth if growth is not None else growth_rate(history, timeline)
    disk_total = sum(n["total_bytes"] for n in nodes)
    disk_used = sum(n["used_bytes"] for n in nodes)
    headroom = sum(max(0, n["limit_bytes"] - n["used_bytes"]) for n in nodes)
    return {
        "status": h.get("status"),
        "nodes": h.get("number_of_nodes"),
        "data_nodes": h.get("number_of_data_nodes"),
        "active_primary_shards": h.get("active_primary_shards"),
        "active_shards": h.get("active_shards"),
        "relocating_shards": h.get("relocating_shards"),
        "initializing_shards": h.get("initializing_shards"),
        "unassigned_shards": h.get("unassigned_shards", unassigned),
        "active_shards_percent": h.get("active_shards_percent_as_number"),
        "disk_nodes": nodes,
        "disk_total": disk_total,
        "disk_used": disk_used,
        "headroom_bytes": int(headroom),
        "watermark": watermark_out(watermark),
        "growth_per_day": per_day,
        "growth_method": method,
        "growth_basis": basis,
        "runway_days": round(headroom / per_day) if per_day and per_day > 0 and nodes else None,
        "warnings": raw.get("warnings", []),
    }


def build_payload(args, rows, meta, raw):
    meta["history_source"] = "file" if args.history else None
    meta["docs_include_nested"] = True  # _cat/indices docs.count counts nested documents
    return build_report(
        rows,
        meta,
        raw,
        separators=args.separators,
        patterns=args.pattern,
        include_system=args.include_system,
        history_path=args.history,
    )


def build_report(
    rows: List[Dict[str, Any]],
    meta: Dict[str, Any],
    raw: Optional[Dict[str, Any]],
    separators: str = "-_",
    patterns: Optional[List[str]] = None,
    include_system: bool = False,
    history_path: Optional[str] = None,
    history: Optional[List[Dict[str, Any]]] = None,
    growth: Optional[Tuple[float, Optional[str], Optional[int]]] = None,
    now: Optional[datetime.datetime] = None,
    allow_empty: bool = False,
) -> Dict[str, Any]:
    """The whole report: patterns, systems, totals, storage per month and year, history, cluster.
    history: snapshots measured elsewhere (ES Manager); else read and updated from history_path."""
    indices = normalise(rows, include_system)
    if not indices and not allow_empty:
        raise CollectError(
            "No indices returned. Check --index-filter, permissions (monitor privilege), "
            "or use --include-system."
        )
    sep_re = separators_re(separators)
    groups = group_indices(indices, list(patterns or []), sep_re, separators)
    systems = system_rollup(groups)
    tot = totals(groups)
    now = now or datetime.datetime.now(datetime.timezone.utc)
    meta.update(
        {
            "generated": now.strftime("%Y-%m-%d %H:%M:%S"),
            "timezone": "UTC",
            "tool_version": __version__,
            "include_system": include_system,
            "explicit_patterns": list(patterns or []),
            "separators": separators,
            "projects": bool(meta.get("projects")) or any(g["owners"] for g in groups),
        }
    )
    timeline = build_timeline(groups, now)
    if history is None:
        history = update_history(history_path, meta, tot, systems) if history_path else []
    return {
        "meta": meta,
        "totals": tot,
        "groups": groups,
        "systems": systems,
        "timeline": timeline,
        "history": history,
        "history_file": os.path.abspath(history_path) if history_path else "",
        "cluster": build_cluster(raw, history, timeline, meta.get("es_version"), growth),
    }


ADDITIVE = (
    "index_count",
    "pri_shards",
    "rep_shards",
    "total_shards",
    "docs",
    "store_bytes",
    "pri_store_bytes",
)


def system_rollup(groups):
    systems = OrderedDict()
    for g in groups:
        s = systems.setdefault(
            g["system"],
            dict(
                {k: 0 for k in ADDITIVE},
                system=g["system"],
                patterns=[],
                pct=0.0,
                owners=OrderedDict(),
                unowned=0,
            ),
        )
        s["patterns"].append(g["pattern"])
        s["pct"] = round(s["pct"] + g["pct"], 3)
        for k in ADDITIVE:
            s[k] += g[k]
        for o in g["owners"]:
            s["owners"].setdefault(o.get("id"), o)
        s["unowned"] += g["unowned"]
    out = list(systems.values())
    for s in out:
        s["owners"] = sorted(s["owners"].values(), key=lambda o: str(o.get("name", "")).lower())
        s["pattern_count"] = len(s["patterns"])
        s["avg_index_bytes"] = s["store_bytes"] // s["index_count"] if s["index_count"] else 0
    out.sort(key=lambda s: s["store_bytes"], reverse=True)
    return out


def totals(groups):
    t = {
        k: sum(g[k] for g in groups)
        for k in (
            "index_count",
            "pri_shards",
            "rep_shards",
            "total_shards",
            "docs",
            "store_bytes",
            "pri_store_bytes",
        )
    }
    t["patterns"] = len(groups)
    t["systems"] = len({g["system"] for g in groups})
    t["avg_index_bytes"] = t["store_bytes"] // t["index_count"] if t["index_count"] else 0
    return t


# --------------------------------------------------------------------------- #
# Output writers
# --------------------------------------------------------------------------- #

CSV_FIELDS = [
    "system",
    "subsystem",
    "pattern",
    "granularity",
    "index_count",
    "pri_shards",
    "rep_shards",
    "total_shards",
    "docs",
    "store_bytes",
    "pri_store_bytes",
    "avg_index_bytes",
    "avg_pri_index_bytes",
    "avg_pri_shard_bytes",
    "max_index_bytes",
    "pct",
    "health",
    "closed",
    "first",
    "last",
    "first_created",
    "last_created",
    "projects",
]


def write_csv(path, groups):
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(CSV_FIELDS + ["store_human", "avg_index_human"])
        for g in groups:
            row = dict(g, projects="; ".join(str(o.get("name", "")) for o in g["owners"]))
            w.writerow(
                [row[k] for k in CSV_FIELDS]
                + [human_bytes(g["store_bytes"]), human_bytes(g["avg_index_bytes"])]
            )


def write_timeline_csv(path, timeline):
    with open(path, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        w.writerow(
            [
                "unit",
                "period",
                "system",
                "index_count",
                "store_bytes",
                "pri_store_bytes",
                "store_human",
                "partial",
            ]
        )
        for unit in ("months", "years"):
            for r in timeline[unit]:
                w.writerow(
                    [
                        unit[:-1],
                        r["period"],
                        "ALL",
                        r["index_count"],
                        r["store_bytes"],
                        r["pri_store_bytes"],
                        human_bytes(r["store_bytes"]),
                        r["partial"],
                    ]
                )
                for sysname, x in sorted(r["by_system"].items()):
                    w.writerow(
                        [
                            unit[:-1],
                            r["period"],
                            sysname,
                            x["n"],
                            x["s"],
                            x["p"],
                            human_bytes(x["s"]),
                            r["partial"],
                        ]
                    )


def write_json(path, payload):
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, indent=2)


def _script_json(value):
    data = json.dumps(value, separators=(",", ":"))
    return data.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")


RTL_LANGUAGES = ("he", "ar", "fa", "ur")


def render_html(payload: Dict[str, Any], strings: Optional[Dict[str, str]] = None, lang: str = "en") -> str:
    """The self-contained page.  strings: translations of PAGE_STRINGS (English when left out)."""
    strings = strings or {}
    title = strings.get(TITLE, TITLE).replace("{name}", str(payload["meta"]["cluster_name"]))
    rtl = lang.split("-")[0].lower() in RTL_LANGUAGES
    return (
        HTML_TEMPLATE.replace("__LANG__", _esc(lang))
        .replace("__DIR__", "rtl" if rtl else "ltr")
        .replace("__TITLE__", _esc(title))
        .replace("__STRINGS__", _script_json(strings))
        .replace("__DATA__", _script_json(payload))
    )


def write_html(path, payload):
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(render_html(payload))


def _esc(s):
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def print_summary(groups, tot, limit):
    cols = [
        ("Pattern", 40, "pattern", str),
        ("System", 14, "system", str),
        ("Type", 9, "granularity", str),
        ("Idx", 6, "index_count", str),
        ("Pri", 6, "pri_shards", str),
        ("Rep", 6, "rep_shards", str),
        ("Total", 12, "store_bytes", human_bytes),
        ("Avg/idx", 12, "avg_index_bytes", human_bytes),
    ]
    line = "  ".join(h.ljust(w) if i < 3 else h.rjust(w) for i, (h, w, _, _) in enumerate(cols))
    print(line)
    print("-" * len(line))
    for g in groups[:limit]:
        cells = []
        for i, (_, w, k, fmt) in enumerate(cols):
            v = fmt(g[k])
            if i < 2 and len(v) > w:
                v = v[: w - 1] + "~"
            cells.append(v.ljust(w) if i < 3 else v.rjust(w))
        print("  ".join(cells))
    if len(groups) > limit:
        print("... {} more patterns in the HTML report".format(len(groups) - limit))
    print("-" * len(line))
    print(
        "{} systems, {} patterns, {} indices, {} primary + {} replica shards, {} total, avg index {}".format(
            tot["systems"],
            tot["patterns"],
            tot["index_count"],
            tot["pri_shards"],
            tot["rep_shards"],
            human_bytes(tot["store_bytes"]),
            human_bytes(tot["avg_index_bytes"]),
        )
    )


def print_growth(timeline, history):
    months, years = timeline["months"], timeline["years"]
    if not months:
        return
    print()
    print("Storage by year of data (indices that exist today)")
    print("{:<8}  {:>8}  {:>12}  {:>9}  {:>12}".format("Year", "Indices", "Size", "vs prev", "Cumulative"))
    print("-" * 57)
    for y in years:
        ch = "" if y["change_pct"] is None else "{:+.1f}%".format(y["change_pct"])
        print(
            "{:<8}  {:>8}  {:>12}  {:>9}  {:>12}".format(
                y["period"] + ("*" if y["partial"] else ""),
                y["index_count"],
                human_bytes(y["store_bytes"]),
                ch,
                human_bytes(y["cumulative_bytes"]),
            )
        )
    print()
    print("Last 12 months")
    print("{:<8}  {:>8}  {:>12}  {:>9}".format("Month", "Indices", "Size", "vs prev"))
    print("-" * 43)
    for r in months[-12:]:
        ch = "" if r["change_pct"] is None else "{:+.1f}%".format(r["change_pct"])
        print(
            "{:<8}  {:>8}  {:>12}  {:>9}".format(
                r["period"] + ("*" if r["partial"] else ""),
                r["index_count"],
                human_bytes(r["store_bytes"]),
                ch,
            )
        )
    st = growth_stats(months, 12)
    if st["window"]:
        print(
            "Average per month over the last {} full months: {}".format(st["window"], human_bytes(st["avg"]))
        )
    print("* = incomplete period (still in progress, or the year the data starts); no % change shown for it")
    if timeline["undated"]["index_count"]:
        print(
            "{} indices ({}) have neither a date in their name nor a creation date and are not counted".format(
                timeline["undated"]["index_count"], human_bytes(timeline["undated"]["store_bytes"])
            )
        )
    if len(history) >= 2:
        a, b = history[-2], history[-1]
        print(
            "Measured since previous run ({} -> {}): {} -> {} ({:+.2f} GB)".format(
                a["time"],
                b["time"],
                human_bytes(a["store_bytes"]),
                human_bytes(b["store_bytes"]),
                (b["store_bytes"] - a["store_bytes"]) / 1024.0**3,
            )
        )


def print_cluster(c):
    if not c:
        return
    print()
    if c["status"]:
        print(
            "Cluster health: {}  nodes {} (data {})  active shards {}  unassigned {}".format(
                c["status"].upper(), c["nodes"], c["data_nodes"], c["active_shards"], c["unassigned_shards"]
            )
        )
    if c["disk_nodes"]:
        print(
            "Disk: {} used of {} ({:.1f}%), {} free before the low watermark ({})".format(
                human_bytes(c["disk_used"]),
                human_bytes(c["disk_total"]),
                100.0 * c["disk_used"] / c["disk_total"],
                human_bytes(c["headroom_bytes"]),
                watermark_text(c["watermark"]),
            )
        )
        if c["runway_days"] is not None:
            how = (
                "measured over {} days".format(c["growth_basis"])
                if c["growth_method"] == "measured"
                else "from data per month, ignores retention"
            )
            print(
                "At {}/day ({}) that is about {} days".format(
                    human_bytes(c["growth_per_day"]), how, c["runway_days"]
                )
            )
    for w in c["warnings"]:
        print("note: could not read " + w)


def print_systems(systems, limit):
    multi = systems
    print()
    head = "{:<28}  {:>8}  {:>6}  {:>7}  {:>12}  {:>7}".format(
        "System", "Patterns", "Idx", "Shards", "Total", "Share"
    )
    print(head)
    print("-" * len(head))
    for s in multi[:limit]:
        print(
            "{:<28}  {:>8}  {:>6}  {:>7}  {:>12}  {:>6.2f}%".format(
                s["system"][:28],
                s["pattern_count"],
                s["index_count"],
                s["total_shards"],
                human_bytes(s["store_bytes"]),
                s["pct"],
            )
        )
    if len(systems) > limit:
        print("... {} more systems in the HTML report".format(len(systems) - limit))


# --------------------------------------------------------------------------- #
# CLI
# --------------------------------------------------------------------------- #


def parse_args(argv):
    p = argparse.ArgumentParser(
        description="Group Elasticsearch indices into patterns and report shard/storage metrics.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__.split("Examples", 1)[-1],
    )
    src = p.add_mutually_exclusive_group(required=True)
    src.add_argument("--url", help="Cluster URL, e.g. https://es01:9200")
    src.add_argument("--from-file", metavar="JSON", help="Saved output of _cat/indices?format=json&bytes=b")
    p.add_argument("--user", help="Basic-auth user (password: --password, $ES_PASSWORD, or prompt)")
    p.add_argument("--password", help="Basic-auth password (prefer $ES_PASSWORD; argv is visible in ps)")
    p.add_argument("--api-key", help="Base64 'id:api_key' value for ApiKey auth (or $ES_API_KEY)")
    p.add_argument("--cacert", help="CA bundle (PEM) used to verify the cluster certificate")
    p.add_argument("--cert", help="Client certificate (PEM) for mutual TLS")
    p.add_argument("--key", help="Client key (PEM) for mutual TLS")
    p.add_argument("--insecure", action="store_true", help="Skip TLS verification (lab use only)")
    p.add_argument("--timeout", type=int, default=60, help="HTTP timeout in seconds (default 60)")
    p.add_argument("--index-filter", help="Limit to an index expression, e.g. 'logs-*,metrics-*'")
    p.add_argument(
        "--pattern",
        action="append",
        default=[],
        help="Force a pattern for matching indices (fnmatch, repeatable, first match wins)",
    )
    p.add_argument(
        "--separators",
        default="-_",
        metavar="CHARS",
        help="Characters that separate system / subsystem words (default '-_')",
    )
    p.add_argument(
        "--serve",
        action="store_true",
        help="Run as a small web site that re-collects every --interval minutes",
    )
    p.add_argument(
        "--bind",
        default="127.0.0.1",
        help="Address the web site listens on (default 127.0.0.1; 0.0.0.0 = all interfaces)",
    )
    p.add_argument("--port", type=int, default=8080, help="Web site port (default 8080)")
    p.add_argument(
        "--interval", type=int, default=60, help="Minutes between collections in --serve (default 60)"
    )
    p.add_argument("--web-user", help="Require this user name to open the web site (password: $WEB_PASSWORD)")
    p.add_argument(
        "--include-system",
        action="store_true",
        help="Include internal indices whose name starts with '.' (e.g. .kibana)",
    )
    p.add_argument("--output-dir", default=".", help="Where to write reports (default: cwd)")
    p.add_argument("--name", help="Base file name (default: es_index_report_<cluster>_<timestamp>)")
    p.add_argument(
        "--csv", action="store_true", help="Also write CSVs: pattern metrics and storage per month/year"
    )
    p.add_argument(
        "--history",
        metavar="FILE",
        help="Append this run's totals to FILE (JSON) and chart growth between runs. "
        "Use the same FILE every time, e.g. from a monthly cron job",
    )
    p.add_argument("--json", action="store_true", help="Also write full JSON (patterns + member indices)")
    p.add_argument("--top", type=int, default=25, help="Rows printed to the terminal (default 25)")
    p.add_argument("--quiet", action="store_true", help="Do not print the terminal summary")
    p.add_argument("--version", action="version", version="%(prog)s " + __version__)
    args = p.parse_args(argv)

    if args.url:
        args.api_key = args.api_key or os.environ.get("ES_API_KEY")
        if args.user and args.password is None:
            args.password = os.environ.get("ES_PASSWORD")
            if args.password is None:
                if not sys.stdin.isatty():
                    die("--user given but no password: set $ES_PASSWORD or run interactively")
                args.password = getpass.getpass("Password for {}: ".format(args.user))
    if bool(args.cert) != bool(args.key) and args.key:
        die("--key requires --cert")
    if not args.separators:
        die("--separators must contain at least one character")
    if args.serve:
        if not args.url:
            die("--serve needs --url (a live cluster)")
        if args.interval < 1:
            die("--interval must be at least 1 minute")
        if not args.history:
            args.history = os.path.join(args.output_dir, "es_report_history.json")
        args.web_password = None
        if args.web_user:
            args.web_password = os.environ.get("WEB_PASSWORD")
            if not args.web_password:
                die("--web-user needs the web password in $WEB_PASSWORD")
    return args


def main(argv=None):
    args = parse_args(argv if argv is not None else sys.argv[1:])
    if args.serve:
        return serve(args)
    try:
        rows, meta, raw = fetch_live(args) if args.url else load_file(args.from_file)
        os.makedirs(args.output_dir, exist_ok=True)
        payload = build_payload(args, rows, meta, raw)
    except CollectError as e:
        die(str(e))
    meta, groups = payload["meta"], payload["groups"]

    safe_cluster = re.sub(r"[^A-Za-z0-9_.-]+", "_", meta["cluster_name"])
    stamp = _parse_time(meta["generated"]).strftime("%Y%m%d_%H%M%S")
    base = os.path.join(args.output_dir, args.name or "es_index_report_{}_{}".format(safe_cluster, stamp))

    written = [base + ".html"]
    write_html(base + ".html", payload)
    if args.csv:
        write_csv(base + ".csv", groups)
        write_timeline_csv(base + "_growth.csv", payload["timeline"])
        written += [base + ".csv", base + "_growth.csv"]
    if args.json:
        write_json(base + ".json", payload)
        written.append(base + ".json")

    if not args.quiet:
        print_summary(groups, payload["totals"], args.top)
        print_systems(payload["systems"], args.top)
        print_growth(payload["timeline"], payload["history"])
        print_cluster(payload["cluster"])
        print()
    for f in written:
        print("wrote " + f)
    if args.history:
        n = len(payload["history"])
        print(
            "history updated: {} ({} daily snapshot{} for this cluster)".format(
                args.history, n, "" if n == 1 else "s"
            )
        )
    return 0


# --------------------------------------------------------------------------- #
# Web site mode (--serve): standard-library HTTP server + background collector
# --------------------------------------------------------------------------- #


def _log(msg):
    sys.stdout.write("[{}] {}\n".format(datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S"), msg))
    sys.stdout.flush()


class LiveState(object):
    def __init__(self):
        self.lock = threading.Lock()
        self.payload = None
        self.error = None
        self.error_at = None
        self.collecting = False
        self.next_at = 0.0
        self.last_trigger = 0.0
        self.wake = threading.Event()


def collector_loop(args, state):
    while True:
        with state.lock:
            state.collecting = True
        started = time.time()
        try:
            rows, meta, raw = fetch_live(args)
            payload = build_payload(args, rows, meta, raw)
            with state.lock:
                state.payload, state.error, state.error_at = payload, None, None
            _log(
                "collected {} indices, {} patterns, {} total in {:.1f}s".format(
                    payload["totals"]["index_count"],
                    payload["totals"]["patterns"],
                    human_bytes(payload["totals"]["store_bytes"]),
                    time.time() - started,
                )
            )
        except Exception as e:  # keep serving the last good data
            msg = str(e) if isinstance(e, CollectError) else "{}: {}".format(type(e).__name__, e)
            with state.lock:
                state.error = msg
                state.error_at = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
            _log("collection failed: " + msg)
            if not isinstance(e, CollectError):
                traceback.print_exc()
        finally:
            with state.lock:
                state.collecting = False
                state.next_at = time.time() + args.interval * 60
        state.wake.wait(args.interval * 60)
        state.wake.clear()


WAITING_PAGE = """<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><meta http-equiv="refresh" content="5">
<title>Collecting...</title><style>body{font:15px/1.5 system-ui,sans-serif;margin:15vh auto;max-width:640px;padding:0 20px;color:#18212b}
@media (prefers-color-scheme:dark){body{background:#12171d;color:#e3e8ed}} pre{white-space:pre-wrap;color:#b23a3a}</style></head>
<body><h1>__H__</h1><p>__P__</p>__E__</body></html>"""


class ThreadingServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def make_handler(args, state):
    expected = None
    if args.web_user:
        expected = "Basic " + base64.b64encode(
            "{}:{}".format(args.web_user, args.web_password).encode("utf-8")
        ).decode("ascii")

    class Handler(http.server.BaseHTTPRequestHandler):
        server_version = "es-index-report/" + __version__

        def log_message(self, fmt, *a):  # quiet: only errors are logged
            pass

        def _authorized(self):
            if not expected:
                return True
            got = self.headers.get("Authorization") or ""
            if hmac.compare_digest(got.encode("utf-8"), expected.encode("utf-8")):
                return True
            self.send_response(401)
            self.send_header("WWW-Authenticate", 'Basic realm="es-index-report"')
            self.send_header("Content-Length", "0")
            self.end_headers()
            return False

        def _send(self, code, body, ctype):
            data = body.encode("utf-8") if isinstance(body, str) else body
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.end_headers()
            self.wfile.write(data)

        def _live_payload(self):
            with state.lock:
                p, err, err_at = state.payload, state.error, state.error_at
                nxt, busy = state.next_at, state.collecting
            if p is None:
                return None, err, busy
            meta = dict(
                p["meta"],
                live={
                    "interval_min": args.interval,
                    "next_at": nxt,
                    "collecting": busy,
                    "error": err,
                    "error_at": err_at,
                },
            )
            return dict(p, meta=meta), err, busy

        def do_GET(self):
            if self.path == "/healthz":
                return self._send(200, "ok\n", "text/plain; charset=utf-8")
            if not self._authorized():
                return
            path = self.path.split("?", 1)[0]
            payload, err, busy = self._live_payload()
            if path == "/api/status":
                return self._send(
                    200,
                    json.dumps(
                        {
                            "generated": payload["meta"]["generated"] if payload else None,
                            "collecting": busy,
                            "error": err,
                        }
                    ),
                    "application/json",
                )
            if path == "/api/report.json":
                if payload is None:
                    return self._send(503, json.dumps({"error": err or "collecting"}), "application/json")
                return self._send(200, json.dumps(payload), "application/json")
            if path in ("/", "/index.html"):
                if payload is None:
                    page = (
                        WAITING_PAGE.replace("__H__", "Collecting the first snapshot\u2026")
                        .replace("__P__", "This page refreshes by itself every 5 seconds.")
                        .replace("__E__", "<pre>Last attempt failed:\n" + _esc(err) + "</pre>" if err else "")
                    )
                    return self._send(200, page, "text/html; charset=utf-8")
                return self._send(200, render_html(payload), "text/html; charset=utf-8")
            self._send(404, "not found\n", "text/plain; charset=utf-8")

        def do_POST(self):
            if not self._authorized():
                return
            if self.path.split("?", 1)[0] != "/api/refresh":
                return self._send(404, "not found\n", "text/plain; charset=utf-8")
            # Only the page's own button: another site cannot send this header without our consent.
            if self.headers.get("X-Requested-With") != "es-index-report":
                return self._send(403, "forbidden\n", "text/plain; charset=utf-8")
            with state.lock:
                busy = state.collecting
                too_soon = time.time() - state.last_trigger < 30
                if not busy and not too_soon:
                    state.last_trigger = time.time()
            if not busy and not too_soon:
                state.wake.set()
                _log("manual refresh requested from " + self.client_address[0])
            self._send(
                202,
                json.dumps({"accepted": not busy and not too_soon, "collecting": busy}),
                "application/json",
            )

    return Handler


def serve(args):
    os.makedirs(args.output_dir, exist_ok=True)
    state = LiveState()
    threading.Thread(target=collector_loop, args=(args, state), daemon=True).start()
    try:
        httpd = ThreadingServer((args.bind, args.port), make_handler(args, state))
    except OSError as e:
        die("Cannot listen on {}:{}: {}".format(args.bind, args.port, e))
    shown = "localhost" if args.bind in ("127.0.0.1", "0.0.0.0", "") else args.bind
    _log(
        "serving http://{}:{}/  (collect every {} min, history {}{})".format(
            shown, args.port, args.interval, args.history, ", login required" if args.web_user else ""
        )
    )
    if args.bind not in ("127.0.0.1", "localhost", "::1") and not args.web_user:
        _log("warning: the site is reachable from the network without a login; consider --web-user")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        _log("stopped")
    finally:
        httpd.server_close()
    return 0


# --------------------------------------------------------------------------- #
# HTML report (inline CSS + JS, no external requests of any kind)
# --------------------------------------------------------------------------- #

TITLE = N_("Index inventory: {name}")

# Every text of the page, for translation (a test keeps this list and the page in step).
PAGE_STRINGS = (
    N_("Refresh now"),
    N_("Cluster health and disk"),
    N_("Node"),
    N_("Host"),
    N_("Shards"),
    N_("Index data"),
    N_("Disk used"),
    N_("Disk free"),
    N_("Disk total"),
    N_("Used"),
    N_("Share of storage"),
    N_("Filter patterns (press / to focus)"),
    N_("Match index names too"),
    N_("Group by system"),
    N_("Type"),
    N_("All"),
    N_("Health"),
    N_("green"),
    N_("yellow"),
    N_("red"),
    N_("Export view as CSV"),
    N_("Expand all"),
    N_("Storage growth"),
    N_("View"),
    N_("Per month"),
    N_("Per year"),
    N_("System"),
    N_("All systems"),
    N_("Size"),
    N_("Total (with replicas)"),
    N_("Primary only"),
    N_("Period"),
    N_("Indices"),
    N_("Size of data"),
    N_("Change vs previous"),
    N_("Cumulative"),
    N_("Measured growth between runs"),
    N_("Internal indices (names starting with a dot) are included."),
    N_("Internal indices (names starting with a dot) are left out."),
    N_("Systems"),
    N_("Patterns"),
    N_("Primary shards"),
    N_("Replica shards"),
    N_("Total shards"),
    N_("Total size"),
    N_("Primary size"),
    N_("Avg index size"),
    N_("Docs"),
    N_(
        "Total shards = primaries × (1 + replicas). Total size includes replica copies; Avg index size = total size ÷ index count. Avg primary shard = primary size ÷ primary shards. Click a row to list its indices."
    ),
    N_(
        "A data stream is listed under its own name. For logs-, metrics- and traces- data streams the system is the first word of the dataset: logs-orders.events-prod belongs to system orders."
    ),
    N_("Docs come from _cat/indices and count nested documents too."),
    N_("Share of total storage by system (primaries + replicas). Click a segment to filter."),
    N_("Share of total storage by pattern (primaries + replicas). Click a segment to filter."),
    N_("Index"),
    N_("Status"),
    N_("Pri"),
    N_("Rep"),
    N_("Created (UTC)"),
    N_("No patterns match this filter. Clear the search box or set Type and Health to All."),
    N_("Collapse all"),
    N_("No data for this selection."),
    N_("Storage per period"),
    N_("(in progress)"),
    N_("Average per month"),
    N_("Average per year"),
    N_("Largest month"),
    N_("Largest year"),
    N_("in progress"),
    N_("Projected next 12 months"),
    N_("at the average rate"),
    N_("Other"),
    N_("partial"),
    N_(
        "Only indices that exist today are counted, so data already deleted by retention is missing and older periods look smaller."
    ),
    N_(
        "Faded bars are incomplete periods (in progress, or the year the data starts); they are left out of averages and % changes."
    ),
    N_("Measured size over time"),
    N_("ES Manager measures the cluster's size every day: the chart appears after two days."),
    N_(
        "Not enabled. Add --history /path/history.json to every run to record the real cluster size over time, including data that retention later deletes."
    ),
    N_(
        "The cluster's size as ES Manager measured it, once a day. Unlike the chart above, it includes the effect of retention."
    ),
    N_("Change in the period"),
    N_("Average growth per month"),
    N_("Latest size"),
    N_("When"),
    N_("Change"),
    N_("Per day"),
    N_("off"),
    N_("Active shards"),
    N_("Unassigned shards"),
    N_("replicas or primaries without a node"),
    N_("none"),
    N_("above it, Elasticsearch stops placing new shards on a node"),
    N_("from data per month; ignores retention, so likely pessimistic"),
    N_("Estimated time until the low watermark"),
    N_("10+ years"),
    N_("not growing"),
    N_("size is flat or shrinking in the history"),
    N_("Disk figures include everything on the data path, not only Elasticsearch data."),
    N_("Collecting new data…"),
    N_("Index inventory: {name}"),
    N_("Elasticsearch {version}, source {source}, generated {time} UTC."),
    N_("System = first word, subsystem = second word (separators: {separators})."),
    N_("Other systems: {pct}%"),
    N_("Other patterns: {pct}%"),
    N_("Other {pct}%"),
    N_("{count} patterns"),
    N_("Total ({count})"),
    N_("{shown} of {total} patterns, {systems} systems"),
    N_("{period}: {size}, {count} indices"),
    N_("last {count} complete months"),
    N_("last {count} complete years"),
    N_("Last complete month ({period})"),
    N_("Last complete year ({period})"),
    N_("vs {period}"),
    N_("{period} so far"),
    N_(
        "Each index is counted in the month its data belongs to: the date in its name ({named} indices) or, when the name has no date, its creation date ({created} indices)."
    ),
    N_("{count} indices without any date are left out."),
    N_(
        "First snapshot saved to {file}. Run the tool again with the same --history file (for example once a month) and the measured growth will appear here."
    ),
    N_(
        "{count} snapshots from {file}. Unlike the chart above, this is the real cluster size at each run, so it includes the effect of retention."
    ),
    N_("over {days} days"),
    N_("{free} free"),
    N_("{pct}%, or {free} free on large disks"),
    N_("nodes: {nodes} · data nodes: {data}"),
    N_("{count} primary"),
    N_("{count} relocating"),
    N_("{count} initializing"),
    N_("of {total} on data nodes"),
    N_("Free before the low watermark"),
    N_("measured over {days} days"),
    N_("{count} days"),
    N_("about {month} {year}, at +{rate} a day, {how}"),
    N_("Could not read: {what}."),
    N_("Live: updated {time} UTC, next update at {next} UTC (every {minutes} min)"),
    N_("The last update failed at {time}: {error}. Showing data from {generated} UTC."),
    N_("Pattern"),
    N_("Subsystem"),
    N_("Project"),
    N_("Avg primary shard"),
    N_("Share"),
    N_("Oldest index"),
    N_("Newest index"),
)
# Values the page shows translated: kinds of pattern, health and index status.
VALUE_STRINGS = (
    N_("daily"),
    N_("weekly"),
    N_("monthly"),
    N_("yearly"),
    N_("rollover"),
    N_("no date"),
    N_("mixed"),
    N_("data stream"),
    N_("green"),
    N_("yellow"),
    N_("red"),
    N_("unknown"),
    N_("open"),
    N_("close"),
)

HTML_TEMPLATE = r"""<!DOCTYPE html>
<html lang="__LANG__" dir="__DIR__">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<style>
:root{
  --bg:#f4f6f8; --panel:#ffffff; --ink:#18212b; --muted:#5b6876; --line:#d9dfe5;
  --accent:#2f5d8a; --accent-soft:#e3ecf5; --ok:#2e7d5b; --warn:#a86b12; --bad:#b23a3a;
  --row-hover:#eef3f8;
  --s1:#2f5d8a; --s2:#4f86b8; --s3:#7aa7cf; --s4:#3f7a6a; --s5:#6aa392; --s6:#8c7a4f;
  --s7:#b39c64; --s8:#6b5b8c; --s9:#9488b3; --s10:#7d8791; --s11:#c3cad1;
  color-scheme:light;
}
@media (prefers-color-scheme:dark){
  :root{
    --bg:#12171d; --panel:#1a2129; --ink:#e3e8ed; --muted:#9aa7b4; --line:#2c3642;
    --accent:#7fb0de; --accent-soft:#22313f; --ok:#5fbf92; --warn:#e0a94a; --bad:#e57373;
    --row-hover:#212b35;
    --s1:#7fb0de; --s2:#5b8fc0; --s3:#3f6f9c; --s4:#5fbf92; --s5:#3f8f70; --s6:#c9ad6e;
    --s7:#9c8450; --s8:#a596d0; --s9:#7a6ca6; --s10:#8a96a3; --s11:#4a5561;
    color-scheme:dark;
  }
}
*{box-sizing:border-box}
html,body{margin:0;background:var(--bg);color:var(--ink)}
body{font:14px/1.45 system-ui,-apple-system,"Segoe UI",Roboto,"Noto Sans","Noto Sans Hebrew","DejaVu Sans",Arial,sans-serif;
  padding:24px clamp(12px,3vw,40px) 60px}
h1{font-size:22px;font-weight:650;margin:0 0 4px;letter-spacing:-.01em}
h2{font-size:16px;font-weight:650;margin:36px 0 10px}
.sub{color:var(--muted);margin:0 0 20px}
.num{font-variant-numeric:tabular-nums}
.muted{color:var(--muted)}
.facts{display:flex;flex-wrap:wrap;gap:8px 32px;margin:0 0 18px;padding:0}
.facts div{display:flex;flex-direction:column}
.facts dt{color:var(--muted);font-size:12px}
.facts dd{margin:0;font-size:18px;font-weight:600}
.share{background:var(--panel);border:1px solid var(--line);border-radius:6px;padding:14px 16px}
.share p{margin:0 0 8px;color:var(--muted);font-size:13px}
.bar{display:flex;height:22px;border-radius:3px;overflow:hidden;background:var(--line)}
.bar span{display:block;height:100%;min-width:2px;cursor:pointer}
.bar span:hover{filter:brightness(1.15)}
.legend{display:flex;flex-wrap:wrap;gap:4px 16px;margin-top:10px;font-size:12px;color:var(--muted)}
.legend i{display:inline-block;width:10px;height:10px;border-radius:2px;margin-inline-end:5px;vertical-align:-1px}
.controls{display:flex;flex-wrap:wrap;gap:10px 16px;align-items:center;margin:22px 0 10px}
input[type=search],select{font:inherit;color:var(--ink);background:var(--panel);border:1px solid var(--line);
  border-radius:4px;padding:6px 9px}
input[type=search]{width:min(420px,100%)}
label{color:var(--muted);font-size:13px}
button{font:inherit;font-size:13px;color:var(--accent);background:transparent;border:1px solid var(--accent);
  border-radius:4px;padding:5px 11px;cursor:pointer}
button:hover{background:var(--accent-soft)}
button:disabled{opacity:.5;cursor:default}
:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
.count{color:var(--muted);font-size:13px;margin-inline-start:auto}
.wrap{overflow-x:auto;background:var(--panel);border:1px solid var(--line);border-radius:6px}
table{border-collapse:collapse;width:100%;font-size:13px}
th,td{padding:7px 10px;text-align:end;white-space:nowrap;border-bottom:1px solid var(--line)}
th:first-child,td:first-child,th.l,td.l{text-align:start}
thead th{position:sticky;top:0;background:var(--panel);font-weight:600;cursor:pointer;user-select:none;
  border-bottom:2px solid var(--line)}
thead th[aria-sort=ascending]::after{content:" \25B2";font-size:9px;color:var(--accent)}
thead th[aria-sort=descending]::after{content:" \25BC";font-size:9px;color:var(--accent)}
tbody tr.g{cursor:pointer}
tbody tr.g:hover{background:var(--row-hover)}
tbody tr.g td:first-child{font-weight:550}
tbody tr.g td:first-child::before,tbody tr.sys td:first-child::before{content:"\25B8";display:inline-block;width:14px;
  color:var(--muted);transition:transform .15s}
[dir=rtl] tbody tr.g td:first-child::before,[dir=rtl] tbody tr.sys td:first-child::before{content:"\25C2"}
tbody tr.g.open td:first-child::before,tbody tr.sys.open td:first-child::before{transform:rotate(90deg)}
[dir=rtl] tbody tr.g.open td:first-child::before,[dir=rtl] tbody tr.sys.open td:first-child::before{transform:rotate(-90deg)}
tbody tr.sys{cursor:pointer;background:var(--accent-soft)}
tbody tr.sys td{font-weight:600;border-bottom:1px solid var(--line)}
tbody tr.sys td:first-child::before{color:var(--accent)}
tbody tr.g.child td:first-child{padding-inline-start:30px}
tfoot td{font-weight:650;border-top:2px solid var(--line);border-bottom:0}
.dot{display:inline-block;width:8px;height:8px;border-radius:50%;margin-inline-end:6px}
.green{background:var(--ok)} .yellow{background:var(--warn)} .red{background:var(--bad)} .unknown{background:var(--muted)}
.tag{display:inline-block;font-size:11px;padding:1px 7px;border-radius:9px;background:var(--accent-soft);color:var(--accent)}
.tag.mixed{background:transparent;border:1px solid var(--warn);color:var(--warn)}
tr.detail>td{padding:0;padding-inline-start:24px;background:var(--bg);text-align:start}
tr.detail table{font-size:12px}
tr.detail th{position:static;cursor:default;border-bottom:1px solid var(--line)}
.pctbar{display:inline-block;height:6px;background:var(--accent);border-radius:2px;vertical-align:middle;margin-inline-end:6px;opacity:.7}
.empty{padding:28px;text-align:center;color:var(--muted)}
.gcards{display:flex;flex-wrap:wrap;gap:10px;margin:12px 0}
.gcard{background:var(--panel);border:1px solid var(--line);border-radius:6px;padding:10px 14px;min-width:180px}
.gcard dt{color:var(--muted);font-size:12px}
.gcard dd{margin:2px 0 0;font-size:17px;font-weight:600}
.gcard small{display:block;color:var(--muted);font-size:12px;font-weight:400}
.chart{background:var(--panel);border:1px solid var(--line);border-radius:6px;padding:10px 12px 4px}
.chart svg{display:block;width:100%;height:auto}
.chart text{fill:var(--muted);font-size:11px;font-family:inherit}
.chart .grid{stroke:var(--line);stroke-width:1}
.chart rect.partial{opacity:.45}
.scroll{max-height:380px;overflow:auto}
.up{color:var(--bad)} .down{color:var(--ok)}
.live{display:flex;flex-wrap:wrap;align-items:center;gap:8px 14px;margin:0 0 16px;font-size:13px;color:var(--muted)}
.live .pulse{width:8px;height:8px;border-radius:50%;background:var(--ok);display:inline-block;margin-inline-end:6px}
.live.busy .pulse{background:var(--warn)}
.alert{border:1px solid var(--bad);color:var(--bad);border-radius:6px;padding:8px 12px;margin:0 0 16px;font-size:13px}
.ccards{display:flex;flex-wrap:wrap;gap:10px;margin:0 0 12px}
.meter{display:inline-block;width:90px;height:8px;border-radius:4px;background:var(--line);vertical-align:middle;margin-inline-end:8px;overflow:hidden}
.meter i{display:block;height:100%;background:var(--ok)}
.meter i.warn{background:var(--warn)} .meter i.bad{background:var(--bad)}
.st-green{color:var(--ok)} .st-yellow{color:var(--warn)} .st-red{color:var(--bad)}
.note{color:var(--muted);font-size:12.5px;max-width:80ch}
bdi{unicode-bidi:isolate}
@media (prefers-reduced-motion:reduce){*{transition:none!important}}
@media print{.controls,button{display:none} thead th{position:static}}
</style>
</head>
<body>
<header>
  <h1 id="title"></h1>
  <p class="sub" id="meta"></p>
  <dl class="facts" id="facts"></dl>
  <div class="live" id="live" hidden><span id="live-text"></span><button id="live-refresh" type="button" data-l="Refresh now"></button></div>
  <div class="alert" id="live-error" hidden></div>
</header>

<section id="cluster-sec" hidden>
  <h2 style="margin-top:8px" data-l="Cluster health and disk"></h2>
  <dl class="ccards" id="c-cards"></dl>
  <div class="wrap scroll" id="c-nodes-wrap"><table><thead><tr><th class="l" data-l="Node"></th><th class="l" data-l="Host"></th><th data-l="Shards"></th><th data-l="Index data"></th>
  <th data-l="Disk used"></th><th data-l="Disk free"></th><th data-l="Disk total"></th><th class="l" data-l="Used"></th></tr></thead><tbody id="c-nodes"></tbody></table></div>
  <p class="note" id="c-note"></p>
</section>

<section class="share" data-la="Share of storage">
  <p id="share-caption"></p>
  <div class="bar" id="bar"></div>
  <div class="legend" id="legend"></div>
</section>

<div class="controls">
  <input type="search" id="q" data-lp="Filter patterns (press / to focus)">
  <label><input type="checkbox" id="deep"> <span data-l="Match index names too"></span></label>
  <label><input type="checkbox" id="bysys"> <span data-l="Group by system"></span></label>
  <label><span data-l="Type"></span> <select id="gran"><option value="" data-l="All"></option></select></label>
  <label><span data-l="Health"></span> <select id="health"><option value="" data-l="All"></option><option value="green" data-l="green"></option><option value="yellow" data-l="yellow"></option><option value="red" data-l="red"></option></select></label>
  <button id="csv" type="button" data-l="Export view as CSV"></button>
  <button id="expand" type="button" data-l="Expand all"></button>
  <span class="count" id="count"></span>
</div>

<div class="wrap"><table id="grid"><thead><tr id="head"></tr></thead><tbody id="body"></tbody><tfoot id="foot"></tfoot></table></div>
<p class="note" id="grid-note"></p>

<section id="growth-sec">
  <h2 data-l="Storage growth"></h2>
  <div class="controls">
    <label><span data-l="View"></span> <select id="g-unit"><option value="month" data-l="Per month"></option><option value="year" data-l="Per year"></option></select></label>
    <label><span data-l="System"></span> <select id="g-sys"><option value="" data-l="All systems"></option></select></label>
    <label><span data-l="Size"></span> <select id="g-field"><option value="store_bytes" data-l="Total (with replicas)"></option><option value="pri_store_bytes" data-l="Primary only"></option></select></label>
  </div>
  <dl class="gcards" id="g-cards"></dl>
  <div class="chart"><div id="g-chart"></div><div class="legend" id="g-legend"></div></div>
  <p class="note" id="g-note"></p>
  <div class="wrap scroll"><table><thead><tr><th class="l" data-l="Period"></th><th data-l="Indices"></th><th data-l="Size of data"></th><th data-l="Change vs previous"></th><th data-l="Cumulative"></th></tr></thead>
  <tbody id="g-table"></tbody></table></div>

  <h2 id="h-title" data-l="Measured growth between runs"></h2>
  <p class="note" id="h-note"></p>
  <div id="h-body"></div>
</section>

<script type="application/json" id="data">__DATA__</script>
<script type="application/json" id="strings">__STRINGS__</script>
<script>
(function(){
"use strict";
var D=JSON.parse(document.getElementById("data").textContent);
var STR={};try{STR=JSON.parse(document.getElementById("strings").textContent)||{};}catch(e){STR={};}
var RTL=document.documentElement.dir==="rtl",LANG=document.documentElement.lang||"en";
/* L: a text in the page's language; F: the same with {fields} filled in. */
function L(s){return Object.prototype.hasOwnProperty.call(STR,s)?STR[s]:s;}
function iso(v){v=String(v==null?"":v);return RTL?"⁨"+v+"⁩":v;}
function F(s,o){return L(s).replace(/\{(\w+)\}/g,function(m,k){return o&&o[k]!=null?iso(o[k]):m;});}
var G=D.groups,T=D.totals,SYS=D.systems||[];
var $=function(id){return document.getElementById(id);};
function each(sel,fn){Array.prototype.forEach.call(document.querySelectorAll(sel),fn);}
each("[data-l]",function(el){el.textContent=L(el.getAttribute("data-l"));});
each("[data-lp]",function(el){var v=L(el.getAttribute("data-lp"));el.placeholder=v;el.setAttribute("aria-label",v);});
each("[data-la]",function(el){el.setAttribute("aria-label",L(el.getAttribute("data-la")));});

function esc(s){return String(s==null?"":s).replace(/[&<>"']/g,function(c){
  return {"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c];});}
function nm(s){return '<bdi dir="ltr">'+esc(s)+"</bdi>";}   /* names read left to right, also in Hebrew */
function bytes(n){n=+n||0;var u=["B","KB","MB","GB","TB","PB"],i=0;
  while(Math.abs(n)>=1024&&i<u.length-1){n/=1024;i++;}
  return i===0?n.toFixed(0)+" B":n.toFixed(2)+" "+u[i];}
function num(n){return (+n||0).toLocaleString("en-US");}
var MON2=["Jan","Feb","Mar","Apr","May","Jun","Jul","Aug","Sep","Oct","Nov","Dec"];
try{var mf=new Intl.DateTimeFormat(LANG,{month:"short",timeZone:"UTC"});
  MON2=MON2.map(function(_,i){return mf.format(new Date(Date.UTC(2020,i,15)));});}catch(e){}
var HR={green:0,yellow:1,red:2,unknown:3};
var PROJ=!!D.meta.projects;
function ownerText(list){return (list||[]).map(function(o){return o.name;}).join(", ");}
G.forEach(function(g){g.owner_text=ownerText(g.owners);});

var COLS=[
 {k:"pattern",l:"Pattern",s:1,f:function(v){return nm(v);}},
 {k:"system",l:"System",s:1,c:"l",f:function(v){return nm(v);}},
 {k:"subsystem",l:"Subsystem",s:1,c:"l",f:function(v){return v==="-"?"–":nm(v);}}
];
if(PROJ)COLS.push({k:"owner_text",l:"Project",s:1,c:"l",f:function(v){return v?esc(v):'<span class="muted">–</span>';}});
COLS=COLS.concat([
 {k:"granularity",l:"Type",s:1,f:function(v,g){return g.children?esc(v):'<span class="tag'+(v==="mixed"?" mixed":"")+'">'+esc(L(v))+"</span>";}},
 {k:"health",l:"Health",s:1,r:function(g){return HR[g.health];},f:function(v,g){
   var c=g.health_counts,t=Object.keys(c).map(function(h){return L(h)+": "+c[h];}).join(", ");
   return '<span title="'+esc(t)+'"><span class="dot '+esc(v)+'"></span>'+esc(L(v))+"</span>";}},
 {k:"index_count",l:"Indices",f:num},
 {k:"pri_shards",l:"Primary shards",f:num},
 {k:"rep_shards",l:"Replica shards",f:num},
 {k:"total_shards",l:"Total shards",f:num},
 {k:"docs",l:"Docs",f:num},
 {k:"store_bytes",l:"Total size",f:bytes},
 {k:"pri_store_bytes",l:"Primary size",f:bytes},
 {k:"avg_index_bytes",l:"Avg index size",f:bytes},
 {k:"avg_pri_shard_bytes",l:"Avg primary shard",f:bytes},
 {k:"pct",l:"Share",f:function(v){var w=Math.max(1,Math.min(60,v*0.6));
   return '<span class="pctbar" style="width:'+w+'px"></span>'+v.toFixed(2)+"%";}},
 {k:"first",l:"Oldest index",s:1,c:"l",f:function(v){return v?nm(v):"";}},
 {k:"last",l:"Newest index",s:1,c:"l",f:function(v){return v?nm(v):"";}}
]);

var hasFamilies=SYS.some(function(x){return x.pattern_count>1;});
var state={key:"store_bytes",dir:-1,q:"",deep:false,gran:"",health:"",open:{},bySys:hasFamilies,sysClosed:{}};
$("bysys").checked=state.bySys;

/* header */
$("title").textContent=F("Index inventory: {name}",{name:D.meta.cluster_name});
$("meta").textContent=[
  F("Elasticsearch {version}, source {source}, generated {time} UTC.",{version:D.meta.es_version,source:D.meta.source,time:D.meta.generated}),
  D.meta.include_system?L("Internal indices (names starting with a dot) are included."):L("Internal indices (names starting with a dot) are left out."),
  F("System = first word, subsystem = second word (separators: {separators}).",{separators:(D.meta.separators||"-_").split("").join(" ")})
].join(" ");
var facts=[[L("Systems"),num(T.systems)],[L("Patterns"),num(T.patterns)],[L("Indices"),num(T.index_count)],[L("Primary shards"),num(T.pri_shards)],
  [L("Replica shards"),num(T.rep_shards)],[L("Total shards"),num(T.total_shards)],[L("Total size"),bytes(T.store_bytes)],
  [L("Primary size"),bytes(T.pri_store_bytes)],[L("Avg index size"),bytes(T.avg_index_bytes)],[L("Docs"),num(T.docs)]];
$("facts").innerHTML=facts.map(function(f){return "<div><dt>"+esc(f[0])+'</dt><dd class="num">'+f[1]+"</dd></div>";}).join("");
var notes=[L("Total shards = primaries × (1 + replicas). Total size includes replica copies; Avg index size = total size ÷ index count. Avg primary shard = primary size ÷ primary shards. Click a row to list its indices."),
  L("A data stream is listed under its own name. For logs-, metrics- and traces- data streams the system is the first word of the dataset: logs-orders.events-prod belongs to system orders.")];
if(D.meta.docs_include_nested)notes.push(L("Docs come from _cat/indices and count nested documents too."));
$("grid-note").textContent=notes.join(" ");

/* share bar: top 10 + rest, by system or by pattern */
function renderBar(){
  var src=state.bySys?SYS.map(function(x){return {name:x.system,pct:x.pct,store_bytes:x.store_bytes};})
                     :G.map(function(g){return {name:g.pattern,pct:g.pct,store_bytes:g.store_bytes};});
  var top=src.slice().sort(function(a,b){return b.store_bytes-a.store_bytes;}).slice(0,10);
  var rest=Math.max(0,100-top.reduce(function(s,g){return s+g.pct;},0));
  var h="",l="";
  top.forEach(function(g,i){var c="var(--s"+(i+1)+")";
    h+='<span style="width:'+g.pct+'%;background:'+c+'" title="'+esc(g.name+": "+g.pct.toFixed(2)+"% ("+bytes(g.store_bytes)+")")+'" data-p="'+esc(g.name)+'"></span>';
    l+='<span><i style="background:'+c+'"></i>'+nm(g.name)+" "+g.pct.toFixed(1)+"%</span>";});
  if(rest>0.05){
    var other=state.bySys?F("Other systems: {pct}%",{pct:rest.toFixed(2)}):F("Other patterns: {pct}%",{pct:rest.toFixed(2)});
    h+='<span style="width:'+rest+'%;background:var(--s11)" title="'+esc(other)+'"></span>';
    l+='<span><i style="background:var(--s11)"></i>'+esc(F("Other {pct}%",{pct:rest.toFixed(1)}))+"</span>";}
  $("bar").innerHTML=h;$("legend").innerHTML=l;
  $("share-caption").textContent=state.bySys?L("Share of total storage by system (primaries + replicas). Click a segment to filter.")
    :L("Share of total storage by pattern (primaries + replicas). Click a segment to filter.");
}
$("bar").addEventListener("click",function(e){var p=e.target.getAttribute("data-p");
  if(p){$("q").value=p;state.q=p.toLowerCase();render();}});

/* filters */
var grans={};G.forEach(function(g){grans[g.granularity]=1;});
Object.keys(grans).sort().forEach(function(k){var o=document.createElement("option");o.value=k;o.textContent=L(k);$("gran").appendChild(o);});

$("head").innerHTML=COLS.map(function(c,i){return '<th scope="col" tabindex="0" data-i="'+i+'"'+(c.c?' class="'+c.c+'"':"")+">"+esc(L(c.l))+"</th>";}).join("");

function sortVal(c,g){return c.r?c.r(g):g[c.k];}
function visible(){
  var q=state.q;
  return G.filter(function(g){
    if(state.gran&&g.granularity!==state.gran)return false;
    if(state.health&&g.health!==state.health)return false;
    if(!q)return true;
    if(g.pattern.toLowerCase().indexOf(q)>=0||g.system.toLowerCase().indexOf(q)>=0)return true;
    if(g.owner_text&&g.owner_text.toLowerCase().indexOf(q)>=0)return true;
    if(state.deep)return g.members.some(function(m){return m.index.toLowerCase().indexOf(q)>=0;});
    return false;
  }).sort(cmp);
}
function cmp(a,b){
  var c=COLS.filter(function(x){return x.k===state.key;})[0];
  var x=sortVal(c,a),y=sortVal(c,b);
  if(typeof x==="string"){return state.dir*x.localeCompare(y,undefined,{numeric:true});}
  return state.dir*((x>y)-(x<y));
}
var ADD=["index_count","pri_shards","rep_shards","total_shards","docs","store_bytes","pri_store_bytes","pct"];
function aggregate(name,list){
  var o={pattern:name,system:name,granularity:F("{count} patterns",{count:list.length}),first:"",last:"",health:"green",health_counts:{},children:list};
  var own={};
  ADD.forEach(function(k){o[k]=0;});
  list.forEach(function(g){ADD.forEach(function(k){o[k]+=g[k];});
    if(HR[g.health]>HR[o.health])o.health=g.health;
    for(var h in g.health_counts)o.health_counts[h]=(o.health_counts[h]||0)+g.health_counts[h];
    (g.owners||[]).forEach(function(x){own[x.name]=1;});});
  o.owner_text=Object.keys(own).sort().join(", ");
  o.avg_index_bytes=o.index_count?o.store_bytes/o.index_count:0;
  o.avg_pri_shard_bytes=o.pri_shards?o.pri_store_bytes/o.pri_shards:0;
  return o;
}
function patternRow(g,child){
  var open=!!state.open[g.pattern];
  var r='<tr class="g'+(child?" child":"")+(open?" open":"")+'" data-p="'+esc(g.pattern)+'" tabindex="0" aria-expanded="'+open+'">'+
    COLS.map(function(c){var v=g[c.k];return "<td"+(c.c?' class="'+c.c+'"':"")+">"+c.f(v,g)+"</td>";}).join("")+"</tr>";
  return open?r+detail(g):r;
}
function detail(g){
  var rows=g.members.map(function(m){return "<tr><td>"+nm(m.index)+'</td><td class="l"><span class="dot '+esc(m.health)+'"></span>'+esc(L(m.health))+
    '</td><td class="l">'+esc(L(m.status))+"</td><td>"+m.pri+"</td><td>"+m.rep+"</td><td>"+m.shards+"</td><td>"+num(m.docs)+
    "</td><td>"+bytes(m.store_bytes)+"</td><td>"+bytes(m.pri_store_bytes)+'</td><td class="l">'+esc(m.created)+"</td></tr>";}).join("");
  return '<tr class="detail"><td colspan="'+COLS.length+'"><table><thead><tr><th>'+esc(L("Index"))+'</th><th class="l">'+esc(L("Health"))+'</th><th class="l">'+esc(L("Status"))+"</th>"+
    "<th>"+esc(L("Pri"))+"</th><th>"+esc(L("Rep"))+"</th><th>"+esc(L("Shards"))+"</th><th>"+esc(L("Docs"))+"</th><th>"+esc(L("Total size"))+"</th><th>"+esc(L("Primary size"))+'</th><th class="l">'+esc(L("Created (UTC)"))+"</th></tr></thead><tbody>"+
    rows+"</tbody></table></td></tr>";
}
var current=[];
function render(){
  current=visible();
  var h="",nsys={};
  current.forEach(function(g){nsys[g.system]=1;});
  if(state.bySys){
    var bySys={},order=[];
    current.forEach(function(g){if(!bySys[g.system]){bySys[g.system]=[];order.push(g.system);}bySys[g.system].push(g);});
    var units=order.map(function(n){return bySys[n].length>1?aggregate(n,bySys[n]):bySys[n][0];}).sort(cmp);
    units.forEach(function(u){
      if(!u.children){h+=patternRow(u,false);return;}
      var open=!state.sysClosed[u.system];
      h+='<tr class="sys'+(open?" open":"")+'" data-s="'+esc(u.system)+'" tabindex="0" aria-expanded="'+open+'">'+
        COLS.map(function(c){var v=u[c.k];
          if(c.k==="system"||c.k==="subsystem"||c.k==="first"||c.k==="last")v="";
          return "<td"+(c.c?' class="'+c.c+'"':"")+">"+(v===""?"":c.f(v,u))+"</td>";}).join("")+"</tr>";
      if(open)u.children.forEach(function(g){h+=patternRow(g,true);});
    });
  }else{
    current.forEach(function(g){h+=patternRow(g,false);});
  }
  $("body").innerHTML=h||'<tr><td class="empty" colspan="'+COLS.length+'">'+esc(L("No patterns match this filter. Clear the search box or set Type and Health to All."))+"</td></tr>";
  var s={index_count:0,pri_shards:0,rep_shards:0,total_shards:0,docs:0,store_bytes:0,pri_store_bytes:0};
  current.forEach(function(g){for(var k in s)s[k]+=g[k];});
  var share=T.store_bytes?100*s.store_bytes/T.store_bytes:0;
  var foot={index_count:num(s.index_count),pri_shards:num(s.pri_shards),rep_shards:num(s.rep_shards),total_shards:num(s.total_shards),
    docs:num(s.docs),store_bytes:bytes(s.store_bytes),pri_store_bytes:bytes(s.pri_store_bytes),
    avg_index_bytes:bytes(s.index_count?s.store_bytes/s.index_count:0),avg_pri_shard_bytes:bytes(s.pri_shards?s.pri_store_bytes/s.pri_shards:0),
    pct:share.toFixed(2)+"%"};
  $("foot").innerHTML="<tr>"+COLS.map(function(c,i){return "<td"+(c.c?' class="'+c.c+'"':"")+">"+
    (i===0?esc(F("Total ({count})",{count:current.length})):(foot[c.k]||""))+"</td>";}).join("")+"</tr>";
  $("count").textContent=F("{shown} of {total} patterns, {systems} systems",{shown:current.length,total:G.length,systems:Object.keys(nsys).length});
  Array.prototype.forEach.call(document.querySelectorAll("#head th"),function(th){
    var c=COLS[+th.getAttribute("data-i")];
    if(c.k===state.key)th.setAttribute("aria-sort",state.dir>0?"ascending":"descending");else th.removeAttribute("aria-sort");});
}

function sortBy(i){var c=COLS[i];
  if(state.key===c.k)state.dir=-state.dir;else{state.key=c.k;state.dir=c.s?1:-1;}render();}
$("head").addEventListener("click",function(e){var th=e.target.closest("th");if(th)sortBy(+th.getAttribute("data-i"));});
$("head").addEventListener("keydown",function(e){if(e.key==="Enter"||e.key===" "){e.preventDefault();var th=e.target.closest("th");if(th)sortBy(+th.getAttribute("data-i"));}});
function toggle(tr){var p=tr.getAttribute("data-p");state.open[p]=!state.open[p];render();
  var again=document.querySelector('tr.g[data-p="'+CSS.escape(p)+'"]');if(again)again.focus();}
function toggleSys(tr){var n=tr.getAttribute("data-s");state.sysClosed[n]=!state.sysClosed[n];render();
  var again=document.querySelector('tr.sys[data-s="'+CSS.escape(n)+'"]');if(again)again.focus();}
function onRow(tr){if(tr.classList.contains("sys"))toggleSys(tr);else toggle(tr);}
$("body").addEventListener("click",function(e){var tr=e.target.closest("tr.g,tr.sys");if(tr)onRow(tr);});
$("body").addEventListener("keydown",function(e){var tr=e.target.closest("tr.g,tr.sys");if(tr&&(e.key==="Enter"||e.key===" ")){e.preventDefault();onRow(tr);}});
$("bysys").addEventListener("change",function(){state.bySys=this.checked;renderBar();render();});
$("q").addEventListener("input",function(){state.q=this.value.trim().toLowerCase();render();});
$("deep").addEventListener("change",function(){state.deep=this.checked;render();});
$("gran").addEventListener("change",function(){state.gran=this.value;render();});
$("health").addEventListener("change",function(){state.health=this.value;render();});
$("expand").addEventListener("click",function(){
  var anyClosed=current.some(function(g){return !state.open[g.pattern];});
  current.forEach(function(g){state.open[g.pattern]=anyClosed;});
  this.textContent=anyClosed?L("Collapse all"):L("Expand all");render();});
document.addEventListener("keydown",function(e){if(e.key==="/"&&document.activeElement!==$("q")){e.preventDefault();$("q").focus();}});

$("csv").addEventListener("click",function(){
  var keys=["system","subsystem","pattern","granularity","health","index_count","pri_shards","rep_shards","total_shards","docs","store_bytes",
    "pri_store_bytes","avg_index_bytes","avg_pri_shard_bytes","pct","first","last"];
  if(PROJ)keys.splice(3,0,"projects");
  var q=function(v){v=String(v==null?"":v);return /[",\n]/.test(v)?'"'+v.replace(/"/g,'""')+'"':v;};
  var out=[keys.join(",")].concat(current.map(function(g){return keys.map(function(k){return q(k==="projects"?g.owner_text:g[k]);}).join(",");}));
  var blob=new Blob([out.join("\n")+"\n"],{type:"text/csv"});
  var a=document.createElement("a");a.href=URL.createObjectURL(blob);
  a.download="index_patterns_"+String(D.meta.cluster_name).replace(/[^\w.-]+/g,"_")+".csv";
  document.body.appendChild(a);a.click();setTimeout(function(){URL.revokeObjectURL(a.href);a.remove();},0);});

renderBar();
render();
/* ---------------- growth ---------------- */
(function(){
var TL=D.timeline||{months:[],years:[]},H=D.history||[],HS=D.meta.history_source||"";
if(!TL.months.length&&!H.length&&HS!=="portal"){$("growth-sec").style.display="none";return;}
var gs={unit:"month",sys:"",field:"store_bytes"};
SYS.forEach(function(x){var o=document.createElement("option");o.value=x.system;o.textContent=x.system;$("g-sys").appendChild(o);});
var TOP=SYS.slice(0,6).map(function(x){return x.system;});
function plabel(p){return p.length===7?MON2[+p.slice(5,7)-1]+" "+p.slice(0,4):p;}
function chg(cur,prev){if(!prev)return "";var c=100*(cur-prev)/prev;
  return '<span class="'+(c>0?"up":c<0?"down":"")+'">'+(c>0?"+":"")+c.toFixed(1)+"%</span>";}

function rows(){
  var src=gs.unit==="month"?TL.months:TL.years, f=gs.field==="store_bytes"?"s":"p";
  return src.map(function(r){
    var x=gs.sys?(r.by_system[gs.sys]||{s:0,p:0,n:0}):null;
    return {period:r.period,partial:r.partial,v:x?x[f]:r[gs.field],n:x?x.n:r.index_count,r:r};
  });
}
function unitFor(max){var u=1,i=0,names=["B","KB","MB","GB","TB","PB"];
  while(max/u>=1024&&i<5){u*=1024;i++;}return {u:u,name:names[i]};}
function niceStep(raw){var pw=Math.pow(10,Math.floor(Math.log10(raw||1))),n=raw/pw;
  return (n<=1?1:n<=2?2:n<=5?5:10)*pw;}

/* stacks: [{name,color,get(row)}] or null for a single series */
function chart(el,R,stacks,labelFn){
  var W=960,Hh=270,pl=74,pr=12,pt=12,pb=34,n=R.length;
  if(!n){el.innerHTML='<p class="empty">'+esc(L("No data for this selection."))+"</p>";return;}
  var max=Math.max.apply(null,R.map(function(r){return r.v;}))||1;
  var un=unitFor(max),step=niceStep(max/un.u/4)*un.u,top=Math.ceil(max/step)*step||step;
  var ih=Hh-pt-pb,bw=(W-pl-pr)/n,gap=Math.max(1,Math.min(6,bw*.22));
  var y=function(v){return pt+ih*(1-v/top);};
  var o=['<svg viewBox="0 0 '+W+" "+Hh+'" role="img" aria-label="'+esc(L("Storage per period"))+'" direction="ltr">'];
  for(var t=0;t<=top+1;t+=step){
    o.push('<line class="grid" x1="'+pl+'" x2="'+(W-pr)+'" y1="'+y(t)+'" y2="'+y(t)+'"/>');
    var lv=t/un.u;o.push('<text x="'+(pl-8)+'" y="'+(y(t)+4)+'" text-anchor="end">'+(lv%1?lv.toFixed(1):lv)+" "+un.name+"</text>");
  }
  var every=Math.ceil(n/(W/72));
  R.forEach(function(r,i){
    var x=pl+i*bw+gap/2,w=Math.max(1,bw-gap),cls=r.partial?' class="partial"':"";
    var tip=F("{period}: {size}, {count} indices",{period:plabel(r.period),size:bytes(r.v),count:r.n==null?"–":r.n})+(r.partial?" "+L("(in progress)"):"");
    if(stacks){var base=0;
      stacks.forEach(function(st){var v=st.get(r);if(!v)return;
        o.push("<rect"+cls+' x="'+x+'" y="'+y(base+v)+'" width="'+w+'" height="'+Math.max(0,y(base)-y(base+v))+'" style="fill:'+st.color+'"><title>'+
          esc(tip+" | "+st.name+": "+bytes(v))+"</title></rect>");base+=v;});
    }else{
      o.push("<rect"+cls+' x="'+x+'" y="'+y(r.v)+'" width="'+w+'" height="'+Math.max(0,y(0)-y(r.v))+'" rx="1.5" style="fill:var(--s1)"><title>'+esc(tip)+"</title></rect>");
    }
    if(i%every===0)o.push('<text x="'+(x+w/2)+'" y="'+(Hh-pb+16)+'" text-anchor="middle">'+esc((labelFn||plabel)(r.period))+"</text>");
  });
  o.push("</svg>");el.innerHTML=o.join("");
}

function card(label,value,sub){return '<div class="gcard"><dt>'+label+'</dt><dd class="num">'+value+(sub?"<small>"+sub+"</small>":"")+"</dd></div>";}

function draw(){
  var R=rows(),full=R.filter(function(r){return !r.partial;}),month=gs.unit==="month";
  var win=month?12:3,recent=full.slice(-win);
  var avg=recent.length?recent.reduce(function(a,r){return a+r.v;},0)/recent.length:0;
  var last=full[full.length-1],prev=full[full.length-2];
  var peak=full.reduce(function(a,r){return !a||r.v>a.v?r:a;},null);
  var nowP=D.meta.generated.slice(0,month?7:4);
  var cur=R.filter(function(r){return r.period===nowP;})[0];
  var c="";
  c+=card(esc(month?L("Average per month"):L("Average per year")),bytes(avg),
    esc(month?F("last {count} complete months",{count:recent.length}):F("last {count} complete years",{count:recent.length})));
  if(last)c+=card(esc(month?F("Last complete month ({period})",{period:plabel(last.period)}):F("Last complete year ({period})",{period:plabel(last.period)})),
    bytes(last.v),prev?chg(last.v,prev.v)+" "+esc(F("vs {period}",{period:plabel(prev.period)})):"");
  if(peak)c+=card(esc(month?L("Largest month"):L("Largest year")),bytes(peak.v),esc(plabel(peak.period)));
  if(cur)c+=card(esc(F("{period} so far",{period:plabel(cur.period)})),bytes(cur.v),esc(L("in progress")));
  if(month&&avg)c+=card(esc(L("Projected next 12 months")),bytes(avg*12),esc(L("at the average rate")));
  $("g-cards").innerHTML=c;

  var stacks=null,leg="";
  if(!gs.sys){var f=gs.field==="store_bytes"?"s":"p";
    stacks=TOP.map(function(sname,i){return {name:sname,color:"var(--s"+(i+1)+")",get:function(r){var x=r.r.by_system[sname];return x?x[f]:0;}};});
    stacks.push({name:L("Other"),other:true,color:"var(--s11)",get:function(r){var t=r.r[gs.field];
      TOP.forEach(function(sname){var x=r.r.by_system[sname];if(x)t-=x[f];});return Math.max(0,t);}});
    leg=stacks.map(function(st){return '<span><i style="background:'+st.color+'"></i>'+(st.other?esc(st.name):nm(st.name))+"</span>";}).join("");
  }
  chart($("g-chart"),R,stacks);
  $("g-legend").innerHTML=leg;

  var cum=0,body=R.map(function(r,i){cum+=r.v;var p=i?R[i-1]:null;
      return {r:r,cum:cum,prev:(p&&!p.partial&&!r.partial)?p.v:0};}).reverse().map(function(x){
    var tag=x.r.partial?(x.r.period>=D.meta.generated.slice(0,x.r.period.length)?L("in progress"):L("partial")):"";
    return '<tr><td class="l">'+esc(plabel(x.r.period))+(tag?' <span class="tag">'+esc(tag)+"</span>":"")+"</td><td>"+num(x.r.n)+
      "</td><td>"+bytes(x.r.v)+"</td><td>"+chg(x.r.v,x.prev)+"</td><td>"+bytes(x.cum)+"</td></tr>";}).join("");
  $("g-table").innerHTML=body||'<tr><td class="empty" colspan="5">'+esc(L("No data for this selection."))+"</td></tr>";

  var src=TL.sources||{},und=TL.undated||{index_count:0};
  $("g-note").textContent=[
    F("Each index is counted in the month its data belongs to: the date in its name ({named} indices) or, when the name has no date, its creation date ({created} indices).",{named:src.name||0,created:src.created||0}),
    L("Only indices that exist today are counted, so data already deleted by retention is missing and older periods look smaller."),
    und.index_count?F("{count} indices without any date are left out.",{count:und.index_count}):"",
    L("Faded bars are incomplete periods (in progress, or the year the data starts); they are left out of averages and % changes.")
  ].filter(Boolean).join(" ");
}
["g-unit","g-sys","g-field"].forEach(function(id){$(id).addEventListener("change",function(){gs[id.slice(2)]=this.value;draw();});});
if(TL.months.length)draw();else{["g-cards","g-chart","g-table"].forEach(function(id){$(id).innerHTML="";});}

/* the cluster's size measured over time: between runs of this tool, or by ES Manager */
if(HS==="portal")$("h-title").textContent=L("Measured size over time");
if(H.length<2){
  var why;
  if(HS==="portal")why=D.meta.history_note?L(D.meta.history_note):L("ES Manager measures the cluster's size every day: the chart appears after two days.");
  else if(H.length===1)why=F("First snapshot saved to {file}. Run the tool again with the same --history file (for example once a month) and the measured growth will appear here.",{file:D.history_file});
  else why=L("Not enabled. Add --history /path/history.json to every run to record the real cluster size over time, including data that retention later deletes.");
  $("h-note").textContent=why;
  $("h-body").innerHTML="";
}else{
  var HR2=H.map(function(h,i){var p=i?H[i-1]:null,days=p?(new Date(h.time.replace(" ","T"))-new Date(p.time.replace(" ","T")))/864e5:0;
    return {period:h.time.slice(0,10),v:h.store_bytes,n:h.index_count,partial:false,h:h,p:p,days:days};});
  var first=HR2[0],lastH=HR2[HR2.length-1],span=(new Date(lastH.h.time.replace(" ","T"))-new Date(first.h.time.replace(" ","T")))/864e5;
  var perDay=span>0?(lastH.v-first.v)/span:0;
  $("h-note").textContent=HS==="portal"
    ?L("The cluster's size as ES Manager measured it, once a day. Unlike the chart above, it includes the effect of retention.")
    :F("{count} snapshots from {file}. Unlike the chart above, this is the real cluster size at each run, so it includes the effect of retention.",{count:H.length,file:D.history_file});
  var signed=function(v){return (v>=0?"+":"−")+bytes(Math.abs(v));};
  var hc='<dl class="gcards">'+card(esc(L("Change in the period")),signed(lastH.v-first.v),'<bdi dir="ltr">'+esc(first.period+" → "+lastH.period)+"</bdi>")+
    card(esc(L("Average growth per month")),signed(perDay*30.44),esc(F("over {days} days",{days:Math.round(span)})))+
    card(esc(L("Latest size")),bytes(lastH.v),esc(lastH.h.time+" UTC"))+"</dl>";
  hc+='<div class="chart"><div id="h-chart"></div></div><div class="wrap scroll" style="margin-top:12px"><table><thead><tr><th class="l">'+esc(L("When"))+"</th><th>"+esc(L("Indices"))+
    "</th><th>"+esc(L("Total size"))+"</th><th>"+esc(L("Change"))+"</th><th>"+esc(L("Per day"))+"</th></tr></thead><tbody>"+
    HR2.slice().reverse().map(function(x){var d=x.p?x.v-x.p.store_bytes:0;
      return '<tr><td class="l">'+esc(x.h.time)+"</td><td>"+(x.n==null?"–":num(x.n))+"</td><td>"+bytes(x.v)+"</td><td>"+(x.p?signed(d)+" "+chg(x.v,x.p.store_bytes):"")+
        "</td><td>"+(x.p&&x.days>0?signed(d/x.days):"")+"</td></tr>";}).join("")+"</tbody></table></div>";
  $("h-body").innerHTML=hc;
  chart($("h-chart"),HR2,null,function(p){return p;});
}
})();


/* ---------------- cluster health & disk ---------------- */
(function(){
var C=D.cluster;
if(!C||(!C.status&&!C.disk_nodes.length)){return;}
$("cluster-sec").hidden=false;
function card(label,value,sub,cls){return '<div class="gcard"><dt>'+label+'</dt><dd class="num'+(cls?" "+cls:"")+'">'+value+(sub?"<small>"+sub+"</small>":"")+"</dd></div>";}
var W=C.watermark||{kind:"ratio",pct:85};
function wmText(){
  if(W.kind==="off")return L("off");
  if(W.kind==="bytes")return F("{free} free",{free:bytes(W.free_bytes)});
  return W.headroom_bytes?F("{pct}%, or {free} free on large disks",{pct:W.pct,free:bytes(W.headroom_bytes)}):W.pct+"%";}
var over=C.disk_nodes.some(function(n){return n.limit_pct!=null&&n.percent>=n.limit_pct;});
var c="";
if(C.status)c+=card(esc(L("Health")),esc(L(C.status)),'<bdi dir="ltr">'+esc(F("nodes: {nodes} \u00b7 data nodes: {data}",{nodes:num(C.nodes),data:num(C.data_nodes)}))+"</bdi>","st-"+esc(C.status));
if(C.active_shards!=null){var parts=[F("{count} primary",{count:num(C.active_primary_shards)})];
  if(C.relocating_shards)parts.push(F("{count} relocating",{count:C.relocating_shards}));
  if(C.initializing_shards)parts.push(F("{count} initializing",{count:C.initializing_shards}));
  c+=card(esc(L("Active shards")),num(C.active_shards),esc(parts.join(", ")));}
if(C.unassigned_shards!=null)c+=card(esc(L("Unassigned shards")),num(C.unassigned_shards),
  esc(C.unassigned_shards?L("replicas or primaries without a node"):L("none")),C.unassigned_shards?"st-yellow":"");
if(C.disk_total){var pct=100*C.disk_used/C.disk_total;
  c+=card(esc(L("Disk used")),bytes(C.disk_used)+" ("+pct.toFixed(1)+"%)",esc(F("of {total} on data nodes",{total:bytes(C.disk_total)})),over?"st-red":pct>=70?"st-yellow":"");
  c+=card(esc(L("Free before the low watermark")),bytes(C.headroom_bytes),"<bdi>"+esc(wmText())+"</bdi> \u00b7 "+esc(L("above it, Elasticsearch stops placing new shards on a node")));}
if(C.runway_days!=null){
  var how=C.growth_method==="measured"?F("measured over {days} days",{days:C.growth_basis}):L("from data per month; ignores retention, so likely pessimistic");
  var when=new Date(Date.now()+C.runway_days*864e5);
  c+=card(esc(L("Estimated time until the low watermark")),esc(C.runway_days>3650?L("10+ years"):F("{count} days",{count:num(C.runway_days)})),
    esc(F("about {month} {year}, at +{rate} a day, {how}",{month:MON2[when.getUTCMonth()],year:when.getUTCFullYear(),rate:bytes(C.growth_per_day),how:how})),
    C.runway_days<90?"st-red":C.runway_days<180?"st-yellow":"");
}else if(C.disk_total&&C.growth_method==="measured"&&C.growth_per_day<=0){
  c+=card(esc(L("Estimated time until the low watermark")),esc(L("not growing")),esc(L("size is flat or shrinking in the history")));
}
$("c-cards").innerHTML=c;
if(C.disk_nodes.length){
  $("c-nodes").innerHTML=C.disk_nodes.map(function(n){
    var cls=n.limit_pct!=null&&n.percent>=n.limit_pct?"bad":n.limit_pct!=null&&n.percent>=n.limit_pct-15?"warn":"";
    return '<tr><td class="l">'+nm(n.node)+'</td><td class="l">'+nm(n.host||n.ip)+"</td><td>"+num(n.shards)+"</td><td>"+bytes(n.indices_bytes)+
      "</td><td>"+bytes(n.used_bytes)+"</td><td>"+bytes(n.avail_bytes)+"</td><td>"+bytes(n.total_bytes)+
      '</td><td class="l"><span class="meter"><i class="'+cls+'" style="width:'+Math.min(100,n.percent)+'%"></i></span>'+n.percent.toFixed(1)+"%</td></tr>";}).join("");
}else{$("c-nodes-wrap").hidden=true;}
$("c-note").textContent=[C.warnings&&C.warnings.length?F("Could not read: {what}.",{what:C.warnings.join("; ")}):"",
  L("Disk figures include everything on the data path, not only Elasticsearch data.")].filter(Boolean).join(" ");
})();

/* ---------------- live mode (served by --serve) ---------------- */
(function(){
var LV=D.meta.live; if(!LV)return;
var KEY="esr-view";
function save(){try{sessionStorage.setItem(KEY,JSON.stringify({q:$("q").value,deep:$("deep").checked,bysys:$("bysys").checked,
  gran:$("gran").value,health:$("health").value,gu:$("g-unit").value,gsys:$("g-sys").value,gf:$("g-field").value,y:window.scrollY}));}catch(e){}}
function restore(){var v;try{v=JSON.parse(sessionStorage.getItem(KEY)||"null");}catch(e){v=null;}
  if(!v)return;
  function set(id,val,ev,prop){var el=$(id);if(!el||val==null)return;el[prop||"value"]=val;el.dispatchEvent(new Event(ev));}
  set("q",v.q,"input");set("deep",v.deep,"change","checked");set("bysys",v.bysys,"change","checked");
  set("gran",v.gran,"change");set("health",v.health,"change");
  set("g-unit",v.gu,"change");set("g-sys",v.gsys,"change");set("g-field",v.gf,"change");
  if(v.y)setTimeout(function(){window.scrollTo(0,v.y);},0);}
function reload(){save();location.reload();}
restore();
$("live").hidden=false;
var nxt=new Date(LV.next_at*1000);
function hm(d){return ("0"+d.getUTCHours()).slice(-2)+":"+("0"+d.getUTCMinutes()).slice(-2);}
function paint(busy){
  $("live").classList.toggle("busy",!!busy);
  $("live-text").innerHTML='<span class="pulse"></span>'+esc(busy?L("Collecting new data…")
    :F("Live: updated {time} UTC, next update at {next} UTC (every {minutes} min)",{time:D.meta.generated.slice(11,16),next:hm(nxt),minutes:LV.interval_min}));}
paint(LV.collecting);
if(LV.error){$("live-error").hidden=false;$("live-error").textContent=F("The last update failed at {time}: {error}. Showing data from {generated} UTC.",
  {time:LV.error_at,error:LV.error,generated:D.meta.generated});}
function poll(){fetch("api/status",{cache:"no-store"}).then(function(r){return r.json();}).then(function(st){
  if(st.generated&&st.generated!==D.meta.generated){reload();return;}
  if(st.error&&!st.collecting&&st.error!==LV.error){reload();return;}
  paint(st.collecting);setTimeout(poll,st.collecting?3000:20000);}).catch(function(){setTimeout(poll,30000);});}
setTimeout(poll,20000);
$("live-refresh").addEventListener("click",function(){var b=this;b.disabled=true;
  fetch("api/refresh",{method:"POST",headers:{"X-Requested-With":"es-index-report"}}).then(function(){paint(true);setTimeout(poll,3000);})
  .catch(function(){b.disabled=false;});});
})();
})();
</script>
</body>
</html>
"""

if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(130)

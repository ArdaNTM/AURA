#!/usr/bin/env python3
"""Offline review of a tenancy-wide OCI A1 Usage_Only export; never authorizes Apply."""
import argparse
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import json
from pathlib import Path
import sys

from tenancy_preflight import decimal, ensure

# Conservative Always Free program limits, not a price quote or contract assertion.
METERS = {
    "B93297": ("ocpu_hours", {"ocpu per hour", "ocpu hours", "ocpu-hour", "ocpu-hours"}, 1500, 2),
    "B93298": ("memory_gb_hours", {"gigabyte per hour", "gb hours", "gb-hour", "gb-hours"}, 9000, 12),
}


def utc(value):
    dt = datetime.fromisoformat(value)
    ensure(dt.utcoffset() == timedelta(0), "Zaman UTC olmalı.")
    return dt.astimezone(timezone.utc)


def bound(value):
    number = decimal(value)
    ensure(0 <= number <= 10**12, "Ölçüm veya üst sınır geçersiz.")
    return number


def assess(doc, verified_at, coverage_start, coverage_end, launch, other_ocpu, other_gb):
    start = verified_at.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    next_month = (start + timedelta(days=32)).replace(day=1)
    whole_day = coverage_end == coverage_end.replace(hour=0, minute=0, second=0, microsecond=0)
    ensure(coverage_start == start and whole_day
           and start < coverage_end <= verified_at - timedelta(hours=48),
           "UTC ay başından başlayan, en az 48 saat olgunlaşmış tam günlük kanıt yok.")
    ensure(verified_at <= launch < next_month, "Başlatma aynı UTC ayı içinde ve incelemeden sonra olmalı.")
    ensure(isinstance(doc, dict) and doc.get("data") and not any(
        doc.get(k) for k in ("opc-next-page", "next-page")), "Kullanım çıktısı eksik veya sayfalanmış.")
    rows = doc["data"]["items"]
    # The documented owner command filters exactly these two SKUs and aggregates by time.
    # Require both to be explicitly present, even if the metered amount is zero.
    ensure(type(rows) is list and len(rows) == 2, "İki sayaç da ayrı ve tek satır halinde gerekli.")
    usage = {}
    for row in rows:
        sku = row["sku-part-number"]
        ensure(sku in METERS and sku not in usage, "Beklenmeyen veya çift sayaç.")
        ensure(row["unit"].strip().lower() in METERS[sku][1], "Sayaç birimi doğrulanamadı.")
        ensure(utc(row["time-usage-started"]) == coverage_start and utc(row["time-usage-ended"]) == coverage_end,
               "Sayaç tarihleri istenen kanıt aralığıyla eşleşmiyor.")
        usage[sku] = bound(row["computed-quantity"])
    # Integer ceiling avoids understating projected partial-hour use.
    hours = (next_month - launch) // timedelta(hours=1)
    if next_month - launch > timedelta(hours=hours):
        hours += 1
    readings = {}
    for (sku, (name, _, limit, shape)), extra in zip(METERS.items(), (other_ocpu, other_gb), strict=True):
        extra = bound(extra)
        planned = shape * hours
        expected = usage[sku] + extra + planned
        readings[name] = dict(sku=sku, limit=limit, metered=str(usage[sku]),
                              owner_bound_unreconciled_and_other=str(extra),
                              proposed=planned, headroom=str(limit - expected), fits=expected <= limit)
    return dict(coverage_start=coverage_start.isoformat(), coverage_end=coverage_end.isoformat(),
                owner_assumption_required=True, remaining_utc_month_hours=hours, meters=readings,
                estimated_a1_meters_fit=all(x["fits"] for x in readings.values()),
                apply_authorized=False, zero_cost_guaranteed=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("export", type=Path)
    for name in ("coverage-start", "coverage-end", "launch"):
        parser.add_argument("--" + name, type=utc, required=True)
    for name in ("other-ocpu-hours-upper-bound", "other-memory-gb-hours-upper-bound"):
        parser.add_argument("--" + name, required=True)
    args = parser.parse_args()
    try:
        with args.export.open("rb") as stream:
            raw = stream.read(1024 * 1024 + 1)
        ensure(len(raw) <= 1024 * 1024, "Kullanım çıktısı boyut sınırını aşıyor.")
        result = assess(json.loads(raw, parse_float=Decimal), datetime.now(timezone.utc),
                        args.coverage_start, args.coverage_end, args.launch,
                        args.other_ocpu_hours_upper_bound, args.other_memory_gb_hours_upper_bound)
    except (ValueError, KeyError, TypeError, ArithmeticError, AttributeError, OSError):
        print("DUR: Kullanım kanıtı, birimler, tarih aralığı veya Owner üst sınırı doğrulanamadı.", file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2, sort_keys=True))
    return 0 if result["estimated_a1_meters_fit"] else 3


if __name__ == "__main__":
    raise SystemExit(main())

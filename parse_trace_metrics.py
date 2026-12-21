#!/usr/bin/env python3
"""Summarize per-span latency metrics from a local Google Cloud Trace v1 JSON export.

Accepted JSON shapes:
- Single Trace object: {"traceId": "...", "spans": [...]}
- ListTraces response: {"traces": [{"traceId": "...", "spans": [...]}]}
- JSON array of Trace objects: [{"traceId": "...", "spans": [...]}]

Each span must include Cloud Trace v1 `name`, `startTime`, and `endTime` fields
with RFC 3339 timezone-aware timestamps.
"""

import argparse
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
import json
import math
from pathlib import Path
import sys


@dataclass(frozen=True)
class SpanSummary:
    name: str
    count: int
    avg_ms: float
    p50_ms: float
    p95_ms: float
    max_ms: float


def parse_timestamp(value: object, field: str, span_ref: str) -> datetime:
    """Parse a timezone-aware RFC 3339 timestamp string."""
    if not isinstance(value, str):
        raise ValueError(f"{span_ref}: missing or non-string '{field}'.")
    try:
        dt = datetime.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"{span_ref}: invalid RFC 3339 '{field}': {value!r}.") from exc
    if dt.tzinfo is None:
        raise ValueError(f"{span_ref}: '{field}' is missing a timezone offset: {value!r}.")
    return dt


def extract_traces(payload: object) -> list[dict]:
    """Extract Cloud Trace v1 trace objects from a parsed JSON payload."""
    if isinstance(payload, dict) and isinstance(payload.get("traces"), list):
        traces = payload["traces"]
    elif isinstance(payload, dict) and isinstance(payload.get("spans"), list):
        traces = [payload]
    elif isinstance(payload, list):
        traces = payload
    else:
        raise ValueError(
            "Expected Cloud Trace v1 JSON: a trace object with 'spans', "
            "a response object with 'traces', or a list of trace objects."
        )

    for idx, trace in enumerate(traces):
        if not isinstance(trace, dict) or not isinstance(trace.get("spans"), list):
            raise ValueError(
                f"Invalid trace entry at index {idx}: expected an object with a 'spans' list."
            )
    return traces


def collect_latencies_ms(traces: list[dict]) -> tuple[dict[str, list[float]], int]:
    """Group span durations (in milliseconds) by span name."""
    latencies: dict[str, list[float]] = defaultdict(list)
    total_spans = 0

    for trace_idx, trace in enumerate(traces):
        trace_label = trace.get("traceId") or f"trace[{trace_idx}]"
        for span_idx, span in enumerate(trace["spans"]):
            if not isinstance(span, dict):
                raise ValueError(f"{trace_label} span[{span_idx}]: expected an object.")
            span_label = span.get("spanId") or f"span[{span_idx}]"
            span_ref = f"{trace_label}/{span_label}"

            name = span.get("name")
            if not isinstance(name, str) or not name:
                raise ValueError(f"{span_ref}: missing or empty 'name'.")

            start = parse_timestamp(span.get("startTime"), "startTime", span_ref)
            end = parse_timestamp(span.get("endTime"), "endTime", span_ref)
            duration_ms = (end - start).total_seconds() * 1000.0
            if duration_ms < 0:
                raise ValueError(
                    f"{span_ref} ({name}): endTime precedes startTime ({duration_ms:.2f} ms)."
                )

            latencies[name].append(duration_ms)
            total_spans += 1

    return latencies, total_spans


def percentile(sorted_values: list[float], p: float) -> float:
    """Compute percentile p in [0, 100] with linear interpolation (R-7)."""
    if not sorted_values:
        raise ValueError("Cannot compute percentile of an empty list.")
    index = (len(sorted_values) - 1) * (p / 100.0)
    lower = math.floor(index)
    upper = math.ceil(index)
    if lower == upper:
        return sorted_values[lower]
    weight = index - lower
    return sorted_values[lower] + weight * (sorted_values[upper] - sorted_values[lower])


def summarize_latencies(latencies_by_name: dict[str, list[float]]) -> list[SpanSummary]:
    """Compute latency summary statistics sorted by p95 descending."""
    summaries = []
    for name, values in latencies_by_name.items():
        ordered = sorted(values)
        count = len(ordered)
        summaries.append(
            SpanSummary(
                name=name,
                count=count,
                avg_ms=sum(ordered) / count,
                p50_ms=percentile(ordered, 50),
                p95_ms=percentile(ordered, 95),
                max_ms=ordered[-1],
            )
        )
    summaries.sort(key=lambda s: (-s.p95_ms, -s.count, s.name))
    return summaries


def format_table(summaries: list[SpanSummary]) -> str:
    """Render span latency summaries as an aligned plain-text table."""
    headers = ("Span Name", "Count", "Avg (ms)", "p50 (ms)", "p95 (ms)", "Max (ms)")
    rows = [
        (
            s.name,
            str(s.count),
            f"{s.avg_ms:.2f}",
            f"{s.p50_ms:.2f}",
            f"{s.p95_ms:.2f}",
            f"{s.max_ms:.2f}",
        )
        for s in summaries
    ]
    widths = [max(len(h), *(len(row[i]) for row in rows)) for i, h in enumerate(headers)]

    def render_row(cells: tuple[str, ...]) -> str:
        formatted = [
            cells[0].ljust(widths[0]),
            *(cells[i].rjust(widths[i]) for i in range(1, len(cells))),
        ]
        return "  ".join(formatted)

    lines = [
        render_row(headers),
        "  ".join("-" * width for width in widths),
        *(render_row(row) for row in rows),
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Summarize per-span latency metrics from a Cloud Trace v1 JSON export."
    )
    parser.add_argument("trace_file", type=Path, help="Path to the Cloud Trace JSON export file.")
    args = parser.parse_args(argv)

    try:
        payload = json.loads(args.trace_file.read_text(encoding="utf-8"))
        traces = extract_traces(payload)
        latencies, total_spans = collect_latencies_ms(traces)
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    if total_spans == 0:
        print(f"No spans found in {args.trace_file}.")
        return 0

    summaries = summarize_latencies(latencies)
    print(f"Parsed {total_spans} span(s) across {len(traces)} trace(s) from {args.trace_file}\n")
    print(format_table(summaries))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

# Omantel Elastic Stack Training \u2014 Full Data Pack

This is the single, complete data pack for the lab catalog. It combines your real
Oman call/tower/subscriber data (enriched with operational fields) with a small
supplementary set of raw, unstructured log files needed for the log-parsing labs.
If a lab references a filename, it's in here.

## Folder Structure

```
00_index_mappings_oman.json          Mapping definitions for the 5 Oman indices
01_calls_oman_enriched.ndjson        -> cdr-oman-2025.09        (5,000 docs)
02_towers_oman_enriched.ndjson       -> towers-oman             (5,000 docs)
03_users_oman_enriched.ndjson        -> users-oman              (5,000 docs)
04_performance_metrics_oman.ndjson   -> perf-metrics-oman       (5,055 docs)
05_protocol_signaling_oman.ndjson    -> protocol-signaling-oman (29,913 docs)
generate_merged_data.py              Regenerates the 5 files above

supplementary_logs/
  02_network_logs_raw.log            Used by Lab 1, Lab 13, Lab 14 (Filebeat + grok)
  03_network_logs_parsed_messy.ndjson  Used by Lab 15 (data cleaning)
```

The supplementary_logs folder is kept separate because it's a different kind of
data \u2014 raw device logs with no real-world source, used only for the labs that
specifically teach log parsing and cleanup. Everything else in this pack is your
real, enriched Oman data.

## Part 1 \u2014 Oman Data (Labs 2\u201312, 16\u201333)

All 5,000 calls, 5,000 towers, and 5,000 subscribers from your original files,
enriched with call_status, signal_strength, tower performance, and protocol data.
Two scenarios are built in and reused across many labs:

- **The Incident**: city Ibri, tower T7, 2025-09-24 20:39\u201322:39, cause code 34
  (\u201cNo circuit/channel available\u201d).
- **The Slow Degradation**: city Jalan Bani Bu Hassan, tower T11, gradual decline
  from 2025-09-27 to 2025-09-30.

### Creating indices with mappings

```bash
curl -X PUT "localhost:9200/cdr-oman-2025.09" \
  -H "Content-Type: application/json" \
  -d '{"mappings": {"properties": { ... copy from 00_index_mappings_oman.json ... }}}'
```

Repeat for towers-oman, users-oman, perf-metrics-oman, and protocol-signaling-oman.

### Bulk loading

```bash
curl -X POST "localhost:9200/_bulk" -H "Content-Type: application/x-ndjson" --data-binary @01_calls_oman_enriched.ndjson
curl -X POST "localhost:9200/_bulk" -H "Content-Type: application/x-ndjson" --data-binary @02_towers_oman_enriched.ndjson
curl -X POST "localhost:9200/_bulk" -H "Content-Type: application/x-ndjson" --data-binary @03_users_oman_enriched.ndjson
curl -X POST "localhost:9200/_bulk" -H "Content-Type: application/x-ndjson" --data-binary @04_performance_metrics_oman.ndjson
curl -X POST "localhost:9200/_bulk" -H "Content-Type: application/x-ndjson" --data-binary @05_protocol_signaling_oman.ndjson
```

## Part 2 \u2014 Supplementary Logs (Labs 1, 13, 14, 15)

These are plain-text, unstructured device logs used only to teach Filebeat setup
and grok parsing \u2014 your uploaded files didn't include this kind of raw log data,
so this is synthetic, but it's what the labs above have been referencing all along.

**02_network_logs_raw.log** (1,327 lines) \u2014 plain text, NOT bulk-formatted. Don't
post this to `_bulk`. It's meant to be:
- Shipped via Filebeat (Lab 1), pointing at this file as the log source, or
- Pasted into an ingest pipeline's simulate/test panel (Lab 13\u201314) to build and
  test a grok pattern.

About 85% of lines follow one vendor's format, ~12% follow a second, different
vendor format, and ~3% are deliberately malformed \u2014 intentional, for the Lab 14
troubleshooting exercise.

**03_network_logs_parsed_messy.ndjson** (1,159 docs) \u2014 bulk-ready, but
deliberately messy (inconsistent casing, stray whitespace, missing fields). Used
by Lab 15. Load it into an index called `network-logs-2026.07` WITHOUT a mapping
first, so dynamic mapping guesses field types and the mess is visible \u2014 that's
the point of the lab.

```bash
curl -X POST "localhost:9200/_bulk" -H "Content-Type: application/x-ndjson" --data-binary @supplementary_logs/03_network_logs_parsed_messy.ndjson
```

## Creating Index Patterns in Kibana

- cdr-oman-2025.09
- towers-oman
- users-oman
- perf-metrics-oman
- protocol-signaling-oman
- network-logs-raw-lab1 (created during Lab 1, after Filebeat ships the raw log)
- network-logs-2026.07 (created during Lab 15)

## Regenerating

`generate_merged_data.py` (seeded with `random.seed(42)`) regenerates the five
Oman files deterministically from the original uploaded CSVs. The two
supplementary log files are static and don't need regenerating.

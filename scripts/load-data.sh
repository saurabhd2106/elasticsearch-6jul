#!/bin/sh
set -eu

DATA_DIR="/data"
MAPPINGS_FILE="${DATA_DIR}/00_index_mappings_oman.json"
ES_URL="${ELASTICSEARCH_URL:-http://host.docker.internal:9200}"
FORCE_RECREATE="${FORCE_RECREATE:-true}"

MAPPED_INDICES="cdr-oman-2025.09 towers-oman users-oman perf-metrics-oman protocol-signaling-oman"

BULK_FILES="
${DATA_DIR}/01_calls_oman_enriched.ndjson
${DATA_DIR}/02_towers_oman_enriched.ndjson
${DATA_DIR}/03_users_oman_enriched.ndjson
${DATA_DIR}/04_performance_metrics_oman.ndjson
${DATA_DIR}/05_protocol_signaling_oman.ndjson
${DATA_DIR}/supplementary_logs/03_network_logs_parsed_messy.ndjson
"

wait_for_elasticsearch() {
  echo "Waiting for Elasticsearch at ${ES_URL}..."
  retries=30
  while [ "$retries" -gt 0 ]; do
    if curl -sf "${ES_URL}/_cluster/health" | grep -q '"status":"green"\|"status":"yellow"'; then
      echo "Elasticsearch is ready."
      return 0
    fi
    retries=$((retries - 1))
    sleep 5
  done
  echo "ERROR: Elasticsearch did not become ready in time." >&2
  exit 1
}

index_exists() {
  curl -sf -o /dev/null -w "%{http_code}" "${ES_URL}/$1" | grep -q "200"
}

create_mapped_indices() {
  echo "Creating mapped indices..."
  for index in $MAPPED_INDICES; do
    if index_exists "$index"; then
      if [ "$FORCE_RECREATE" = "true" ]; then
        echo "  Deleting existing index: ${index}"
        curl -sf -X DELETE "${ES_URL}/${index}" > /dev/null
      else
        echo "  Skipping existing index: ${index}"
        continue
      fi
    fi

    mappings=$(jq -c ".[\"${index}\"].mappings" "$MAPPINGS_FILE")
    echo "  Creating index: ${index}"
    response=$(curl -sf -X PUT "${ES_URL}/${index}" \
      -H "Content-Type: application/json" \
      -d "{\"mappings\": ${mappings}}")
    echo "    ${response}"
  done
}

recreate_messy_logs_index() {
  index="network-logs-2026.07"
  if index_exists "$index"; then
    if [ "$FORCE_RECREATE" = "true" ]; then
      echo "  Deleting existing index: ${index}"
      curl -sf -X DELETE "${ES_URL}/${index}" > /dev/null
    else
      echo "  Skipping existing index: ${index}"
      return 0
    fi
  fi
  echo "  Index ${index} will use dynamic mapping (no pre-defined mapping)."
}

bulk_load() {
  echo "Bulk loading NDJSON files..."
  for file in $BULK_FILES; do
    if [ ! -f "$file" ]; then
      echo "ERROR: Missing file: ${file}" >&2
      exit 1
    fi
    echo "  Loading: $(basename "$file")"
    response=$(curl -sf -X POST "${ES_URL}/_bulk" \
      -H "Content-Type: application/x-ndjson" \
      --data-binary "@${file}")
    if echo "$response" | grep -q '"errors":true'; then
      echo "ERROR: Bulk load failed for ${file}" >&2
      echo "$response" | jq '.items[] | select(.index.error != null) | .index.error' 2>/dev/null | head -5 >&2
      exit 1
    fi
    count=$(echo "$response" | jq '.items | length')
    echo "    Loaded ${count} items."
  done
}

verify_indices() {
  echo ""
  echo "Refreshing indices..."
  curl -sf -X POST "${ES_URL}/_refresh" > /dev/null

  echo ""
  echo "Index summary:"
  curl -sf "${ES_URL}/_cat/indices?v&s=index"

  echo ""
  echo "Document counts:"
  for index in $MAPPED_INDICES network-logs-2026.07; do
    count=$(curl -sf "${ES_URL}/${index}/_count" | jq '.count')
    echo "  ${index}: ${count}"
  done
}

wait_for_elasticsearch
create_mapped_indices
recreate_messy_logs_index
bulk_load
verify_indices

echo ""
echo "Data load complete."

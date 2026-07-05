import csv
import json
import random
from datetime import datetime, timedelta
from collections import defaultdict, Counter

random.seed(42)

UP = "/mnt/user-data/uploads"
OUT = "/home/claude/labs/merged"
import os
os.makedirs(OUT, exist_ok=True)

# ---------------------------------------------------------------------------
# Load the three uploaded files as-is
# ---------------------------------------------------------------------------

def load_csv(path):
    with open(path) as f:
        return list(csv.DictReader(f))

calls = load_csv(f"{UP}/calls_oman_full.csv")
towers = load_csv(f"{UP}/towers_oman_full.csv")
users = load_csv(f"{UP}/users_oman_full.csv")

print(f"Loaded {len(calls)} calls, {len(towers)} towers, {len(users)} users")

# ---------------------------------------------------------------------------
# Build city -> tower lookup
# ---------------------------------------------------------------------------

towers_by_city = defaultdict(list)
for t in towers:
    towers_by_city[t["city"]].append(t["tower_id"])

# Call volume per city -> pick the 25 busiest cities as "actively monitored"
call_city_counts = Counter(c["city"] for c in calls)
MONITORED_CITIES = [city for city, _ in call_city_counts.most_common(15)]
MONITORED_TOWER_BY_CITY = {city: towers_by_city[city][0] for city in MONITORED_CITIES}
MONITORED_TOWER_IDS = set(MONITORED_TOWER_BY_CITY.values())

INCIDENT_CITY = MONITORED_CITIES[0]                 # busiest city
DEGRADE_CITY = MONITORED_CITIES[1]                  # 2nd busiest city, kept distinct
INCIDENT_TOWER = MONITORED_TOWER_BY_CITY[INCIDENT_CITY]
DEGRADE_TOWER = MONITORED_TOWER_BY_CITY[DEGRADE_CITY]

# Time window: data spans Sept 2025. Use the last 14 days for hourly ops data.
ALL_TS = [datetime.fromisoformat(c["timestamp"]) for c in calls]
DATA_END = max(ALL_TS)
DATA_START = min(ALL_TS)
WINDOW_START = DATA_END - timedelta(days=14)

INCIDENT_START = DATA_END - timedelta(days=6, hours=3)
INCIDENT_END = INCIDENT_START + timedelta(hours=2)
INCIDENT_DAY = INCIDENT_START.date()  # CDR-level bias uses the full day (call volume per city is too sparse for a 2-hour slice)
INCIDENT_CAUSE_CODE = 34  # No circuit/channel available

DEGRADE_START = DATA_END - timedelta(days=3)

print(f"Data range: {DATA_START} to {DATA_END}")
print(f"Monitored cities ({len(MONITORED_CITIES)}): {MONITORED_CITIES[:5]}...")
print(f"Incident: {INCIDENT_CITY} / {INCIDENT_TOWER}, {INCIDENT_START} to {INCIDENT_END}")
print(f"Degradation: {DEGRADE_CITY} / {DEGRADE_TOWER}, starting {DEGRADE_START}")

CAUSE_CODES = [
    {"code": 16, "description": "Normal call clearing"},
    {"code": 17, "description": "User busy"},
    {"code": 18, "description": "No user responding"},
    {"code": 34, "description": "No circuit/channel available"},
    {"code": 38, "description": "Network out of order"},
    {"code": 3,  "description": "No route to destination"},
    {"code": 41, "description": "Temporary failure"},
]


def write_bulk(filename, index_name, docs, id_field=None):
    path = f"{OUT}/{filename}"
    with open(path, "w") as f:
        for doc in docs:
            action = {"index": {"_index": index_name}}
            if id_field and id_field in doc:
                action["index"]["_id"] = doc[id_field]
            f.write(json.dumps(action) + "\n")
            f.write(json.dumps(doc) + "\n")
    print(f"Wrote {len(docs)} docs -> {path}")


# ---------------------------------------------------------------------------
# 1. Enrich CALLS: add call_status, signal_strength, serving_tower_id, location
# ---------------------------------------------------------------------------

enriched_calls = []
for c in calls:
    ts = datetime.fromisoformat(c["timestamp"])
    call_type = c["call_type"]
    duration = int(c["duration_sec"])
    city = c["city"]

    in_incident = (city == INCIDENT_CITY) and (ts.date() == INCIDENT_DAY)
    in_degrade = (city == DEGRADE_CITY) and (ts >= DEGRADE_START)

    # Base status logic
    if call_type == "SMS":
        status = random.choices(["completed", "failed"], weights=[96, 4])[0]
    else:
        if duration == 0:
            status = random.choices(["failed", "busy"], weights=[65, 35])[0]
        elif duration < 10:
            status = random.choices(["dropped", "completed"], weights=[35, 65])[0]
        else:
            status = random.choices(["completed", "dropped"], weights=[97, 3])[0]

    # Incident bias: heavily skew toward dropped/failed during the incident window
    if in_incident and call_type != "SMS":
        status = random.choices(["dropped", "failed", "completed"], weights=[60, 20, 20])[0]

    # Gradual degradation bias: mild increase in dropped rate, scaling with time into window
    if in_degrade and call_type != "SMS":
        hours_in = (ts - DEGRADE_START).total_seconds() / 3600
        factor = min(hours_in / 72, 1.0)
        if random.random() < 0.15 * factor:
            status = "dropped"

    # Signal strength, correlated with outcome
    base_signal = random.randint(-95, -65)
    if status in ("dropped", "failed"):
        base_signal -= random.randint(10, 25)
    if in_incident:
        base_signal -= random.randint(10, 20)
    if in_degrade:
        hours_in = (ts - DEGRADE_START).total_seconds() / 3600
        base_signal -= int(15 * min(hours_in / 72, 1.0))

    serving_tower = random.choice(towers_by_city[city]) if towers_by_city[city] else None

    doc = dict(c)  # keep every original field untouched
    doc["duration_sec"] = duration
    doc["amount"] = float(c["amount"])
    doc["lat"] = float(c["lat"])
    doc["lon"] = float(c["lon"])
    doc["location"] = {"lat": float(c["lat"]), "lon": float(c["lon"])}
    doc["serving_tower_id"] = serving_tower
    doc["call_status"] = status
    doc["signal_strength"] = max(-120, base_signal)

    enriched_calls.append(doc)

write_bulk("01_calls_oman_enriched.ndjson", "cdr-oman-2025.09", enriched_calls, id_field="call_id")

# ---------------------------------------------------------------------------
# 2. Enrich TOWERS: add geo_point (jittered per tower), vendor, capacity, monitored flag
# ---------------------------------------------------------------------------

VENDORS = ["Nokia", "Ericsson", "Huawei", "ZTE"]
enriched_towers = []
for t in towers:
    lat = float(t["lat"]) + random.uniform(-0.03, 0.03)
    lon = float(t["lon"]) + random.uniform(-0.03, 0.03)
    doc = dict(t)
    doc["lat"] = lat
    doc["lon"] = lon
    doc["location"] = {"lat": lat, "lon": lon}
    doc["vendor"] = random.choice(VENDORS)
    doc["capacity_channels"] = random.choice([64, 96, 128, 192])
    doc["install_date"] = (datetime(2016, 1, 1) + timedelta(days=random.randint(0, 2900))).strftime("%Y-%m-%d")
    doc["monitored"] = t["tower_id"] in MONITORED_TOWER_IDS
    enriched_towers.append(doc)

write_bulk("02_towers_oman_enriched.ndjson", "towers-oman", enriched_towers, id_field="tower_id")

# ---------------------------------------------------------------------------
# 3. Enrich USERS: add geo_point only
# ---------------------------------------------------------------------------

enriched_users = []
for u in users:
    lat = float(u["lat"])
    lon = float(u["lon"])
    doc = dict(u)
    doc["lat"] = lat
    doc["lon"] = lon
    doc["location"] = {"lat": lat, "lon": lon}
    enriched_users.append(doc)

write_bulk("03_users_oman_enriched.ndjson", "users-oman", enriched_users, id_field="user_id")

# ---------------------------------------------------------------------------
# 4. NEW: Performance metrics for the 25 monitored towers, hourly, 14-day window
# ---------------------------------------------------------------------------

tower_lookup = {t["tower_id"]: t for t in enriched_towers}

perf_docs = []
perf_id = 1
current = WINDOW_START
while current <= DATA_END:
    for city in MONITORED_CITIES:
        tower_id = MONITORED_TOWER_BY_CITY[city]
        t = tower_lookup[tower_id]

        base_signal = random.randint(-85, -70)
        cpu = random.randint(30, 70)
        mem = random.randint(35, 75)
        throughput = round(random.uniform(50, 300), 1)
        packet_loss = round(random.uniform(0, 2), 2)

        if tower_id == DEGRADE_TOWER and current >= DEGRADE_START:
            hours_in = (current - DEGRADE_START).total_seconds() / 3600
            factor = min(hours_in / 72, 1.0)
            base_signal -= int(20 * factor)
            packet_loss += 6 * factor
            throughput -= 120 * factor

        if tower_id == INCIDENT_TOWER and INCIDENT_START <= current <= INCIDENT_END:
            base_signal -= 15
            packet_loss += 8
            cpu = random.randint(85, 99)

        perf_docs.append({
            "metric_id": f"PERF-{perf_id:07d}",
            "timestamp": current.isoformat(),
            "tower_id": tower_id,
            "city": city,
            "governorate_name": t["governorate_name"],
            "cpu_usage_pct": max(5, min(100, cpu)),
            "memory_usage_pct": max(5, min(100, mem)),
            "signal_strength_dbm": max(-120, base_signal),
            "throughput_mbps": round(max(5.0, throughput), 1),
            "packet_loss_pct": round(max(0.0, packet_loss), 2),
        })
        perf_id += 1
    current += timedelta(hours=1)

write_bulk("04_performance_metrics_oman.ndjson", "perf-metrics-oman", perf_docs, id_field="metric_id")

# ---------------------------------------------------------------------------
# 5. NEW: Protocol signaling for the same monitored towers and window
# ---------------------------------------------------------------------------

signaling_docs = []
session_counter = 1
current = WINDOW_START
while current <= DATA_END:
    for city in MONITORED_CITIES:
        tower_id = MONITORED_TOWER_BY_CITY[city]
        n_sessions = random.randint(1, 3)
        for _ in range(n_sessions):
            session_id = f"SESS-{session_counter:07d}"
            ts_setup = current + timedelta(minutes=random.randint(0, 59), seconds=random.randint(0, 59))
            in_incident = (tower_id == INCIDENT_TOWER) and (INCIDENT_START <= ts_setup <= INCIDENT_END)

            signaling_docs.append({
                "session_id": session_id, "message_type": "session_setup",
                "tower_id": tower_id, "city": city, "timestamp": ts_setup.isoformat(),
                "response_time_ms": None, "cause_code": None, "cause_description": None,
            })

            no_response_chance = 0.35 if in_incident else 0.04
            if random.random() > no_response_chance:
                ts_response = ts_setup + timedelta(milliseconds=random.randint(80, 4000))
                response_time = int((ts_response - ts_setup).total_seconds() * 1000)
                signaling_docs.append({
                    "session_id": session_id, "message_type": "session_response",
                    "tower_id": tower_id, "city": city, "timestamp": ts_response.isoformat(),
                    "response_time_ms": response_time, "cause_code": None, "cause_description": None,
                })
                ts_release = ts_response + timedelta(seconds=random.randint(2, 600))
                if in_incident:
                    cause = random.choices(
                        [{"code": 34, "description": "No circuit/channel available"},
                         {"code": 16, "description": "Normal call clearing"}],
                        weights=[75, 25],
                    )[0]
                else:
                    cause = random.choices(CAUSE_CODES, weights=[70, 8, 6, 5, 4, 4, 3])[0]
                signaling_docs.append({
                    "session_id": session_id, "message_type": "session_release",
                    "tower_id": tower_id, "city": city, "timestamp": ts_release.isoformat(),
                    "response_time_ms": None, "cause_code": cause["code"], "cause_description": cause["description"],
                })
            else:
                ts_release = ts_setup + timedelta(seconds=random.randint(5, 30))
                signaling_docs.append({
                    "session_id": session_id, "message_type": "session_release",
                    "tower_id": tower_id, "city": city, "timestamp": ts_release.isoformat(),
                    "response_time_ms": None, "cause_code": 34, "cause_description": "No circuit/channel available",
                })
            session_counter += 1
    current += timedelta(hours=1)

write_bulk("05_protocol_signaling_oman.ndjson", "protocol-signaling-oman", signaling_docs)

# ---------------------------------------------------------------------------
# Summary
# ---------------------------------------------------------------------------
print("\n--- Summary ---")
print(f"Enriched calls: {len(enriched_calls)}")
print(f"Enriched towers: {len(enriched_towers)} ({len(MONITORED_TOWER_IDS)} monitored)")
print(f"Enriched users: {len(enriched_users)}")
print(f"Performance metrics: {len(perf_docs)}")
print(f"Protocol signaling: {len(signaling_docs)}")
print(f"\nIncident: city={INCIDENT_CITY}, tower={INCIDENT_TOWER}, window={INCIDENT_START} to {INCIDENT_END}")
print(f"Degradation: city={DEGRADE_CITY}, tower={DEGRADE_TOWER}, starting {DEGRADE_START}")
print(f"Monitored cities/towers: {MONITORED_TOWER_BY_CITY}")

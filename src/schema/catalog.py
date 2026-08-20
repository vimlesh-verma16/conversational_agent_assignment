"""Schema catalog digest for prompts (compact, enum-aware)."""

from __future__ import annotations

SCHEMA_DIGEST = """
TABLES AND COLUMNS
==================
farmer(id PK, name, district, state, registered_on DATE, is_active BOOL)
plot(id PK, farmer_id FK->farmer, area_hectares, soil_type, district, irrigation_type)
crop_cycle(id PK, plot_id FK->plot, crop, season, sown_date, harvest_date, expected_yield, actual_yield, status)
sensor_reading(id PK, plot_id FK->plot, reading_type, value, recorded_at TIMESTAMP)
advisory(id PK, plot_id FK->plot, issued_at TIMESTAMP, category, severity, acknowledged_at TIMESTAMP NULLABLE)
field_agent(id PK, name, district, joined_on DATE)
field_visit(id PK, plot_id FK->plot, agent_id FK->field_agent, visited_at TIMESTAMP, outcome, notes)

ENUMS / VALUES
==============
farmer.state: Karnataka | Maharashtra
farmer.district / plot.district examples: Belgaum, Dharwad, Mandya, Mysore, Bellary, Tumkur, Raichur, Hassan, Gulbarga, Bijapur, Sangli, Solapur
plot.soil_type: black cotton | laterite | alluvial | sandy loam | red loam
plot.irrigation_type: sprinkler | drip | borewell | rainfed | canal
crop_cycle.crop: sunflower | groundnut | wheat | chickpea | cotton | jowar | onion | sugarcane | paddy | maize
crop_cycle.season: kharif | rabi | summer
crop_cycle.status: H=harvested, P=in-progress, F=failed, A=abandoned
sensor_reading.reading_type: soil_moisture | temperature | rainfall | humidity
advisory.category: pest | weather | disease | harvest | nutrient | irrigation
advisory.severity: info | warning | urgent | critical
field_visit.outcome: completed | rescheduled | farmer_absent | partial | cancelled

CRITICAL RULES
==============
- For realized / actual yield use crop_cycle.actual_yield (not expected_yield). Exclude NULL actual_yield unless asked.
- For land/plot geography prefer plot.district over farmer.district.
- "Irrigated plots" means irrigation_type <> 'rainfed'.
- Only SELECT queries. Never invent tables or columns not listed above.
- Prefer aggregations with GROUP BY when asked to break down.
""".strip()


KNOWN_TABLES = {
    "farmer",
    "plot",
    "crop_cycle",
    "sensor_reading",
    "advisory",
    "field_agent",
    "field_visit",
}

KNOWN_COLUMNS = {
    "farmer": {"id", "name", "district", "state", "registered_on", "is_active"},
    "plot": {
        "id",
        "farmer_id",
        "area_hectares",
        "soil_type",
        "district",
        "irrigation_type",
    },
    "crop_cycle": {
        "id",
        "plot_id",
        "crop",
        "season",
        "sown_date",
        "harvest_date",
        "expected_yield",
        "actual_yield",
        "status",
    },
    "sensor_reading": {"id", "plot_id", "reading_type", "value", "recorded_at"},
    "advisory": {
        "id",
        "plot_id",
        "issued_at",
        "category",
        "severity",
        "acknowledged_at",
    },
    "field_agent": {"id", "name", "district", "joined_on"},
    "field_visit": {
        "id",
        "plot_id",
        "agent_id",
        "visited_at",
        "outcome",
        "notes",
    },
}


def get_schema_digest() -> str:
    return SCHEMA_DIGEST

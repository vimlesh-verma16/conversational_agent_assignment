-- Agricultural advisory schema (7 tables). Units/enums documented in COMMENT ON COLUMN.

CREATE TABLE farmer (
    id              INTEGER PRIMARY KEY,
    name            TEXT NOT NULL,
    district        TEXT NOT NULL,
    state           TEXT NOT NULL,
    registered_on   DATE NOT NULL,
    is_active       BOOLEAN NOT NULL DEFAULT TRUE
);
COMMENT ON COLUMN farmer.district IS 'District name, e.g. Belgaum, Dharwad, Mandya';
COMMENT ON COLUMN farmer.state IS 'State: Karnataka or Maharashtra';
COMMENT ON COLUMN farmer.is_active IS 'TRUE if farmer is currently active in the program';

CREATE TABLE plot (
    id                INTEGER PRIMARY KEY,
    farmer_id         INTEGER NOT NULL REFERENCES farmer(id),
    area_hectares     NUMERIC(10, 2) NOT NULL,
    soil_type         TEXT NOT NULL,
    district          TEXT NOT NULL,
    irrigation_type   TEXT NOT NULL
);
COMMENT ON COLUMN plot.district IS 'Plot district (prefer plot.district for land questions)';
COMMENT ON COLUMN plot.soil_type IS 'black cotton | laterite | alluvial | sandy loam | red loam';
COMMENT ON COLUMN plot.irrigation_type IS 'sprinkler | drip | borewell | rainfed | canal';
COMMENT ON COLUMN plot.area_hectares IS 'Plot area in hectares';

CREATE TABLE crop_cycle (
    id               INTEGER PRIMARY KEY,
    plot_id          INTEGER NOT NULL REFERENCES plot(id),
    crop             TEXT NOT NULL,
    season           TEXT NOT NULL,
    sown_date        DATE,
    harvest_date     DATE,
    expected_yield   NUMERIC(12, 2),
    actual_yield     NUMERIC(12, 2),
    status           CHAR(1) NOT NULL
);
COMMENT ON COLUMN crop_cycle.crop IS 'sunflower | groundnut | wheat | chickpea | cotton | jowar | onion | sugarcane | paddy | maize';
COMMENT ON COLUMN crop_cycle.season IS 'kharif | rabi | summer';
COMMENT ON COLUMN crop_cycle.expected_yield IS 'Expected yield numeric for the cycle';
COMMENT ON COLUMN crop_cycle.actual_yield IS 'Actual harvested yield; NULL if not harvested — use for realized yield, not expected_yield';
COMMENT ON COLUMN crop_cycle.status IS 'H=harvested, P=in-progress, F=failed, A=abandoned';

CREATE TABLE sensor_reading (
    id            BIGINT PRIMARY KEY,
    plot_id       INTEGER NOT NULL REFERENCES plot(id),
    reading_type  TEXT NOT NULL,
    value         NUMERIC(12, 4) NOT NULL,
    recorded_at   TIMESTAMP NOT NULL
);
COMMENT ON COLUMN sensor_reading.reading_type IS 'soil_moisture (%) | temperature (C) | rainfall (mm) | humidity (%)';
COMMENT ON COLUMN sensor_reading.value IS 'Numeric reading; unit from reading_type';

CREATE TABLE advisory (
    id                 INTEGER PRIMARY KEY,
    plot_id            INTEGER NOT NULL REFERENCES plot(id),
    issued_at          TIMESTAMP NOT NULL,
    category           TEXT NOT NULL,
    severity           TEXT NOT NULL,
    acknowledged_at    TIMESTAMP
);
COMMENT ON COLUMN advisory.category IS 'pest | weather | disease | harvest | nutrient | irrigation';
COMMENT ON COLUMN advisory.severity IS 'info | warning | urgent | critical';
COMMENT ON COLUMN advisory.acknowledged_at IS 'NULL if not yet acknowledged';

CREATE TABLE field_agent (
    id          INTEGER PRIMARY KEY,
    name        TEXT NOT NULL,
    district    TEXT NOT NULL,
    joined_on   DATE NOT NULL
);

CREATE TABLE field_visit (
    id          INTEGER PRIMARY KEY,
    plot_id     INTEGER NOT NULL REFERENCES plot(id),
    agent_id    INTEGER NOT NULL REFERENCES field_agent(id),
    visited_at  TIMESTAMP NOT NULL,
    outcome     TEXT NOT NULL,
    notes       TEXT
);
COMMENT ON COLUMN field_visit.outcome IS 'completed | rescheduled | farmer_absent | partial | cancelled';

CREATE INDEX idx_plot_farmer ON plot(farmer_id);
CREATE INDEX idx_plot_district ON plot(district);
CREATE INDEX idx_crop_plot ON crop_cycle(plot_id);
CREATE INDEX idx_crop_season ON crop_cycle(season);
CREATE INDEX idx_sensor_plot_time ON sensor_reading(plot_id, recorded_at);
CREATE INDEX idx_sensor_type_time ON sensor_reading(reading_type, recorded_at);
CREATE INDEX idx_advisory_plot ON advisory(plot_id);
CREATE INDEX idx_visit_plot ON field_visit(plot_id);
CREATE INDEX idx_visit_agent ON field_visit(agent_id);

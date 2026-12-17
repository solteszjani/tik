-- Neon PostgreSQL: normalized schema foundation (additive; legacy JSONB remains for compatibility)
CREATE TABLE IF NOT EXISTS brfk_tik_state (
 id SMALLINT PRIMARY KEY CHECK (id=1), data JSONB NOT NULL, updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE TABLE IF NOT EXISTS users (
 id TEXT PRIMARY KEY, full_name TEXT NOT NULL, rank TEXT NOT NULL, class_name TEXT NOT NULL CHECK(class_name IN ('I.','II.','III.','IV.')),
 password_hash TEXT NOT NULL, role TEXT NOT NULL DEFAULT 'ÜGYELETES', active BOOLEAN NOT NULL DEFAULT TRUE, created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(), updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE TABLE IF NOT EXISTS regions (id TEXT PRIMARY KEY, name TEXT UNIQUE NOT NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT NOW());
CREATE TABLE IF NOT EXISTS ranks (id BIGSERIAL PRIMARY KEY, name TEXT UNIQUE NOT NULL);
CREATE TABLE IF NOT EXISTS units (id TEXT PRIMARY KEY, region_id TEXT REFERENCES regions(id), callsign TEXT, code TEXT, status TEXT NOT NULL, owner_id TEXT REFERENCES users(id), since TIMESTAMPTZ NOT NULL DEFAULT NOW(), payload JSONB NOT NULL DEFAULT '{}', updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW());
CREATE INDEX IF NOT EXISTS units_region_status_idx ON units(region_id,status);
CREATE INDEX IF NOT EXISTS units_callsign_idx ON units(callsign);
CREATE TABLE IF NOT EXISTS unit_status_history (id BIGSERIAL PRIMARY KEY, unit_id TEXT NOT NULL REFERENCES units(id) ON DELETE CASCADE, status TEXT NOT NULL, changed_at TIMESTAMPTZ NOT NULL DEFAULT NOW(), actor_id TEXT REFERENCES users(id), actor_name TEXT, details TEXT);
CREATE INDEX IF NOT EXISTS unit_history_idx ON unit_status_history(unit_id,changed_at DESC);
CREATE TABLE IF NOT EXISTS notes (id TEXT PRIMARY KEY, unit_id TEXT REFERENCES units(id), owner_id TEXT REFERENCES users(id), content TEXT NOT NULL, priority TEXT NOT NULL DEFAULT 'normal', created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(), deleted_at TIMESTAMPTZ);
CREATE TABLE IF NOT EXISTS phonebook_folders (id TEXT PRIMARY KEY, name TEXT NOT NULL, parent_id TEXT REFERENCES phonebook_folders(id), moved_at TIMESTAMPTZ NOT NULL DEFAULT NOW());
CREATE TABLE IF NOT EXISTS phonebook_contacts (id TEXT PRIMARY KEY, folder_id TEXT REFERENCES phonebook_folders(id), full_name TEXT NOT NULL, phone TEXT NOT NULL, organization TEXT, category TEXT, favorite BOOLEAN NOT NULL DEFAULT FALSE, payload JSONB NOT NULL DEFAULT '{}');
CREATE INDEX IF NOT EXISTS phonebook_phone_idx ON phonebook_contacts(phone);
CREATE TABLE IF NOT EXISTS incidents (id TEXT PRIMARY KEY, incident_number TEXT UNIQUE NOT NULL, created_by TEXT REFERENCES users(id), status TEXT NOT NULL DEFAULT 'open', location TEXT, description TEXT, created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(), closed_at TIMESTAMPTZ);
CREATE TABLE IF NOT EXISTS incident_units (incident_id TEXT REFERENCES incidents(id) ON DELETE CASCADE, unit_id TEXT REFERENCES units(id), assigned_at TIMESTAMPTZ NOT NULL DEFAULT NOW(), PRIMARY KEY(incident_id,unit_id));
CREATE TABLE IF NOT EXISTS audit_logs (id BIGSERIAL PRIMARY KEY, actor_id TEXT REFERENCES users(id), actor_name TEXT, action TEXT NOT NULL, entity_type TEXT, entity_id TEXT, details JSONB NOT NULL DEFAULT '{}', created_at TIMESTAMPTZ NOT NULL DEFAULT NOW());
CREATE INDEX IF NOT EXISTS audit_logs_created_idx ON audit_logs(created_at DESC);
CREATE TABLE IF NOT EXISTS shift_handovers (id TEXT PRIMARY KEY, outgoing_user_id TEXT REFERENCES users(id), incoming_user_id TEXT REFERENCES users(id), summary TEXT, created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(), acknowledged_at TIMESTAMPTZ);

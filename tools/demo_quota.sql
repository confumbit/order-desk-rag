-- Run as the migration owner. Provision rag_demo_quota as a dedicated Aiven login first.
BEGIN;
CREATE SCHEMA IF NOT EXISTS demo_limits;
REVOKE ALL ON SCHEMA demo_limits FROM PUBLIC;
CREATE TABLE IF NOT EXISTS demo_limits.state (
    singleton boolean PRIMARY KEY CHECK (singleton),
    state jsonb NOT NULL CHECK (jsonb_typeof(state) = 'object')
);
INSERT INTO demo_limits.state (singleton, state) VALUES (true, '{}')
ON CONFLICT (singleton) DO NOTHING;
REVOKE ALL ON TABLE demo_limits.state FROM PUBLIC;
GRANT USAGE ON SCHEMA demo_limits TO rag_demo_quota;
GRANT SELECT, UPDATE ON demo_limits.state TO rag_demo_quota;
COMMIT;

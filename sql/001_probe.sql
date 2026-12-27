-- For a fresh isolated Supabase database. Run once with the SQL editor.
-- If PostGIS already exists, confirm its schema is "extensions".
CREATE SCHEMA IF NOT EXISTS extensions;
CREATE EXTENSION IF NOT EXISTS postgis WITH SCHEMA extensions;
SELECT extensions.postgis_version();
CREATE SCHEMA IF NOT EXISTS tomato;
REVOKE ALL ON SCHEMA tomato FROM PUBLIC;
CREATE TABLE IF NOT EXISTS tomato.probes (
    id uuid PRIMARY KEY,
    started_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    immediate_at timestamptz,
    delayed_at timestamptz
);
-- A separately provisioned app role needs USAGE on tomato and extensions,
-- and SELECT, INSERT, UPDATE on tomato.probes. Keep tomato out of the Data API.

BEGIN;
SET LOCAL search_path = tomato, extensions;
CREATE TABLE support_limits (
    customer_id uuid PRIMARY KEY REFERENCES actors,
    window_start timestamptz NOT NULL,
    requests integer NOT NULL
);
CREATE TABLE delay_reports (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    order_id uuid NOT NULL REFERENCES orders,
    code text NOT NULL,
    evidence jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
COMMIT;

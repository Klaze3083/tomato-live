BEGIN;
SET LOCAL search_path = tomato, extensions;
CREATE TABLE orders (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    customer_id uuid NOT NULL REFERENCES actors,
    restaurant_id uuid NOT NULL REFERENCES restaurants,
    idempotency_key text NOT NULL,
    request jsonb NOT NULL,
    destination geography(Point,4326) NOT NULL,
    total integer NOT NULL CHECK (total > 0),
    status text NOT NULL DEFAULT 'PLACED'
        CHECK (status IN ('PLACED','ACCEPTED','READY','PICKED_UP','DELIVERED','CANCELLED')),
    paid boolean NOT NULL DEFAULT false,
    refund_required boolean GENERATED ALWAYS AS (paid AND status='CANCELLED') STORED,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    ready_at timestamptz,
    UNIQUE (customer_id, idempotency_key)
);
CREATE TABLE payment_events (
    provider_event_id text PRIMARY KEY,
    order_id uuid UNIQUE NOT NULL REFERENCES orders,
    received_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE TABLE order_events (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    order_id uuid NOT NULL REFERENCES orders,
    kind text NOT NULL,
    status text NOT NULL,
    rider_id uuid REFERENCES actors,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX order_history ON order_events(order_id,id);
CREATE TABLE rider_locations (
    rider_id uuid PRIMARY KEY REFERENCES actors,
    position geography(Point,4326) NOT NULL,
    seen_at timestamptz NOT NULL DEFAULT clock_timestamp()
);
CREATE INDEX positions ON rider_locations USING gist(position);
CREATE TABLE offers (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    order_id uuid NOT NULL REFERENCES orders,
    rider_id uuid NOT NULL,
    slot_no smallint NOT NULL,
    state text NOT NULL DEFAULT 'PENDING'
        CHECK (state IN ('PENDING','ACCEPTED','EXPIRED','CANCELLED','DELIVERED')),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    expires_at timestamptz GENERATED ALWAYS AS
        ((created_at AT TIME ZONE 'UTC' + interval '30 seconds') AT TIME ZONE 'UTC') STORED,
    accepted_at timestamptz,
    released_at timestamptz,
    FOREIGN KEY (rider_id,slot_no) REFERENCES rider_slots,
    CHECK ((released_at IS NULL) = (state IN ('PENDING','ACCEPTED'))),
    CHECK (accepted_at IS NULL OR accepted_at < expires_at)
);
CREATE UNIQUE INDEX one_live_offer_per_slot ON offers(rider_id,slot_no)
    WHERE state IN ('PENDING','ACCEPTED');
CREATE UNIQUE INDEX one_live_offer_per_order ON offers(order_id)
    WHERE state IN ('PENDING','ACCEPTED');
CREATE INDEX offer_history ON offers(order_id,created_at);
CREATE TABLE outbox (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    order_id uuid NOT NULL REFERENCES orders,
    offer_id uuid REFERENCES offers,
    due_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    published_at timestamptz,
    processed_at timestamptz
);
CREATE INDEX unsent ON outbox(created_at) WHERE published_at IS NULL AND processed_at IS NULL;

CREATE INDEX ready_by_pickup ON tomato.orders(restaurant_id,ready_at,id) WHERE status='READY';
COMMIT;

BEGIN;
SET LOCAL search_path = tomato, extensions;
CREATE TABLE actors (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    role text NOT NULL CHECK (role IN ('customer','restaurant','rider','admin'))
);
CREATE TABLE restaurants (
    actor_id uuid PRIMARY KEY REFERENCES actors,
    pickup geography(Point,4326) NOT NULL
);
CREATE TABLE rider_slots (
    rider_id uuid REFERENCES actors,
    slot_no smallint CHECK (slot_no > 0),
    PRIMARY KEY (rider_id, slot_no)
);
COMMIT;

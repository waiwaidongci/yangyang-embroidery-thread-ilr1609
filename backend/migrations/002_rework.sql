-- 同框复绣配包执行：一个复绣框一个配包组，事件按确认先后串行裁决。
CREATE TABLE rework_groups (
    id uuid PRIMARY KEY,
    run_id uuid NOT NULL REFERENCES runs(id),
    motif text NOT NULL,
    frame text NOT NULL,
    status text NOT NULL DEFAULT 'dispatched'
        CHECK (status IN ('dispatched','verified','stopped')),
    workers integer NOT NULL CHECK (workers BETWEEN 1 AND 12),
    baseline_counts jsonb NOT NULL CHECK (jsonb_typeof(baseline_counts) = 'array'),
    center jsonb NOT NULL CHECK (jsonb_typeof(center) = 'array'),
    distance_before double precision NOT NULL,
    packs jsonb NOT NULL CHECK (jsonb_typeof(packs) = 'array'),
    revalidation jsonb,
    created_by uuid NOT NULL REFERENCES users(id),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (run_id, motif, frame)
);
CREATE TABLE rework_events (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    group_id uuid NOT NULL REFERENCES rework_groups(id),
    -- 组内单调确认序号，由同一行锁保证“按确认先后”。
    seq integer NOT NULL,
    action text NOT NULL CHECK (action IN ('dispatch','recount','open','receipt','return','revalidate')),
    actor_id uuid REFERENCES users(id),
    payload jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (group_id, seq)
);
CREATE INDEX rework_groups_run ON rework_groups (run_id, created_at DESC);
CREATE INDEX rework_events_group ON rework_events (group_id, seq);

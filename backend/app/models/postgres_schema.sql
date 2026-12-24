-- Morphix AI — PostgreSQL Production Schema (Mirror of SQLite Schema 30)
-- Status: Reference DDL prepared for future multi-worker public deployment.
-- NOT YET TESTED AGAINST A LIVE POSTGRESQL SERVER (psql/Docker unavailable on dev host).
--
-- Recommended least-privilege role split:
--   morphix_migrator : owns schema, runs migrations only during deployments.
--   morphix_app      : SELECT, INSERT, UPDATE, DELETE on application tables only;
--                      USAGE, SELECT on sequences; NO CREATE, NO SUPERUSER.
-- Enforce TLS (`sslmode=verify-full`), private subnet only, statement_timeout='10s'.

CREATE TABLE IF NOT EXISTS workspaces (
    owner TEXT PRIMARY KEY,
    created_at TIMESTAMPTZ NOT NULL,
    last_seen_at TIMESTAMPTZ NOT NULL,
    expires_at TIMESTAMPTZ NOT NULL,
    revoked_at TIMESTAMPTZ,
    csrf_token TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS workspaces_expiry ON workspaces (expires_at);

CREATE TABLE IF NOT EXISTS workspace_suspensions (
    owner TEXT PRIMARY KEY,
    suspended_at TIMESTAMPTZ NOT NULL,
    reason TEXT NOT NULL CHECK (char_length(reason) BETWEEN 3 AND 500)
);

CREATE TABLE IF NOT EXISTS workspace_retention (
    owner TEXT PRIMARY KEY,
    hours INTEGER NOT NULL CHECK (hours BETWEEN 1 AND 8760)
);

CREATE TABLE IF NOT EXISTS media (
    id UUID PRIMARY KEY,
    owner TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('video', 'reference')),
    mime TEXT NOT NULL,
    size BIGINT NOT NULL CHECK (size > 0),
    width INTEGER NOT NULL,
    height INTEGER NOT NULL,
    duration DOUBLE PRECISION,
    fps DOUBLE PRECISION,
    has_audio BOOLEAN NOT NULL,
    created_at TIMESTAMPTZ NOT NULL,
    expires_at TIMESTAMPTZ NOT NULL,
    UNIQUE (id, owner)
);
CREATE INDEX IF NOT EXISTS media_expiry ON media (expires_at);
CREATE INDEX IF NOT EXISTS media_owner_size ON media (owner, size);

CREATE TABLE IF NOT EXISTS reference_photographs (
    id UUID PRIMARY KEY REFERENCES media (id) ON DELETE CASCADE,
    created_at TIMESTAMPTZ NOT NULL
);

CREATE TABLE IF NOT EXISTS projects (
    id UUID PRIMARY KEY,
    owner TEXT NOT NULL,
    name TEXT NOT NULL,
    video_id UUID,
    start DOUBLE PRECISION NOT NULL DEFAULT 0,
    "end" DOUBLE PRECISION,
    created_at TIMESTAMPTZ NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL,
    FOREIGN KEY (video_id, owner) REFERENCES media (id, owner),
    UNIQUE (id, owner)
);
CREATE INDEX IF NOT EXISTS project_list ON projects (owner, updated_at DESC);

CREATE TABLE IF NOT EXISTS face_assignments (
    id UUID PRIMARY KEY,
    project_id UUID NOT NULL,
    owner TEXT NOT NULL,
    track_id TEXT NOT NULL,
    reference_id UUID NOT NULL REFERENCES reference_photographs (id) ON DELETE CASCADE,
    created_at TIMESTAMPTZ NOT NULL,
    FOREIGN KEY (project_id, owner) REFERENCES projects (id, owner) ON DELETE CASCADE,
    FOREIGN KEY (reference_id, owner) REFERENCES media (id, owner) ON DELETE CASCADE,
    UNIQUE (project_id, track_id)
);

CREATE TABLE IF NOT EXISTS transformation_configs (
    project_id UUID PRIMARY KEY REFERENCES projects (id) ON DELETE CASCADE,
    settings JSONB NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL
);

CREATE TABLE IF NOT EXISTS export_configs (
    project_id UUID PRIMARY KEY REFERENCES projects (id) ON DELETE CASCADE,
    settings JSONB NOT NULL CHECK ((settings->>'ai_generated_label')::boolean IS TRUE),
    updated_at TIMESTAMPTZ NOT NULL
);

CREATE TABLE IF NOT EXISTS consent_records (
    id UUID PRIMARY KEY,
    owner TEXT NOT NULL,
    media_id UUID,
    project_id UUID,
    accepted BOOLEAN NOT NULL CHECK (accepted IS TRUE),
    created_at TIMESTAMPTZ NOT NULL,
    CHECK ((media_id IS NULL) <> (project_id IS NULL)),
    FOREIGN KEY (media_id, owner) REFERENCES media (id, owner) ON DELETE CASCADE,
    FOREIGN KEY (project_id, owner) REFERENCES projects (id, owner) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS project_permissions ON consent_records (project_id, owner);
CREATE INDEX IF NOT EXISTS media_permissions ON consent_records (media_id, owner);

CREATE TABLE IF NOT EXISTS detection_jobs (
    id UUID PRIMARY KEY,
    owner TEXT NOT NULL,
    video_id UUID NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('queued','validating','detecting','tracking','completed','failed','cancelled')),
    frames_done INTEGER NOT NULL DEFAULT 0,
    frames_total INTEGER,
    sample_fps DOUBLE PRECISION,
    cancel_requested_at TIMESTAMPTZ,
    error_code TEXT,
    error_message TEXT,
    model_info JSONB,
    benchmark JSONB,
    scene_cuts JSONB,
    created_at TIMESTAMPTZ NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL,
    FOREIGN KEY (video_id, owner) REFERENCES media (id, owner) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS detection_owner ON detection_jobs (owner, created_at DESC);
CREATE INDEX IF NOT EXISTS detection_owner_state ON detection_jobs (owner, state);
CREATE INDEX IF NOT EXISTS detection_video ON detection_jobs (video_id, owner);

CREATE TABLE IF NOT EXISTS detection_details (
    detection_id UUID PRIMARY KEY REFERENCES detection_jobs (id) ON DELETE CASCADE,
    stage TEXT NOT NULL,
    source_time DOUBLE PRECISION,
    options JSONB NOT NULL,
    geometry JSONB NOT NULL DEFAULT '{}'::jsonb
);

CREATE TABLE IF NOT EXISTS detection_events (
    sequence BIGSERIAL PRIMARY KEY,
    detection_id UUID NOT NULL REFERENCES detection_jobs (id) ON DELETE CASCADE,
    state TEXT NOT NULL,
    frames_done INTEGER NOT NULL,
    frames_total INTEGER,
    message TEXT,
    created_at TIMESTAMPTZ NOT NULL
);
CREATE INDEX IF NOT EXISTS detection_events_page ON detection_events (detection_id, sequence);

CREATE TABLE IF NOT EXISTS detection_clocks (
    sequence BIGINT PRIMARY KEY REFERENCES detection_events (sequence) ON DELETE CASCADE,
    source_time DOUBLE PRECISION
);

CREATE TABLE IF NOT EXISTS face_tracks (
    id UUID PRIMARY KEY,
    detection_id UUID NOT NULL REFERENCES detection_jobs (id) ON DELETE CASCADE,
    owner TEXT NOT NULL,
    track_id TEXT NOT NULL,
    label TEXT NOT NULL,
    best_frame INTEGER NOT NULL,
    best_time DOUBLE PRECISION NOT NULL,
    confidence DOUBLE PRECISION NOT NULL,
    uncertainty_score DOUBLE PRECISION NOT NULL,
    appearance_count INTEGER NOT NULL,
    total_duration DOUBLE PRECISION NOT NULL,
    bbox JSONB NOT NULL,
    bbox_norm JSONB NOT NULL,
    landmarks JSONB,
    pose JSONB,
    segments JSONB NOT NULL,
    quality_flags JSONB NOT NULL,
    thumbnail_rel TEXT,
    created_at TIMESTAMPTZ NOT NULL,
    UNIQUE (detection_id, track_id)
);

CREATE TABLE IF NOT EXISTS face_track_frames (
    detection_id UUID NOT NULL REFERENCES detection_jobs (id) ON DELETE CASCADE,
    track_id TEXT NOT NULL,
    frame_index INTEGER NOT NULL,
    timestamp DOUBLE PRECISION NOT NULL,
    bbox JSONB NOT NULL,
    bbox_norm JSONB NOT NULL,
    keypoints_norm JSONB NOT NULL,
    confidence DOUBLE PRECISION NOT NULL,
    uncertain BOOLEAN NOT NULL DEFAULT FALSE,
    flags JSONB NOT NULL,
    PRIMARY KEY (detection_id, track_id, frame_index)
);
CREATE INDEX IF NOT EXISTS track_frames_by_time ON face_track_frames (detection_id, frame_index);

CREATE TABLE IF NOT EXISTS source_frames (
    detection_id UUID NOT NULL REFERENCES detection_jobs (id) ON DELETE CASCADE,
    frame_index INTEGER NOT NULL,
    pts BIGINT,
    source_index INTEGER NOT NULL,
    PRIMARY KEY (detection_id, frame_index)
);

CREATE TABLE IF NOT EXISTS reference_analyses (
    media_id UUID PRIMARY KEY,
    owner TEXT NOT NULL,
    valid BOOLEAN NOT NULL,
    face_count INTEGER NOT NULL,
    primary_face JSONB,
    faces JSONB NOT NULL,
    quality JSONB NOT NULL,
    issues JSONB NOT NULL,
    model_info JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL,
    FOREIGN KEY (media_id, owner) REFERENCES media (id, owner) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS reference_choices (
    media_id UUID NOT NULL REFERENCES reference_photographs (id) ON DELETE CASCADE,
    face_index INTEGER NOT NULL,
    analysis JSONB NOT NULL,
    PRIMARY KEY (media_id, face_index)
);

CREATE TABLE IF NOT EXISTS assignment_sources (
    assignment_id UUID PRIMARY KEY REFERENCES face_assignments (id) ON DELETE CASCADE,
    detection_id UUID NOT NULL REFERENCES detection_jobs (id) ON DELETE CASCADE,
    face_index INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS generation_jobs (
    id UUID PRIMARY KEY,
    owner TEXT NOT NULL,
    project_id UUID NOT NULL,
    video_id UUID NOT NULL,
    detection_id UUID NOT NULL,
    state TEXT NOT NULL CHECK (state IN (
        'queued','validating','loading_model','preparing_reference',
        'decoding','replacing_faces','blending','rendering','validating_output',
        'completed','failed','cancelled'
    )),
    assignments_json JSONB NOT NULL,
    settings_json JSONB NOT NULL,
    start_sec DOUBLE PRECISION NOT NULL DEFAULT 0,
    end_sec DOUBLE PRECISION,
    preserve_audio BOOLEAN NOT NULL DEFAULT TRUE,
    requested_device TEXT NOT NULL DEFAULT 'auto',
    active_device TEXT,
    execution_provider TEXT,
    frames_done INTEGER NOT NULL DEFAULT 0,
    frames_total INTEGER,
    replaced_frames INTEGER NOT NULL DEFAULT 0,
    skipped_frames INTEGER NOT NULL DEFAULT 0,
    uncertain_frames INTEGER NOT NULL DEFAULT 0,
    fps DOUBLE PRECISION,
    elapsed_ms DOUBLE PRECISION,
    eta_seconds DOUBLE PRECISION,
    audio_preserved BOOLEAN,
    audio_note TEXT,
    output_media_id UUID,
    output_rel TEXT,
    cancel_requested_at TIMESTAMPTZ,
    error_code TEXT,
    error_message TEXT,
    benchmark JSONB,
    created_at TIMESTAMPTZ NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL,
    FOREIGN KEY (project_id, owner) REFERENCES projects (id, owner) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS generation_owner ON generation_jobs (owner, created_at DESC);
CREATE INDEX IF NOT EXISTS generation_owner_state ON generation_jobs (owner, state);
CREATE INDEX IF NOT EXISTS generation_project ON generation_jobs (project_id, created_at DESC);
CREATE INDEX IF NOT EXISTS generation_queue_claim ON generation_jobs (created_at ASC) WHERE state = 'queued';

CREATE TABLE IF NOT EXISTS generation_inputs (
    job_id UUID PRIMARY KEY REFERENCES generation_jobs (id) ON DELETE CASCADE,
    settings JSONB NOT NULL
);

CREATE TABLE IF NOT EXISTS generation_events (
    sequence BIGSERIAL PRIMARY KEY,
    job_id UUID NOT NULL REFERENCES generation_jobs (id) ON DELETE CASCADE,
    state TEXT NOT NULL,
    frames_done INTEGER NOT NULL,
    frames_total INTEGER,
    message TEXT,
    created_at TIMESTAMPTZ NOT NULL
);
CREATE INDEX IF NOT EXISTS generation_event_lookup ON generation_events (job_id, sequence);

CREATE TABLE IF NOT EXISTS generation_grants (
    job_id UUID PRIMARY KEY REFERENCES generation_jobs (id) ON DELETE CASCADE,
    grant_id UUID REFERENCES consent_records (id) ON DELETE SET NULL,
    attested_at TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS exports (
    id UUID PRIMARY KEY,
    owner TEXT NOT NULL,
    job_id UUID NOT NULL REFERENCES generation_jobs (id) ON DELETE CASCADE,
    project_name TEXT NOT NULL,
    options JSONB NOT NULL,
    details JSONB NOT NULL,
    state TEXT NOT NULL,
    frames_done INTEGER NOT NULL DEFAULT 0,
    elapsed_ms DOUBLE PRECISION NOT NULL DEFAULT 0,
    error TEXT,
    cancel BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL,
    expires_at TIMESTAMPTZ NOT NULL
);
CREATE INDEX IF NOT EXISTS exports_history ON exports (owner, created_at DESC);
CREATE INDEX IF NOT EXISTS exports_owner_state ON exports (owner, state);
CREATE INDEX IF NOT EXISTS exports_job ON exports (job_id);

CREATE TABLE IF NOT EXISTS export_events (
    sequence BIGSERIAL PRIMARY KEY,
    export_id UUID NOT NULL REFERENCES exports (id) ON DELETE CASCADE,
    state TEXT NOT NULL,
    frames_done INTEGER NOT NULL,
    created_at TIMESTAMPTZ NOT NULL
);
CREATE INDEX IF NOT EXISTS export_events_page ON export_events (export_id, sequence);

CREATE TABLE IF NOT EXISTS export_grants (
    export_id UUID PRIMARY KEY REFERENCES exports (id) ON DELETE CASCADE,
    attested_at TIMESTAMPTZ NOT NULL
);

CREATE TABLE IF NOT EXISTS worker_leases (
    job_kind TEXT NOT NULL CHECK (job_kind IN ('detection', 'generation', 'export')),
    job_id TEXT NOT NULL,
    worker_id TEXT NOT NULL,
    leased_at TIMESTAMPTZ NOT NULL,
    heartbeat_at TIMESTAMPTZ NOT NULL,
    expires_at TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (job_kind, job_id)
);
CREATE INDEX IF NOT EXISTS worker_leases_expiry ON worker_leases (expires_at);

CREATE TABLE IF NOT EXISTS worker_lease_fences (
    job_kind TEXT NOT NULL CHECK (job_kind IN ('detection', 'generation', 'export')),
    job_id TEXT NOT NULL,
    fence_token BIGINT NOT NULL DEFAULT 1 CHECK (fence_token >= 1),
    updated_at TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (job_kind, job_id)
);

CREATE TABLE IF NOT EXISTS published_outputs (
    job_kind TEXT NOT NULL CHECK (job_kind IN ('detection', 'generation', 'export')),
    job_id TEXT NOT NULL,
    owner TEXT NOT NULL,
    fence_token BIGINT NOT NULL CHECK (fence_token >= 1),
    storage_key TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    state TEXT NOT NULL CHECK (state IN ('staged', 'published', 'aborted')),
    updated_at TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (job_kind, job_id)
);
CREATE INDEX IF NOT EXISTS published_outputs_state ON published_outputs (state, updated_at);

CREATE TABLE IF NOT EXISTS abuse_reports (
    id UUID PRIMARY KEY,
    owner TEXT,
    category TEXT NOT NULL CHECK (category IN ('nonconsensual','impersonation','harassment','fraud','illegal','other')),
    resource_kind TEXT CHECK (resource_kind IS NULL OR resource_kind IN ('project','media','generation','export','general')),
    resource_id UUID,
    summary TEXT NOT NULL CHECK (char_length(summary) BETWEEN 10 AND 2000),
    status TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open','reviewed','closed')),
    created_at TIMESTAMPTZ NOT NULL
);
CREATE INDEX IF NOT EXISTS abuse_reports_status ON abuse_reports (status, created_at DESC);

CREATE TABLE IF NOT EXISTS abuse_report_actions (
    id UUID PRIMARY KEY,
    report_id UUID NOT NULL REFERENCES abuse_reports (id) ON DELETE CASCADE,
    action TEXT NOT NULL CHECK (action IN ('reviewed','closed','workspace_suspended','workspace_revoked','note')),
    notes TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL
);
CREATE INDEX IF NOT EXISTS abuse_actions_report ON abuse_report_actions (report_id, created_at DESC);

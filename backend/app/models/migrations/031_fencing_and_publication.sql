-- Schema 31: monotonic worker fencing tokens and recoverable staged output publication.

CREATE TABLE IF NOT EXISTS worker_lease_fences(
 job_kind TEXT NOT NULL CHECK(job_kind IN ('detection','generation','export')),
 job_id TEXT NOT NULL,
 fence_token INTEGER NOT NULL DEFAULT 1 CHECK(fence_token >= 1),
 updated_at TEXT NOT NULL,
 PRIMARY KEY(job_kind, job_id)
);

CREATE TABLE IF NOT EXISTS published_outputs(
 job_kind TEXT NOT NULL CHECK(job_kind IN ('detection','generation','export')),
 job_id TEXT NOT NULL,
 owner TEXT NOT NULL,
 fence_token INTEGER NOT NULL CHECK(fence_token >= 1),
 storage_key TEXT NOT NULL,
 sha256 TEXT NOT NULL,
 state TEXT NOT NULL CHECK(state IN ('staged','published','aborted')),
 updated_at TEXT NOT NULL,
 PRIMARY KEY(job_kind, job_id)
);
CREATE INDEX IF NOT EXISTS published_outputs_state ON published_outputs(state, updated_at);

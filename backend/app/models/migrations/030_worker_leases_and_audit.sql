-- Schema 30: durable worker leases, operator workspace suspensions, and abuse triage audit trail.

CREATE TABLE IF NOT EXISTS worker_leases(
 job_kind TEXT NOT NULL CHECK(job_kind IN ('detection','generation','export')),
 job_id TEXT NOT NULL,
 worker_id TEXT NOT NULL,
 leased_at TEXT NOT NULL,
 heartbeat_at TEXT NOT NULL,
 expires_at TEXT NOT NULL,
 PRIMARY KEY(job_kind, job_id)
);
CREATE INDEX IF NOT EXISTS worker_leases_expiry ON worker_leases(expires_at);

CREATE TABLE IF NOT EXISTS workspace_suspensions(
 owner TEXT PRIMARY KEY,
 suspended_at TEXT NOT NULL,
 reason TEXT NOT NULL CHECK(length(reason) BETWEEN 3 AND 500)
);

CREATE TABLE IF NOT EXISTS abuse_report_actions(
 id TEXT PRIMARY KEY,
 report_id TEXT NOT NULL REFERENCES abuse_reports(id) ON DELETE CASCADE,
 action TEXT NOT NULL CHECK(action IN ('reviewed','closed','workspace_suspended','workspace_revoked','note')),
 notes TEXT NOT NULL DEFAULT '',
 created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS abuse_actions_report ON abuse_report_actions(report_id, created_at);

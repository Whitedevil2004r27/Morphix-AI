-- Schema 29: anonymous workspace registry, abuse reporting, and quota/ownership indexes.

CREATE TABLE IF NOT EXISTS workspaces(
 owner TEXT PRIMARY KEY,
 created_at TEXT NOT NULL,
 last_seen_at TEXT NOT NULL,
 expires_at TEXT NOT NULL,
 revoked_at TEXT,
 csrf_token TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS workspaces_expiry ON workspaces(expires_at);

CREATE TABLE IF NOT EXISTS abuse_reports(
 id TEXT PRIMARY KEY,
 owner TEXT,
 category TEXT NOT NULL CHECK(category IN ('nonconsensual','impersonation','harassment','fraud','illegal','other')),
 resource_kind TEXT CHECK(resource_kind IS NULL OR resource_kind IN ('project','media','generation','export','general')),
 resource_id TEXT,
 summary TEXT NOT NULL CHECK(length(summary) BETWEEN 10 AND 2000),
 status TEXT NOT NULL DEFAULT 'open' CHECK(status IN ('open','reviewed','closed')),
 created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS abuse_reports_status ON abuse_reports(status,created_at);

CREATE INDEX IF NOT EXISTS media_owner_size ON media(owner,size);
CREATE INDEX IF NOT EXISTS projects_owner ON projects(owner);
CREATE INDEX IF NOT EXISTS generation_owner_state ON generation_jobs(owner,state);
CREATE INDEX IF NOT EXISTS detection_owner_state ON detection_jobs(owner,state);
CREATE INDEX IF NOT EXISTS exports_owner_state ON exports(owner,state);

PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS media(
 id TEXT PRIMARY KEY, owner TEXT NOT NULL, kind TEXT NOT NULL CHECK(kind IN ('video','reference')),
 mime TEXT NOT NULL, size INTEGER NOT NULL CHECK(size>0), width INTEGER NOT NULL, height INTEGER NOT NULL,
 duration REAL, fps REAL, has_audio INTEGER NOT NULL, created_at TEXT NOT NULL, expires_at TEXT NOT NULL,
 UNIQUE(id,owner)
);
CREATE INDEX IF NOT EXISTS expiry ON media(expires_at);
CREATE TABLE IF NOT EXISTS reference_photographs(
 id TEXT PRIMARY KEY REFERENCES media(id) ON DELETE CASCADE, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS projects(
 id TEXT PRIMARY KEY, owner TEXT NOT NULL, name TEXT NOT NULL,
 video_id TEXT, start REAL NOT NULL DEFAULT 0, end REAL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
 FOREIGN KEY(video_id,owner) REFERENCES media(id,owner), UNIQUE(id,owner)
);
CREATE INDEX IF NOT EXISTS project_list ON projects(owner,updated_at);
CREATE TABLE IF NOT EXISTS face_assignments(
 id TEXT PRIMARY KEY, project_id TEXT NOT NULL, owner TEXT NOT NULL, track_id TEXT NOT NULL,
 reference_id TEXT NOT NULL REFERENCES reference_photographs(id) ON DELETE CASCADE,created_at TEXT NOT NULL,
 FOREIGN KEY(project_id,owner) REFERENCES projects(id,owner) ON DELETE CASCADE,
 FOREIGN KEY(reference_id,owner) REFERENCES media(id,owner) ON DELETE CASCADE, UNIQUE(project_id,track_id)
);
CREATE TABLE IF NOT EXISTS transformation_configs(
 project_id TEXT PRIMARY KEY REFERENCES projects(id) ON DELETE CASCADE, settings TEXT NOT NULL CHECK(json_valid(settings)), updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS export_configs(
 project_id TEXT PRIMARY KEY REFERENCES projects(id) ON DELETE CASCADE, settings TEXT NOT NULL CHECK(json_valid(settings) AND json_extract(settings,'$.ai_generated_label') IS 1), updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS consent_records(
 id TEXT PRIMARY KEY, owner TEXT NOT NULL, media_id TEXT, project_id TEXT, accepted INTEGER NOT NULL CHECK(accepted=1),
 created_at TEXT NOT NULL, CHECK((media_id IS NULL) != (project_id IS NULL)),
 FOREIGN KEY(media_id,owner) REFERENCES media(id,owner) ON DELETE CASCADE,
 FOREIGN KEY(project_id,owner) REFERENCES projects(id,owner) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS jobs(
 id TEXT PRIMARY KEY, project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
 state TEXT NOT NULL CHECK(state IN ('queued','validating','detecting','tracking','processing','rendering','completed','failed','cancelled')),
 frames_done INTEGER NOT NULL DEFAULT 0, frames_total INTEGER, cancel_requested_at TEXT, error_code TEXT,
 created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
 CHECK(frames_done>=0 AND (frames_total IS NULL OR (frames_total>0 AND frames_done<=frames_total)))
);
CREATE TABLE IF NOT EXISTS job_events(
 sequence INTEGER PRIMARY KEY AUTOINCREMENT, job_id TEXT NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
 state TEXT NOT NULL, frames_done INTEGER NOT NULL, frames_total INTEGER, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS detection_jobs(
 id TEXT PRIMARY KEY, owner TEXT NOT NULL, video_id TEXT NOT NULL,
 state TEXT NOT NULL CHECK(state IN ('queued','validating','detecting','tracking','completed','failed','cancelled')),
 frames_done INTEGER NOT NULL DEFAULT 0, frames_total INTEGER, sample_fps REAL,
 cancel_requested_at TEXT, error_code TEXT, error_message TEXT,
 model_info TEXT, benchmark TEXT, scene_cuts TEXT,
 created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
 FOREIGN KEY(video_id,owner) REFERENCES media(id,owner) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS detection_owner ON detection_jobs(owner,created_at);
CREATE TABLE IF NOT EXISTS detection_events(
 sequence INTEGER PRIMARY KEY AUTOINCREMENT,
 detection_id TEXT NOT NULL REFERENCES detection_jobs(id) ON DELETE CASCADE,
 state TEXT NOT NULL, frames_done INTEGER NOT NULL, frames_total INTEGER,
 message TEXT, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS face_tracks(
 id TEXT PRIMARY KEY, detection_id TEXT NOT NULL REFERENCES detection_jobs(id) ON DELETE CASCADE,
 owner TEXT NOT NULL, track_id TEXT NOT NULL, label TEXT NOT NULL,
 best_frame INTEGER NOT NULL, best_time REAL NOT NULL,
 confidence REAL NOT NULL, uncertainty_score REAL NOT NULL,
 appearance_count INTEGER NOT NULL, total_duration REAL NOT NULL,
 bbox TEXT NOT NULL, bbox_norm TEXT NOT NULL, landmarks TEXT, pose TEXT,
 segments TEXT NOT NULL, quality_flags TEXT NOT NULL, thumbnail_rel TEXT,
 created_at TEXT NOT NULL, UNIQUE(detection_id,track_id)
);
CREATE TABLE IF NOT EXISTS face_track_frames(
 detection_id TEXT NOT NULL REFERENCES detection_jobs(id) ON DELETE CASCADE,
 track_id TEXT NOT NULL, frame_index INTEGER NOT NULL, timestamp REAL NOT NULL,
 bbox TEXT NOT NULL, bbox_norm TEXT NOT NULL, keypoints_norm TEXT NOT NULL,
 confidence REAL NOT NULL, uncertain INTEGER NOT NULL DEFAULT 0, flags TEXT NOT NULL,
 PRIMARY KEY(detection_id,track_id,frame_index)
);
CREATE INDEX IF NOT EXISTS track_frames_by_time ON face_track_frames(detection_id,frame_index);
CREATE TABLE IF NOT EXISTS reference_analyses(
 media_id TEXT PRIMARY KEY, owner TEXT NOT NULL,
 valid INTEGER NOT NULL, face_count INTEGER NOT NULL,
 primary_face TEXT, faces TEXT NOT NULL, quality TEXT NOT NULL,
 issues TEXT NOT NULL, model_info TEXT NOT NULL, created_at TEXT NOT NULL,
 FOREIGN KEY(media_id,owner) REFERENCES media(id,owner) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS generation_jobs(
 id TEXT PRIMARY KEY, owner TEXT NOT NULL, project_id TEXT NOT NULL,
 video_id TEXT NOT NULL, detection_id TEXT NOT NULL,
 state TEXT NOT NULL CHECK(state IN (
  'queued','validating','loading_model','preparing_reference',
  'decoding','replacing_faces','blending','rendering','validating_output',
  'completed','failed','cancelled'
 )),
 assignments_json TEXT NOT NULL, settings_json TEXT NOT NULL,
 start_sec REAL NOT NULL DEFAULT 0, end_sec REAL, preserve_audio INTEGER NOT NULL DEFAULT 1,
 requested_device TEXT NOT NULL DEFAULT 'auto', active_device TEXT, execution_provider TEXT,
 frames_done INTEGER NOT NULL DEFAULT 0, frames_total INTEGER,
 replaced_frames INTEGER NOT NULL DEFAULT 0, skipped_frames INTEGER NOT NULL DEFAULT 0,
 uncertain_frames INTEGER NOT NULL DEFAULT 0,
 fps REAL, elapsed_ms REAL, eta_seconds REAL,
 audio_preserved INTEGER, audio_note TEXT,
 output_media_id TEXT, output_rel TEXT,
 cancel_requested_at TEXT, error_code TEXT, error_message TEXT,
 benchmark TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
 FOREIGN KEY(project_id,owner) REFERENCES projects(id,owner) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS generation_owner ON generation_jobs(owner,created_at);
CREATE TABLE IF NOT EXISTS generation_events(
 sequence INTEGER PRIMARY KEY AUTOINCREMENT,
 job_id TEXT NOT NULL REFERENCES generation_jobs(id) ON DELETE CASCADE,
 state TEXT NOT NULL, frames_done INTEGER NOT NULL, frames_total INTEGER,
 message TEXT, created_at TEXT NOT NULL
);




-- Additive Phase 2.2 migration. The legacy state column retains its original CHECK.
CREATE TABLE IF NOT EXISTS detection_details(
 detection_id TEXT PRIMARY KEY REFERENCES detection_jobs(id) ON DELETE CASCADE,
 stage TEXT NOT NULL, source_time REAL, options TEXT NOT NULL, geometry TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS detection_clocks(
 sequence INTEGER PRIMARY KEY REFERENCES detection_events(sequence) ON DELETE CASCADE,
 source_time REAL
);
CREATE TABLE IF NOT EXISTS reference_choices(
 media_id TEXT NOT NULL REFERENCES reference_photographs(id) ON DELETE CASCADE,
 face_index INTEGER NOT NULL, analysis TEXT NOT NULL, PRIMARY KEY(media_id,face_index)
);
CREATE TABLE IF NOT EXISTS assignment_sources(
 assignment_id TEXT PRIMARY KEY REFERENCES face_assignments(id) ON DELETE CASCADE,
 detection_id TEXT NOT NULL REFERENCES detection_jobs(id) ON DELETE CASCADE,
 face_index INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS detection_events_page ON detection_events(detection_id,sequence);
CREATE TABLE IF NOT EXISTS source_frames(
 detection_id TEXT NOT NULL REFERENCES detection_jobs(id) ON DELETE CASCADE,frame_index INTEGER NOT NULL,
 pts INTEGER,source_index INTEGER NOT NULL,PRIMARY KEY(detection_id,frame_index)
);

CREATE TABLE IF NOT EXISTS exports(
 id TEXT PRIMARY KEY, owner TEXT NOT NULL, job_id TEXT NOT NULL REFERENCES generation_jobs(id) ON DELETE CASCADE,
 project_name TEXT NOT NULL, options TEXT NOT NULL, details TEXT NOT NULL,
 state TEXT NOT NULL, frames_done INTEGER NOT NULL DEFAULT 0,
 elapsed_ms REAL NOT NULL DEFAULT 0, error TEXT, cancel INTEGER NOT NULL DEFAULT 0,
 created_at TEXT NOT NULL, updated_at TEXT NOT NULL, expires_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS exports_history ON exports(owner,created_at);
CREATE INDEX IF NOT EXISTS exports_job ON exports(job_id);
CREATE TABLE IF NOT EXISTS export_events(
 sequence INTEGER PRIMARY KEY AUTOINCREMENT, export_id TEXT NOT NULL REFERENCES exports(id) ON DELETE CASCADE,
 state TEXT NOT NULL, frames_done INTEGER NOT NULL, created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS export_events_page ON export_events(export_id,sequence);

CREATE TABLE IF NOT EXISTS workspace_retention(owner TEXT PRIMARY KEY,hours INTEGER NOT NULL CHECK(hours BETWEEN 1 AND 8760));

-- Keep requested job overrides separate from the project state at submission.
CREATE TABLE IF NOT EXISTS generation_inputs(
 job_id TEXT PRIMARY KEY REFERENCES generation_jobs(id) ON DELETE CASCADE,
 settings TEXT NOT NULL CHECK(json_valid(settings))
);
CREATE INDEX IF NOT EXISTS generation_event_lookup ON generation_events(job_id,sequence);
CREATE INDEX IF NOT EXISTS detection_event_lookup ON detection_events(detection_id,sequence);

CREATE INDEX IF NOT EXISTS project_permissions ON consent_records(project_id,owner);
CREATE INDEX IF NOT EXISTS media_permissions ON consent_records(media_id,owner);
CREATE INDEX IF NOT EXISTS generation_project ON generation_jobs(project_id,created_at);
CREATE INDEX IF NOT EXISTS detection_video ON detection_jobs(video_id,owner);
-- A revoked grant cannot be restored by changing the project back.
CREATE TABLE IF NOT EXISTS generation_grants(
 job_id TEXT PRIMARY KEY REFERENCES generation_jobs(id) ON DELETE CASCADE,
 grant_id TEXT REFERENCES consent_records(id) ON DELETE SET NULL,
 attested_at TEXT
);
-- Preserve existing projects without inventing fresh attestations during upgrade.
INSERT OR IGNORE INTO generation_grants(job_id,grant_id,attested_at)
 SELECT j.id,(SELECT id FROM consent_records WHERE project_id=j.project_id AND owner=j.owner ORDER BY created_at DESC LIMIT 1),NULL
 FROM generation_jobs j;
CREATE TABLE IF NOT EXISTS export_grants(
 export_id TEXT PRIMARY KEY REFERENCES exports(id) ON DELETE CASCADE,
 attested_at TEXT NOT NULL
);

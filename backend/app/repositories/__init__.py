"""Database repository abstractions separating SQL persistence from business logic.

All queries use explicit parameterized statements and preserve full SQLite
Schema 30 compatibility while isolating SQL dialects for future PostgreSQL
adoption (see `backend/app/models/postgres_schema.sql`).
"""

from .job_repo import JobRepository
from .media_repo import MediaRepository
from .project_repo import ProjectRepository
from .workspace_repo import WorkspaceRepository

__all__ = [
    "JobRepository",
    "MediaRepository",
    "ProjectRepository",
    "WorkspaceRepository",
]

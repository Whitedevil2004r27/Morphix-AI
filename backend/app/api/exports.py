from uuid import UUID

from fastapi import APIRouter, Depends

from ..schemas.contracts import ExportRequest
from ..services.job_service import unavailable
from ..utils.access import consent, workspace

router = APIRouter(
    prefix="/exports", tags=["Future exports"], dependencies=[Depends(workspace)]
)


@router.post("", status_code=501)
def submit(body: ExportRequest):
    consent(body.consent)
    unavailable()


@router.get("/{id}", status_code=501)
def status(id: UUID):
    unavailable()

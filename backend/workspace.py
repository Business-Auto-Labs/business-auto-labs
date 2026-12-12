"""Shared workspace lookup, kept separate so auth dependencies can be reused safely."""
from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from models import Organization


WORKSPACE_SLUG = "business-automation-labs-workspace"


def _workspace(db: Session) -> Organization:
    organization = db.scalar(select(Organization).where(Organization.slug == WORKSPACE_SLUG))
    if organization is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Configuration catalog is not initialized. Run the database migrations.",
        )
    return organization

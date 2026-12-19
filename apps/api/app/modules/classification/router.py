"""The review queue route. HTTP only: the rules live in `classification/review.py`."""

from http import HTTPStatus
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Response

from app.core.deps import current_staff
from app.core.errors import Problem
from app.modules.auth.sessions import StaffContext
from app.modules.classification import review
from app.modules.classification.schemas import ReviewQueueQuery
from app.modules.requests.schemas import ReviewQueuePage

_ERRORS: dict[int | str, dict[str, Any]] = {
    HTTPStatus.UNAUTHORIZED.value: {"model": Problem, "description": "Not signed in"},
    HTTPStatus.FORBIDDEN.value: {"model": Problem, "description": "Not allowed"},
}

review_router = APIRouter(prefix="/review-queue", tags=["uploads"], responses=_ERRORS)

Staff = Annotated[StaffContext, Depends(current_staff)]


@review_router.get("")
def get_review_queue(
    query: Annotated[ReviewQueueQuery, Query()], staff: Staff, response: Response
) -> ReviewQueuePage:
    """Items waiting for review in open requests: those with a file that looks wrong or cannot be
    read first, then the longest waiting."""
    response.headers["Cache-Control"] = "no-store"  # client names
    return review.list_queue(staff, query)

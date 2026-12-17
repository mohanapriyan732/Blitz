"""Identity: the caller's own profile."""

from fastapi import APIRouter, Depends

from app.contracts import MeResponse
from app.deps import CurrentUser, DatabaseDep
from app.errors import not_found
from app.rate_limit import enforce_rate_limit
from app.repositories import profiles

router = APIRouter(prefix="/v1", tags=["identity"], dependencies=[Depends(enforce_rate_limit)])


@router.get("/me", response_model=MeResponse)
async def get_me(user: CurrentUser, db: DatabaseDep) -> MeResponse:
    """Identity comes from the verified JWT; the profile is read by that id."""
    async with db.connection() as conn:
        profile = await profiles.get_by_user_id(conn, user.id)
    if profile is None:
        raise not_found("Profile")
    return MeResponse(
        user_id=user.id,
        email=user.email,
        role=user.role,
        profile=profile,
    )

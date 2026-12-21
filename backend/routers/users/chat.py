"""The chat history, and the flags an athlete sets on a wrong reply."""

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Path, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

import auth
import crud
import models
import schemas
from config import settings
from database import get_db
from services import coach_chat
from services.dates import request_timezone

router = APIRouter(prefix="/users/me", tags=["users"])


@router.get("/chat", response_model=schemas.ChatHistoryResponse)
async def get_chat(
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: models.User = Depends(auth.get_current_user),
) -> schemas.ChatHistoryResponse:
    messages = await crud.get_chat_messages(db, current_user.id)
    return schemas.ChatHistoryResponse(
        messages=[
            schemas.ChatMessageSchema.model_validate(m, from_attributes=True)
            for m in messages
        ]
    )


@router.post("/chat", response_model=schemas.ChatMessageSchema)
async def add_chat_message(
    body: schemas.ChatMessageRequest,
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: models.User = Depends(auth.get_current_user),
) -> schemas.ChatMessageSchema:
    message = await crud.create_chat_message(
        db,
        current_user.id,
        role=body.role,
        content=body.content,
        timestamp=body.timestamp,
        plan_update_count=body.plan_update_count,
    )
    return schemas.ChatMessageSchema.model_validate(message, from_attributes=True)


@router.post(
    "/chat/{message_id}/offers/{kind}/resolve", response_model=schemas.ChatOffersSchema
)
async def resolve_chat_offer(
    kind: schemas.OfferKind,
    body: schemas.OfferResolveRequest,
    message_id: str = Path(max_length=36),
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: models.User = Depends(auth.get_current_user),
) -> schemas.ChatOffersSchema:
    """The athlete accepted or dismissed an offer under a reply, so a reload
    does not offer it again (ai-trainer-ops#338 T1). The first answer stands.

    An offered plan change is accepted only by entering it, through its own
    route (ai-trainer-ops#391 C8): marked accepted here, it would read as
    entered when nothing was."""
    if kind == coach_chat.PROPOSAL and body.outcome == "accepted":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Add an offered plan change with its own request",
        )
    offers = await crud.resolve_chat_offer(
        db, current_user.id, message_id, kind, body.outcome
    )
    if offers is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="No such offer"
        )
    await db.commit()
    return schemas.ChatOffersSchema.model_validate(offers)


@router.post(
    "/chat/{message_id}/plan-proposal", response_model=schemas.PlanProposalApplied
)
async def apply_plan_proposal(
    request: Request,
    message_id: str = Path(max_length=36),
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: models.User = Depends(auth.get_current_user),
) -> schemas.PlanProposalApplied:
    """The athlete tapped "Add to plan" under a change the coach only offered
    (ai-trainer-ops#391 C8). The change is checked again and entered through
    the plan pipeline, so constraints and health holds apply. A 409 means it
    no longer changes anything, or was dismissed: nothing was entered."""
    try:
        applied = await coach_chat.apply_plan_proposal(
            db,
            current_user,
            message_id,
            timezone_name=request_timezone(request),
        )
    except coach_chat.ProposalNotFound as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="No such offer"
        ) from exc
    except coach_chat.ProposalGone as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This change no longer fits your plan. Nothing was changed.",
        ) from exc
    await db.commit()
    return schemas.PlanProposalApplied(
        plan=applied.plan,
        offers=schemas.ChatOffersSchema.model_validate(applied.offers),
        plan_update_count=applied.plan_update_count,
        day_summaries=applied.day_summaries,
    )


# A tester flagging everything they read is still telling us something; a
# script posting in a loop is not. ponytail: a per-user daily count, a real
# rate limiter if this is ever abused.
WRONG_FLAGS_PER_DAY = 50


@router.post("/wrong-flags", status_code=status.HTTP_201_CREATED, response_model=dict)
async def flag_wrong(
    body: schemas.WrongFlagCreate,
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: models.User = Depends(auth.get_current_user),
) -> dict:
    """Thumbs down ("this is wrong", ai-trainer-ops#94) or up on a coach reply or a
    planned day. Both count toward the day's limit."""
    since = datetime.now(timezone.utc) - timedelta(days=1)
    if (
        await crud.count_wrong_flags_since(db, current_user.id, since)
        >= WRONG_FLAGS_PER_DAY
    ):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="That is a lot of flags for one day. Thank you; write to us for the rest.",
        )
    flag = await crud.create_wrong_flag(
        db,
        current_user.id,
        target=body.target,
        verdict=body.verdict,
        ref=body.ref,
        excerpt=body.excerpt,
        note=body.note,
        git_sha=settings.git_sha or "unknown",
    )
    return {"id": flag.id}


@router.delete("/chat")
async def clear_chat(
    db: AsyncSession = Depends(get_db, scope="function"),
    current_user: models.User = Depends(auth.get_current_user),
) -> dict:
    await crud.delete_chat_messages(db, current_user.id)
    return {"status": "deleted"}

import asyncio
import logging

from fastapi import APIRouter, Depends, HTTPException, Query, status

from api.deps import get_current_admin
from api.middleware.auth import get_current_user_id
from api.middleware.rate_limit import feedback_limiter, enforce_window_limit
from models.feedback import FeedbackSubmission, FeedbackRecord, FeedbackUserContext
from models.user import UserProfile
from services.storage_helpers import utc_now
from services.storage_service import save_feedback, get_all_feedback, get_user_profile

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/feedback", tags=["feedback"])

@router.post("/", status_code=status.HTTP_201_CREATED)
async def submit_feedback(
    submission: FeedbackSubmission,
    user_id: str = Depends(get_current_user_id)
):
    """
    Submit feedback. Automatically fetches user context and anonymizes it.

    Raises:
        HTTPException: 429 when the caller exceeds the hourly feedback window,
            503 when the rate limit backend is unavailable.
    """
    await enforce_window_limit(feedback_limiter, user_id, "feedback")
    try:
        # Fetch user profile for context
        user_data = await asyncio.to_thread(get_user_profile, user_id)
        
        # Create anonymized context
        user_context = FeedbackUserContext(
            age=user_data.get('age'),
            gender=user_data.get('gender'),
            fitness_level=user_data.get('fitness_level'),
            primary_goal=user_data.get('primary_goal'),
            hyrox_experience=user_data.get('hyrox_experience'),
            running_background=user_data.get('running_background'),
            strength_background=user_data.get('strength_background')
        )
        
        # Construct record
        feedback_record = FeedbackRecord(
            userId=user_id, # Stored but not exposed in admin view easily if we want true anonymity on frontend, but good for backend tracking
            rating=submission.rating,
            category=submission.category,
            message=submission.message,
            metadata=submission.metadata,
            user_context=user_context,
            created_at=utc_now(),
            read=False
        )
        
        # Save to DB
        doc_id = await asyncio.to_thread(save_feedback, feedback_record.model_dump())
        
        return {"id": doc_id, "message": "Feedback submitted successfully"}
        
    except Exception as e:
        logger.exception("Error submitting feedback for user %s", user_id)
        raise HTTPException(status_code=500, detail="Failed to submit feedback")

@router.get("/admin", dependencies=[Depends(get_current_admin)])
async def get_feedback_for_admin(limit: int = Query(100, ge=1, le=100)):
    """
    Get all feedback. Requires Admin role.
    """
    return await asyncio.to_thread(get_all_feedback, limit)

@router.delete("/{feedback_id}", dependencies=[Depends(get_current_admin)])
async def delete_feedback(feedback_id: str):
    """
    Delete a feedback entry. Requires Admin role.
    """
    from services.storage_service import delete_feedback_service
    try:
        await asyncio.to_thread(delete_feedback_service, feedback_id)
        return {"message": "Feedback deleted successfully"}
    except Exception as e:
        logger.exception("Error deleting feedback %s", feedback_id)
        raise HTTPException(status_code=500, detail="Failed to delete feedback")

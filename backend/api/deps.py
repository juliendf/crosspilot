import asyncio
import logging

from fastapi import Depends, HTTPException, status
from api.middleware.auth import get_current_user_id
from services.storage_service import get_user_profile
from models.user import UserProfile, UserRole

logger = logging.getLogger(__name__)

async def get_current_admin(user_id: str = Depends(get_current_user_id)) -> UserProfile:
    """
    Dependency to get the current admin user profile.
    Verifies the user exists and has admin role.
    """
    profile_data = await asyncio.to_thread(get_user_profile, user_id)
    if not profile_data:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User profile not found"
        )
    
    try:
        user_profile = UserProfile(**profile_data)
    except Exception as e:
        logger.exception("Error parsing user profile for %s", user_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Error retrieving user profile"
        )

    if user_profile.role != UserRole.ADMIN:
         raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin access required"
        )
        
    return user_profile

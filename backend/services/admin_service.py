import asyncio
import logging

from models.user import AdminUserProfileUpdate, UserProfile

logger = logging.getLogger(__name__)
from services.storage_service import (
    get_all_users,
    delete_user_data,
    update_user_profile,
    get_user_profile,
    compute_active_days_last_30
)
from api.middleware.rate_limit import get_users_usage_batch
from fastapi import HTTPException
from typing import List

async def list_users_service(
    admin_profile: UserProfile
) -> List[UserProfile]:
    """
    List all users for admin.
    """
    users_data = await asyncio.to_thread(get_all_users)

    if not users_data:
        return []

    async def _fetch_usage_map() -> dict:
        try:
            return await get_users_usage_batch(users_data)
        except Exception as e:
            logger.error("Error fetching usage batch: %s", e)
            return {}

    # Usage comes from the DB in one batch; email is already stored on the
    # users row since Phase 1 (no separate auth-directory lookup).
    usage_map = await _fetch_usage_map()

    # Construct Response
    valid_users = []
    for user in users_data:
        user_id = user.get('id')
        
        # Apply Logic for defaults manually if needed, or trust Pydantic defaults.
        # Serialized user dict might be missing fields.
        if 'name' not in user: user['name'] = "Unknown"
        if 'fitness_level' not in user: user['fitness_level'] = "Intermediate"
        if 'tier' not in user: user['tier'] = "free"
        if 'role' not in user: user['role'] = "user" # Default role
        
        if user_id in usage_map:
            user['usage'] = usage_map[user_id]

        engagement = user.get('engagement_metrics') or {}
        active_days_last_30 = compute_active_days_last_30(engagement.get('activeDays'))
        user['engagement_metrics'] = {
            'totalWorkoutsGenerated': engagement.get('totalWorkoutsGenerated', 0),
            'loginCount': engagement.get('loginCount', 0),
            'lastLoginAt': engagement.get('lastLoginAt'),
            'activeDaysLast30': active_days_last_30
        }
            
        try:
            valid_users.append(UserProfile(**user))
        except Exception as e:
            logger.warning("Skipping invalid user %s: %s", user_id, e)
            pass
            
    return valid_users

async def update_user_service(
    target_user_id: str, 
    profile_update: AdminUserProfileUpdate
) -> UserProfile:
    """
    Update a user.
    """
    
    # 1. Fetch Target User
    target_user_data = await asyncio.to_thread(get_user_profile, target_user_id)
    if not target_user_data:
        raise HTTPException(status_code=404, detail="User not found")
        
    # 2. Filter/Validate Update Data
    update_data = profile_update.model_dump(exclude_unset=True)
    
    # Prevent updating name via Admin
    if 'name' in update_data:
        del update_data['name']
        
    # Prevent updating fitness_level via Admin
    if 'fitness_level' in update_data:
        del update_data['fitness_level']
    
    # 3. Perform Update
    await asyncio.to_thread(update_user_profile, target_user_id, update_data)
    
    # 4. Return Full Profile
    final_profile = await asyncio.to_thread(get_user_profile, target_user_id)
    
    # Ensure defaults
    if 'name' not in final_profile: final_profile['name'] = "Unknown"
    
    return UserProfile(**final_profile)

async def delete_user_service(
    target_user_id: str
):
    # Deleting the users row cascades to workouts, training plans and
    # refresh tokens (ON DELETE CASCADE).
    await asyncio.to_thread(delete_user_data, target_user_id)
    return {"message": "User deleted successfully", "user_id": target_user_id}


async def reset_password_service(target_user_id: str) -> dict:
    """Reset a user's password to a random temporary value.

    Generates a cryptographically random 16-character temporary password,
    updates the stored password hash, and revokes all of the user's active
    refresh tokens so existing sessions cannot survive the reset.

    Returns:
        ``{"temporaryPassword": str}`` — shown once, never stored.

    Raises:
        HTTPException: 404 when the user does not exist.
    """
    import secrets as _secrets
    import string as _string

    from services.auth_service import (
        hash_password,
        increment_token_version,
        revoke_all_refresh_tokens,
    )

    profile = await asyncio.to_thread(get_user_profile, target_user_id)
    if not profile:
        raise HTTPException(status_code=404, detail="User not found")

    alphabet = _string.ascii_letters + _string.digits
    temporary_password = "".join(_secrets.choice(alphabet) for _ in range(16))

    hashed = await asyncio.to_thread(hash_password, temporary_password)
    await asyncio.to_thread(update_user_profile, target_user_id, {
        "password_hash": hashed,
    })
    # Invalidate outstanding access tokens: they carry the previous
    # token_version as their "tv" claim and now fail verification.
    await asyncio.to_thread(increment_token_version, target_user_id)
    await asyncio.to_thread(revoke_all_refresh_tokens, target_user_id)

    return {"temporaryPassword": temporary_password}

import asyncio
from datetime import datetime
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status

from models.wods import WOD, WODCreate, WODCreateRequest
from models.user import UserProfile
from api.deps import get_current_admin
from api.middleware.auth import get_current_user_id
from services.storage_helpers import local_today
from services.storage_service import save_wod, get_wod_by_date, get_recent_wods, get_user_profile, delete_wod_service

router = APIRouter()

@router.post("/", response_model=dict)
async def create_wod(
    wod_request: WODCreateRequest, 
    admin_profile: UserProfile = Depends(get_current_admin)
):
    """
    Create or overwrite a WOD for a specific date.
    """
    
    wod_data = {
        "date": wod_request.date,
        "workout": wod_request.workout.model_dump(),
        "created_by": admin_profile.id,
        "created_at": datetime.utcnow()
    }
    
    wod_id = await asyncio.to_thread(save_wod, wod_data)
    return {"id": wod_id, "message": "WOD created successfully"}

@router.get("/today", response_model=Optional[dict])
async def get_my_wod(
    user_id: str = Depends(get_current_user_id)
):
    """
    Get the WOD for today.
    """
    today_str = local_today().isoformat()
    # No tenant filter needed
    wod = await asyncio.to_thread(get_wod_by_date, today_str)
    return wod

@router.delete("/{wod_id}", status_code=204)
async def delete_wod(wod_id: str, admin_profile: UserProfile = Depends(get_current_admin)):
    """
    Delete a WOD.
    """
    # Assuming delete_wod_service exists or I'll generic delete
    await asyncio.to_thread(delete_wod_service, wod_id)
    return

@router.get("/history", response_model=List[dict])
async def list_wod_history(
    limit: int = Query(10, ge=1, le=100),
    admin_profile: UserProfile = Depends(get_current_admin)
):
    """
    List past WODs (Admin only).
    """
    return await asyncio.to_thread(get_recent_wods, limit)

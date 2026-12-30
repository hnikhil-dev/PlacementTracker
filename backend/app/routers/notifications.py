import uuid
import logging
from fastapi import APIRouter, Depends, HTTPException, Query
from app.database import get_db
from app.auth import get_current_user

logger = logging.getLogger("placement-tracker.routers.notifications")
router = APIRouter(prefix="/api/notifications", tags=["notifications"])


@router.get("/my")
def get_my_notifications(
    limit: int = Query(30, ge=1, le=100),
    current_user: dict = Depends(get_current_user),
):
    with get_db() as cur:
        cur.execute("""
            SELECT id, title, message, category, is_read, created_at
            FROM notifications
            WHERE user_id = %s
            ORDER BY created_at DESC
            LIMIT %s;
        """, (current_user["id"], limit))
        rows = cur.fetchall()

        cur.execute("""
            SELECT COUNT(*) AS cnt
            FROM notifications
            WHERE user_id = %s AND is_read = FALSE;
        """, (current_user["id"],))
        unread = int(cur.fetchone()["cnt"] or 0)

    return {
        "status": "success",
        "unread_count": unread,
        "data": [
            {
                "id": str(r["id"]),
                "title": r["title"],
                "message": r["message"],
                "category": r["category"],
                "is_read": bool(r["is_read"]),
                "created_at": r["created_at"].isoformat() if r.get("created_at") else None,
            }
            for r in rows
        ],
    }


@router.put("/read-all")
def mark_all_read(current_user: dict = Depends(get_current_user)):
    with get_db() as cur:
        cur.execute("""
            UPDATE notifications
            SET is_read = TRUE
            WHERE user_id = %s AND is_read = FALSE;
        """, (current_user["id"],))
    return {"status": "success", "message": "All notifications marked as read."}


@router.put("/{notif_id}/read")
def mark_one_read(notif_id: str, current_user: dict = Depends(get_current_user)):
    try:
        n_id = str(uuid.UUID(notif_id))
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid notification ID.")

    with get_db() as cur:
        cur.execute("SELECT id FROM notifications WHERE id = %s AND user_id = %s;", (n_id, current_user["id"]))
        if not cur.fetchone():
            raise HTTPException(status_code=404, detail="Notification not found.")
        cur.execute("""
            UPDATE notifications
            SET is_read = TRUE
            WHERE id = %s AND user_id = %s;
        """, (n_id, current_user["id"]))
    return {"status": "success"}

import json
import os
from collections import defaultdict
from typing import Dict, List, Tuple

import jwt
from fastapi import APIRouter, Depends, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse

from middleware.auth import verify_token

webrtc_router = APIRouter()

# In-memory room registry mapping room_id -> list of (WebSocket, user_payload)
hearing_rooms: Dict[str, List[Tuple[WebSocket, dict]]] = defaultdict(list)


def _verify_ws_token(token: str) -> dict:
    return jwt.decode(
        token,
        os.environ.get("JWT_SECRET", ""),
        algorithms=["HS256"],
    )


@webrtc_router.get("/api/hearing/{room_id}/status")
async def get_hearing_room_status(room_id: str, user: dict = Depends(verify_token)):
    """Return active participant count for a virtual bail hearing room."""
    participants = [
        {"email": peer_user.get("email"), "accountType": peer_user.get("accountType")}
        for _, peer_user in hearing_rooms.get(room_id, [])
    ]
    return JSONResponse(
        status_code=200,
        content={
            "success": True,
            "roomId": room_id,
            "participantCount": len(participants),
            "participants": participants,
        },
    )


@webrtc_router.websocket("/ws/hearing/{room_id}")
async def webrtc_hearing_signaling(websocket: WebSocket, room_id: str, token: str = ""):
    """Authenticated WebRTC signaling endpoint for virtual bail hearings."""
    if not token:
        await websocket.close(code=1008, reason="Missing JWT token")
        return

    try:
        user_payload = _verify_ws_token(token)
    except Exception:
        await websocket.close(code=1008, reason="Invalid or expired JWT token")
        return

    await websocket.accept()
    room_peers = hearing_rooms[room_id]
    room_peers.append((websocket, user_payload))

    # Notify existing peers that a new participant joined
    join_msg = json.dumps(
        {
            "type": "peer-joined",
            "user": {
                "email": user_payload.get("email"),
                "accountType": user_payload.get("accountType"),
            },
            "participantCount": len(room_peers),
        }
    )
    for peer_ws, _ in room_peers:
        if peer_ws is not websocket:
            await peer_ws.send_text(join_msg)

    try:
        while True:
            raw_message = await websocket.receive_text()
            data = json.loads(raw_message)
            msg_type = data.get("type")

            # Relay WebRTC SDP offers/answers and ICE candidates to other peers in the room
            if msg_type in ("offer", "answer", "ice-candidate"):
                relay_payload = json.dumps(
                    {
                        **data,
                        "sender": {
                            "email": user_payload.get("email"),
                            "accountType": user_payload.get("accountType"),
                        },
                    }
                )
                for peer_ws, _ in room_peers:
                    if peer_ws is not websocket:
                        await peer_ws.send_text(relay_payload)
    except WebSocketDisconnect:
        pass
    finally:
        hearing_rooms[room_id] = [
            (ws, u) for ws, u in hearing_rooms[room_id] if ws is not websocket
        ]
        if not hearing_rooms[room_id]:
            hearing_rooms.pop(room_id, None)
        else:
            leave_msg = json.dumps(
                {
                    "type": "peer-left",
                    "user": {"email": user_payload.get("email")},
                    "participantCount": len(hearing_rooms[room_id]),
                }
            )
            for peer_ws, _ in hearing_rooms[room_id]:
                try:
                    await peer_ws.send_text(leave_msg)
                except Exception:
                    pass

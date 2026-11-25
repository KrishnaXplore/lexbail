import os
import jwt
from fastapi import Depends, HTTPException, Request
from dotenv import load_dotenv

load_dotenv()


async def verify_token(request: Request) -> dict:
    """FastAPI dependency that extracts and verifies the JWT from cookies, headers, or JSON body."""
    token = None

    if request.cookies.get("token"):
        token = request.cookies.get("token")
    elif request.headers.get("Authorization"):
        auth_header = request.headers.get("Authorization")
        if auth_header.startswith("Bearer "):
            token = auth_header.replace("Bearer ", "", 1)
    else:
        try:
            body = await request.json()
            if isinstance(body, dict) and "token" in body:
                token = body.get("token")
        except Exception:
            pass

    if not token:
        raise HTTPException(
            status_code=404,
            detail={"success": False, "message": "Token is missing"},
        )

    try:
        decoded = jwt.decode(
            token,
            os.environ.get("JWT_SECRET"),
            algorithms=["HS256"],
        )
        request.state.user = decoded
        return decoded
    except Exception as err:
        print(err)
        raise HTTPException(
            status_code=401,
            detail={"success": False, "message": "Token is invalid"},
        )


def require_role(role: str, error_message: str):
    """Factory for FastAPI role-checking dependencies."""

    async def role_checker(user: dict = Depends(verify_token)) -> dict:
        if user.get("accountType") != role:
            raise HTTPException(
                status_code=401,
                detail={"success": False, "message": error_message},
            )
        return user

    return role_checker


is_lawyer = require_role("lawyer", "This is a protected route for Lawyer only")
is_user = require_role("user", "This is a protected route for user only")
is_judge = require_role("judge", "This is a protected route for judge only")

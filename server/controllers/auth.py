import os
import datetime
from typing import Optional

import bcrypt
import jwt
from dotenv import load_dotenv
from fastapi import APIRouter
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from models.model import License, User

load_dotenv()

auth_router = APIRouter()


class LoginRequest(BaseModel):
    license: Optional[str] = None
    password: Optional[str] = None


class SignupRequest(BaseModel):
    name: Optional[str] = None
    password: Optional[str] = None
    location: Optional[str] = None
    gender: Optional[str] = None
    email: Optional[str] = None
    accountType: Optional[str] = None


@auth_router.post("/api/login")
async def login(payload: LoginRequest):
    try:
        license_no = payload.license
        password = payload.password

        if not license_no or not password:
            return JSONResponse(
                status_code=403,
                content={
                    "success": False,
                    "message": "All fields are required, please try again",
                },
            )

        user = User.find_one(license=license_no)
        if not user:
            return JSONResponse(
                status_code=415,
                content={
                    "success": False,
                    "message": "User does not exist, Sign up first please",
                },
            )

        if bcrypt.checkpw(password.encode("utf-8"), user["password"].encode("utf-8")):
            token_payload = {
                "email": user["email"],
                "accountType": user["accountType"],
                "exp": datetime.datetime.utcnow() + datetime.timedelta(hours=3),
            }
            token = jwt.encode(
                token_payload,
                os.environ.get("JWT_SECRET"),
                algorithm="HS256",
            )

            if "_id" in user:
                user["_id"] = str(user["_id"])
            for dt_field in ("createdAt", "updatedAt"):
                if dt_field in user and isinstance(user[dt_field], datetime.datetime):
                    user[dt_field] = user[dt_field].isoformat() + "Z"

            user["token"] = token
            user["password"] = None

            response = JSONResponse(
                status_code=200,
                content={
                    "success": True,
                    "token": token,
                    "user": user,
                    "message": "Logged in successfully",
                },
            )

            expires = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(hours=3)
            response.set_cookie(
                key="token",
                value=token,
                expires=expires,
                httponly=True,
            )
            return response

        return JSONResponse(
            status_code=415,
            content={
                "success": False,
                "message": "Password is incorrect",
            },
        )

    except Exception as err:
        print(err)
        return JSONResponse(
            status_code=500,
            content={
                "success": False,
                "message": "Login Failure, please try again",
            },
        )


@auth_router.post("/api/signup")
async def signup(payload: SignupRequest):
    try:
        name = payload.name
        password = payload.password
        location = payload.location
        gender = payload.gender
        email = payload.email
        account_type = payload.accountType

        if not name or not password or not location or not gender or not email or not account_type:
            return JSONResponse(
                status_code=404,
                content={
                    "success": False,
                    "message": "All fields are required",
                },
            )

        check_user_email = User.find_one(email=email)
        if check_user_email:
            return JSONResponse(
                status_code=400,
                content={
                    "success": False,
                    "message": "provided email already exists",
                },
            )

        salt = bcrypt.gensalt(10)
        if not salt:
            return JSONResponse(
                status_code=400,
                content={
                    "success": False,
                    "message": "salt generation error",
                },
            )

        hashed_password = bcrypt.hashpw(password.encode("utf-8"), salt).decode("utf-8")
        if not hashed_password:
            return JSONResponse(
                status_code=400,
                content={
                    "success": False,
                    "message": "Password could not be hashed",
                },
            )

        license_check = False
        formatted_license = ""

        while not license_check:
            buffer = os.urandom(8)
            license_number = buffer.hex().upper()
            formatted_license = "-".join(
                [license_number[i : i + 4] for i in range(0, len(license_number), 4)]
            )
            check_unique = License.find_one(license_no=formatted_license)
            if not check_unique:
                license_check = True

        License.create(license_no=formatted_license)

        created_user = User.create(
            name=name,
            license=formatted_license,
            password=hashed_password,
            location=location,
            gender=gender,
            email=email,
            account_type=account_type,
        )

        if not created_user:
            return JSONResponse(
                status_code=400,
                content={
                    "success": False,
                    "message": "Sign up error",
                },
            )

        return JSONResponse(
            status_code=200,
            content={
                "success": True,
                "message": "User successfully signed up",
                "createdUser": created_user,
            },
        )

    except Exception as err:
        print(err)
        return JSONResponse(
            status_code=500,
            content={
                "success": False,
                "message": "SignUp Failed, Please Try Again",
            },
        )

import io
import json
import os
import sys
from datetime import datetime
from typing import Any, Optional

import PyPDF2
from appwrite.client import Client
from appwrite.id import ID
from appwrite.input_file import InputFile
from appwrite.services.storage import Storage
from fastapi import APIRouter, BackgroundTasks, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from config import ai
from config.database import db
from mails.statusUpdate import generate_status_update
from models.model import Bailout, User
from scripts.bailreckonersummary import Bail_Reckoner_Summary
from scripts.chatbot.chatbot import get_response
from scripts.crimekey import crime_keywords_extraction
from scripts.ipccharged import IPC_Sections_Charged
from scripts.previouscaseswithsummary import Previous_Cases_With_Summary_Fetch
from utils.mailSender import send_mail_sync

# Add parent directory to sys.path
parent_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if parent_dir not in sys.path:
    sys.path.append(parent_dir)

users = db["users"] if db is not None else None
bailout = db["bailouts"] if db is not None else None
licenses = db["licenses"] if db is not None else None

UPLOAD_FOLDER = "temp_uploads"
os.makedirs(UPLOAD_FOLDER, exist_ok=True)

bailout_router = APIRouter()

# Vector DB paths
script_dir = os.path.dirname(__file__)
relative_vector_db_path = "scripts/LexBail/vector_database/"
path_ipc_vector_store = os.path.normpath(
    os.path.join(script_dir, "..", relative_vector_db_path, "IPC_Sections_VectorEmbeddings/")
)
path_case_vector_store = os.path.normpath(
    os.path.join(script_dir, "..", relative_vector_db_path, "Case_Files_VectorEmbeddings/")
)


class ChatbotRequest(BaseModel):
    question: Optional[str] = None


class TestLLMRequest(BaseModel):
    input: Optional[Any] = None


class LawyerBailsRequest(BaseModel):
    license: Optional[str] = None


class JudgeBailsRequest(BaseModel):
    judgeLicense: Optional[str] = None


class ChangeStatusRequest(BaseModel):
    applicationNo: Optional[Any] = None
    status: Optional[str] = None


class BailSummaryRequest(BaseModel):
    applicationNo: Optional[Any] = None


def get_appwrite_client():
    client = Client()
    client.set_endpoint(os.environ.get("APPWRITE_ENDPOINT"))
    client.set_project(os.environ.get("APPWRITE_PROJECT_ID"))
    client.set_key(os.environ.get("APPWRITE_API_KEY"))
    return client


def send_status_email(email, status, application_no, judge_license):
    try:
        send_mail_sync(
            email,
            "Status Update",
            generate_status_update(status, application_no, judge_license),
        )
        print("Email sent successfully")
    except Exception as error:
        print("Error occurred while sending mails:", error)
        raise error


async def upload_to_appwrite(file):
    try:
        client = get_appwrite_client()
        storage = Storage(client)
        if not file:
            raise ValueError("Invalid file input")

        filename = os.path.basename(file.filename or "upload.pdf")
        temp_path = os.path.join(UPLOAD_FOLDER, filename)

        contents = await file.read()
        with open(temp_path, "wb") as f:
            f.write(contents)

        response = storage.create_file(
            bucket_id=os.environ.get("APPWRITE_BUCKET_ID"),
            file_id=ID.unique(),
            file=InputFile.from_path(temp_path),
        )
        os.remove(temp_path)

        file_url = storage.get_file_view(
            bucket_id=os.environ.get("APPWRITE_BUCKET_ID"),
            file_id=response["$id"],
        )
        return file_url
    except Exception as e:
        print(f"Error uploading to Appwrite: {str(e)}")
        raise e


def _serialize_bail_doc(item: dict) -> dict:
    if "_id" in item:
        item["_id"] = str(item["_id"])
    for dt_field in ("createdAt", "updatedAt"):
        if dt_field in item and isinstance(item[dt_field], datetime):
            item[dt_field] = item[dt_field].isoformat() + "Z"
    return item


@bailout_router.post("/chatbot")
async def chat_bot(payload: ChatbotRequest):
    output = get_response(payload.question)
    return JSONResponse(content=output)


@bailout_router.post("/test-llm")
async def run_llm(payload: TestLLMRequest):
    output = Previous_Cases_With_Summary_Fetch(payload.input or "", path_case_vector_store)
    return JSONResponse(content={"output": output})


def preprocess_bail_documents_worker(application_no: int, application_text: str):
    """Background worker to preprocess legal documents, extract IPC/crime keywords, and retrieve case histories."""
    try:
        bail_summary = Bail_Reckoner_Summary(application_text, application_no, application_no)

        previous_case_data = Previous_Cases_With_Summary_Fetch(
            application_text, path_case_vector_store
        )
        previous_case_str = (
            json.dumps(previous_case_data, indent=2) if previous_case_data else None
        )

        ipc_section_data = IPC_Sections_Charged(application_text, path_ipc_vector_store)
        ipc_section_str = (
            json.dumps(ipc_section_data, indent=2) if ipc_section_data else None
        )

        criminal_case_str = crime_keywords_extraction(application_text) or None

        bailout.update_one(
            {"applicationNo": application_no},
            {
                "$set": {
                    "bailSummary": bail_summary,
                    "previousCase": previous_case_str,
                    "ipcSection": ipc_section_str,
                    "criminalCase": criminal_case_str,
                    "processingStatus": "completed",
                    "updatedAt": datetime.utcnow(),
                }
            },
        )
    except Exception as worker_err:
        print(f"Background worker error for application {application_no}: {worker_err}")
        bailout.update_one(
            {"applicationNo": application_no},
            {
                "$set": {
                    "processingStatus": "failed",
                    "updatedAt": datetime.utcnow(),
                }
            },
        )


@bailout_router.post("/api/create-application")
async def create_application(request: Request, background_tasks: BackgroundTasks):
    try:
        form = await request.form()
        jurisdiction = form.get("jurisdiction")
        license_no = form.get("license")
        judge_license = form.get("judgeLicense")
        application_file = form.get("application")
        case_details_field = form.get("caseDetails")

        if not jurisdiction or not application_file or not license_no or not judge_license:
            return JSONResponse(
                status_code=400,
                content={
                    "success": False,
                    "message": "All fields are required, please try again",
                },
            )

        # Extract text from uploaded application PDF
        app_bytes = await application_file.read()
        pdf_reader = PyPDF2.PdfReader(io.BytesIO(app_bytes))
        application_text = ""
        for page in pdf_reader.pages:
            application_text += (page.extract_text() or "") + "\n"

        await application_file.seek(0)

        # caseDetails may be submitted as plain text or as an uploaded PDF file
        if isinstance(case_details_field, str) and case_details_field.strip():
            case_details_text = case_details_field
        elif case_details_field is not None and hasattr(case_details_field, "read"):
            case_bytes = await case_details_field.read()
            case_reader = PyPDF2.PdfReader(io.BytesIO(case_bytes))
            case_details_text = ""
            for page in case_reader.pages:
                case_details_text += (page.extract_text() or "") + "\n"
        else:
            return JSONResponse(
                status_code=400,
                content={
                    "success": False,
                    "message": "Case details file is required",
                },
            )

        application_pdf_url = await upload_to_appwrite(application_file)
        application_no = int(datetime.now().timestamp() * 1000)

        bail_apply = bailout.insert_one(
            {
                "applicationNo": application_no,
                "jurisdiction": jurisdiction,
                "caseDetails": case_details_text,
                "application": application_pdf_url,
                "lawyer": license_no,
                "judgeLicense": judge_license,
                "application_text": application_text,
                "bailSummary": None,
                "previousCase": None,
                "ipcSection": None,
                "criminalCase": None,
                "processingStatus": "processing",
                "status": "pending",
                "createdAt": datetime.utcnow(),
                "updatedAt": datetime.utcnow(),
            }
        )

        if not bail_apply.inserted_id:
            return JSONResponse(
                status_code=500,
                content={
                    "success": False,
                    "message": "Failed to insert bailout record into database",
                },
            )

        background_tasks.add_task(
            preprocess_bail_documents_worker, application_no, application_text
        )

        return JSONResponse(
            status_code=200,
            content={
                "success": True,
                "applicationNo": application_no,
                "processingStatus": "processing",
                "message": "Bail Applied successfully; document analysis queued in background",
            },
        )

    except Exception as err:
        print("Error while creating application", err)
        return JSONResponse(
            status_code=500,
            content={
                "success": False,
                "message": "Couldn't create application",
            },
        )


@bailout_router.post("/api/get-lawyer-bails")
async def get_lawyer_bail(payload: LawyerBailsRequest):
    try:
        license_no = payload.license
        if not license_no:
            return JSONResponse(
                status_code=404,
                content={"success": False, "message": "license not found"},
            )

        cursor = bailout.find({"lawyer": license_no})
        bail_data_list = [_serialize_bail_doc(item) for item in cursor]

        return JSONResponse(
            status_code=200,
            content={
                "success": True,
                "message": "successfully fetched all the applications",
                "bailData": bail_data_list,
            },
        )

    except Exception as err:
        print(err)
        return JSONResponse(
            status_code=500,
            content={
                "success": False,
                "message": "couldn't get lawyer bail applications",
            },
        )


@bailout_router.post("/api/get-judge-bails")
async def get_judge_bail(payload: JudgeBailsRequest):
    try:
        judge_license = payload.judgeLicense
        if not judge_license:
            return JSONResponse(
                status_code=404,
                content={"success": False, "message": "license not found"},
            )

        cursor = bailout.find({"judgeLicense": judge_license})
        bail_data_list = [_serialize_bail_doc(item) for item in cursor]

        return JSONResponse(
            status_code=200,
            content={
                "success": True,
                "message": "successfully fetched all the applications",
                "bailData": bail_data_list,
            },
        )

    except Exception as err:
        print(err)
        return JSONResponse(
            status_code=500,
            content={
                "success": False,
                "message": "couldn't get judge bail applications",
            },
        )


@bailout_router.post("/api/change-status")
async def change_status(payload: ChangeStatusRequest):
    try:
        application_no_str = payload.applicationNo
        status = payload.status

        if not application_no_str or not status:
            return JSONResponse(
                status_code=400,
                content={"success": False, "message": "All fields are required"},
            )

        try:
            application_no_int = int(application_no_str)
        except ValueError:
            return JSONResponse(
                status_code=400,
                content={
                    "success": False,
                    "message": "Invalid application number format",
                },
            )

        bail_details = bailout.find_one({"applicationNo": application_no_int})
        if not bail_details:
            return JSONResponse(
                status_code=404,
                content={
                    "success": False,
                    "message": f"The bail application {application_no_int} couldn't be found",
                },
            )

        bailout.update_one(
            {"applicationNo": application_no_int},
            {"$set": {"status": status.lower(), "updatedAt": datetime.utcnow()}},
        )

        user_detail = users.find_one({"license": bail_details["lawyer"]})
        if user_detail and user_detail.get("email"):
            send_status_email(
                user_detail["email"],
                status,
                bail_details["applicationNo"],
                bail_details["judgeLicense"],
            )

        return JSONResponse(
            status_code=200,
            content={"success": True, "message": "Status updated successfully"},
        )

    except Exception as err:
        print("Error while updating status", err)
        return JSONResponse(
            status_code=500,
            content={"success": False, "message": "Couldn't update status"},
        )


@bailout_router.post("/api/bail-summary")
async def bail_summary(payload: BailSummaryRequest):
    try:
        application_no_str = payload.applicationNo
        if not application_no_str:
            return JSONResponse(
                status_code=400,
                content={
                    "success": False,
                    "message": "Application number is required",
                },
            )

        try:
            application_no_int = int(application_no_str)
        except ValueError:
            return JSONResponse(
                status_code=400,
                content={
                    "success": False,
                    "message": "Invalid application number format",
                },
            )

        bail_details = Bailout.find_by_application_no(application_no=application_no_int)
        if not bail_details:
            return JSONResponse(
                status_code=404,
                content={
                    "success": False,
                    "message": f"Bail application not found for ID: {application_no_int}",
                },
            )

        bail_details = _serialize_bail_doc(bail_details)

        if "previousCase" in bail_details and not isinstance(
            bail_details["previousCase"], str
        ):
            bail_details["previousCase"] = json.dumps(bail_details["previousCase"])

        if "ipcSection" in bail_details and not isinstance(
            bail_details["ipcSection"], str
        ):
            bail_details["ipcSection"] = json.dumps(bail_details["ipcSection"])

        return JSONResponse(
            status_code=200,
            content={
                "success": True,
                "message": "Bail application found",
                "bailDetails": bail_details,
            },
        )

    except Exception as err:
        print("Error while fetching summary", err)
        return JSONResponse(
            status_code=500,
            content={"success": False, "message": "Error while creating summary"},
        )

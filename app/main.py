import re
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import (
    BackgroundTasks,
    Depends,
    FastAPI,
    File,
    Form,
    HTTPException,
    Response,
    UploadFile,
    status,
)
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from pypdf import PdfReader

from app import config
from app.auth import create_access_token, get_current_user, hash_password, verify_password
from app.database import (
    add_chat_message,
    clear_chat_history,
    create_document,
    create_user,
    delete_document_record,
    get_chat_history,
    get_document,
    get_document_chunks,
    get_user_by_email,
    init_db,
    list_documents,
)
from app.pdf_processor import detect_vehicle_model, process_and_index_document
from app.rag import answer_question
from app.seed_brochures import ensure_seed_data

STATIC_DIR = Path(__file__).resolve().parent.parent / "static"


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    ensure_seed_data()
    yield


app = FastAPI(
    title="Hyundai Automotive AI Assistant",
    description="RAG-powered Hyundai vehicle consultant with secure auth and PDF brochure indexing.",
    version="1.0.0",
    lifespan=lifespan,
)


class RegisterRequest(BaseModel):
    full_name: str = Field(min_length=2, max_length=100)
    email: str = Field(min_length=5, max_length=160)
    password: str = Field(min_length=6, max_length=128)


class LoginRequest(BaseModel):
    email: str
    password: str


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    provider: str | None = None
    api_key: str | None = None


def _validate_email(email: str) -> str:
    cleaned = email.strip().lower()
    if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", cleaned):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Please enter a valid email address.",
        )
    return cleaned


@app.get("/api/health")
def health_check() -> dict[str, Any]:
    docs = list_documents()
    indexed = sum(1 for d in docs if d["status"] == "indexed")
    has_llm = bool(config.GEMINI_API_KEY or config.OPENAI_API_KEY or config.GROQ_API_KEY)
    return {
        "status": "ok",
        "documents_total": len(docs),
        "documents_indexed": indexed,
        "llm_configured": has_llm,
        "llm_provider": config.LLM_PROVIDER if has_llm else "extractive-rag",
    }


@app.post("/api/auth/register")
def register(payload: RegisterRequest, response: Response) -> dict[str, Any]:
    email = _validate_email(payload.email)
    if get_user_by_email(email):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists.",
        )
    user = create_user(
        full_name=payload.full_name,
        email=email,
        password_hash=hash_password(payload.password),
    )
    token = create_access_token(user["id"], user["email"])
    response.set_cookie(
        key="access_token",
        value=token,
        httponly=True,
        samesite="lax",
        max_age=config.ACCESS_TOKEN_EXPIRE_HOURS * 3600,
    )
    return {
        "access_token": token,
        "token_type": "bearer",
        "user": {
            "id": user["id"],
            "full_name": user["full_name"],
            "email": user["email"],
        },
    }


@app.post("/api/auth/login")
def login(payload: LoginRequest, response: Response) -> dict[str, Any]:
    email = _validate_email(payload.email)
    user = get_user_by_email(email)
    if not user or not verify_password(payload.password, user["password_hash"]):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
        )
    token = create_access_token(user["id"], user["email"])
    response.set_cookie(
        key="access_token",
        value=token,
        httponly=True,
        samesite="lax",
        max_age=config.ACCESS_TOKEN_EXPIRE_HOURS * 3600,
    )
    return {
        "access_token": token,
        "token_type": "bearer",
        "user": {
            "id": user["id"],
            "full_name": user["full_name"],
            "email": user["email"],
        },
    }


@app.post("/api/auth/logout")
def logout(response: Response) -> dict[str, str]:
    response.delete_cookie("access_token")
    return {"message": "Signed out successfully."}


@app.get("/api/auth/me")
def me(current_user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    return {"user": current_user}


@app.get("/api/documents")
def get_documents(_user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    docs = list_documents()
    sanitized = [
        {
            "id": d["id"],
            "filename": d["original_name"],
            "vehicle_model": d["vehicle_model"],
            "file_size": d["file_size"],
            "page_count": d["page_count"],
            "chunk_count": d["chunk_count"],
            "status": d["status"],
            "error_message": d["error_message"],
            "upload_date": d["upload_date"],
            "uploaded_by": d.get("uploaded_by") or "Consultant",
        }
        for d in docs
    ]
    return {"documents": sanitized}


@app.post("/api/documents/upload", status_code=status.HTTP_201_CREATED)
async def upload_document(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    vehicle_model: str = Form(""),
    current_user: dict[str, Any] = Depends(get_current_user),
) -> dict[str, Any]:
    if not file.filename or not file.filename.lower().endswith(".pdf"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only PDF brochure files (.pdf) are supported.",
        )

    raw_bytes = await file.read()
    if not raw_bytes:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded PDF file is empty.",
        )
    if len(raw_bytes) > 25 * 1024 * 1024:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="PDF exceeds the 25 MB upload limit.",
        )

    safe_stem = re.sub(r"[^A-Za-z0-9_.-]+", "_", Path(file.filename).name)
    stored_filename = f"{uuid.uuid4().hex[:8]}_{safe_stem}"
    dest_path = config.UPLOADS_DIR / stored_filename
    dest_path.write_bytes(raw_bytes)

    # Validate PDF & auto-detect model if blank
    sample_text = ""
    try:
        reader = PdfReader(str(dest_path))
        if reader.pages:
            sample_text = reader.pages[0].extract_text() or ""
    except Exception as exc:
        dest_path.unlink(missing_ok=True)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid or corrupted PDF file: {exc}",
        ) from exc

    detected_model = vehicle_model.strip() or detect_vehicle_model(file.filename, sample_text)

    doc_record = create_document(
        user_id=current_user["id"],
        filename=stored_filename,
        original_name=file.filename,
        vehicle_model=detected_model,
        file_size=len(raw_bytes),
        file_path=str(dest_path),
    )

    background_tasks.add_task(
        process_and_index_document,
        doc_record["id"],
        dest_path,
        file.filename,
        detected_model,
    )

    return {
        "document": {
            "id": doc_record["id"],
            "filename": doc_record["original_name"],
            "vehicle_model": doc_record["vehicle_model"],
            "file_size": doc_record["file_size"],
            "page_count": doc_record["page_count"],
            "chunk_count": doc_record["chunk_count"],
            "status": doc_record["status"],
            "upload_date": doc_record["upload_date"],
        }
    }


@app.get("/api/documents/{document_id}/file")
def view_document_file(
    document_id: int, _user: dict[str, Any] = Depends(get_current_user)
) -> FileResponse:
    doc = get_document(document_id)
    if not doc or not Path(doc["file_path"]).exists():
        raise HTTPException(status_code=404, detail="Brochure PDF not found.")
    return FileResponse(
        path=doc["file_path"],
        media_type="application/pdf",
        headers={"Content-Disposition": f'inline; filename="{doc["original_name"]}"'},
    )


@app.get("/api/documents/{document_id}/chunks")
def view_document_chunks(
    document_id: int, _user: dict[str, Any] = Depends(get_current_user)
) -> dict[str, Any]:
    doc = get_document(document_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found.")
    chunks = get_document_chunks(document_id)
    return {
        "document": {
            "id": doc["id"],
            "filename": doc["original_name"],
            "vehicle_model": doc["vehicle_model"],
            "status": doc["status"],
            "page_count": doc["page_count"],
            "chunk_count": doc["chunk_count"],
        },
        "chunks": chunks,
    }


@app.delete("/api/documents/{document_id}")
def remove_document(
    document_id: int, _user: dict[str, Any] = Depends(get_current_user)
) -> dict[str, str]:
    doc = get_document(document_id)
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found.")
    Path(doc["file_path"]).unlink(missing_ok=True)
    delete_document_record(document_id)
    return {"message": f"Deleted {doc['original_name']}."}


@app.get("/api/chat/history")
def fetch_chat_history(current_user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    return {"messages": get_chat_history(current_user["id"])}


@app.delete("/api/chat/history")
def wipe_chat_history(current_user: dict[str, Any] = Depends(get_current_user)) -> dict[str, str]:
    clear_chat_history(current_user["id"])
    return {"message": "Conversation history cleared."}


@app.post("/api/chat")
def chat_endpoint(
    payload: ChatRequest, current_user: dict[str, Any] = Depends(get_current_user)
) -> dict[str, Any]:
    query = payload.message.strip()
    if not query:
        raise HTTPException(status_code=400, detail="Message cannot be empty.")

    history = get_chat_history(current_user["id"], limit=12)
    user_msg = add_chat_message(current_user["id"], "user", query)

    result = answer_question(
        query=query,
        history=history,
        override_provider=payload.provider,
        override_api_key=payload.api_key,
    )
    assistant_msg = add_chat_message(
        current_user["id"],
        "assistant",
        result["answer"],
        sources=result["sources"],
    )

    return {
        "user_message": user_msg,
        "assistant_message": assistant_msg,
        "mode": result["mode"],
    }


app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


@app.get("/")
def serve_spa() -> FileResponse:
    return FileResponse(str(STATIC_DIR / "index.html"))

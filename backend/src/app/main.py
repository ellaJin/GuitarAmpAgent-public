import logging
import os

import json
import time
import sys
import types as _types

# ragas==0.4.3 imports langchain_community.chat_models.vertexai at module load
# time, but langchain-community>=0.3 removed that module. Stub it so the import
# doesn't blow up before we ever call any VertexAI code.
if "langchain_community.chat_models.vertexai" not in sys.modules:
    _pkg = sys.modules.setdefault(
        "langchain_community.chat_models",
        _types.ModuleType("langchain_community.chat_models"),
    )
    _stub = _types.ModuleType("langchain_community.chat_models.vertexai")
    _stub.ChatVertexAI = type("ChatVertexAI", (), {})  # type: ignore[assignment]
    sys.modules["langchain_community.chat_models.vertexai"] = _stub

from fastapi import FastAPI, Request
from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

# 讀取 .env 檔案裡的環境變數（API key、資料庫連線、CORS 等）
load_dotenv()

# 統一設定日誌格式（讓各模組的 logger.info / warning 正常輸出）
logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)

from app.core.config import settings
from app.routers.auth import router as auth_router
from app.routers.users import router as users_router
from app.routers.devices import router as device_router
from app.routers.google import router as google_router
from app.routers.chat import router as chat_router
from app.routers.jobs import router as jobs_router
from app.routers.admin_device import router as admin_router
from app.routers.admin_eval import router as admin_eval_router
from app.routers.conversations import router as conversations_router
from app.routers.songs import router as songs_router

from app.core.config import settings

# Fail fast: without a JWT secret, login would break later with a confusing error
if not settings.JWT_SECRET:
    raise RuntimeError("JWT_SECRET is not set in .env")

logging.basicConfig(
    level=logging.INFO,
    format="%(message)s",
    handlers=[logging.StreamHandler()],
)
logger = logging.getLogger("http_access")

app = FastAPI(title="Guitar Effects Agent API")


@app.middleware("http")
async def log_requests(request: Request, call_next):
    start = time.perf_counter()
    response = await call_next(request)
    latency_ms = round((time.perf_counter() - start) * 1000, 2)
    logger.info(json.dumps({
        "timestamp": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "method": request.method,
        "endpoint": request.url.path,
        "status_code": response.status_code,
        "latency_ms": latency_ms,
    }))
    return response


# 確保 uploads 資料夾存在，避免新環境啟動時 StaticFiles 報錯
UPLOAD_DIR = os.getenv("UPLOAD_DIR", "uploads")
os.makedirs(UPLOAD_DIR, exist_ok=True)
# Only device images are public (the frontend shows them with <img>).
# Before: the whole uploads folder was public, so anyone who knew a file name
# could download a PDF another user uploaded. PDFs are read from disk by the
# backend and never need a public URL.
DEVICE_IMAGE_DIR = os.path.join(UPLOAD_DIR, "device_images")
os.makedirs(DEVICE_IMAGE_DIR, exist_ok=True)
app.mount("/static/device_images", StaticFiles(directory=DEVICE_IMAGE_DIR), name="device_images")

# 註冊各個 Router
app.include_router(auth_router)
app.include_router(users_router)
app.include_router(device_router)
app.include_router(google_router)
app.include_router(chat_router)
app.include_router(jobs_router)
if settings.ENABLE_ADMIN_ROUTES:
    app.include_router(admin_router)
    app.include_router(admin_eval_router)
app.include_router(conversations_router)
app.include_router(songs_router)

# CORS 設定：優先讀取環境變數 ALLOWED_ORIGINS（逗號分隔），本機開發時使用預設值
_default_origins = (
    "http://localhost:5173,"
    "http://127.0.0.1:5173,"
    "http://localhost:5174,"
    "http://127.0.0.1:5174"
)
origins = [
    o.strip()
    for o in os.getenv("ALLOWED_ORIGINS", _default_origins).split(",")
    if o.strip()
]
# Frontend address from settings (e.g. the deployed site) is always allowed
if settings.FRONTEND_URL:
    origins.append(settings.FRONTEND_URL)
origins = list(dict.fromkeys(origins))  # de-dupe -- FRONTEND_URL defaults to a value already in this list

app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
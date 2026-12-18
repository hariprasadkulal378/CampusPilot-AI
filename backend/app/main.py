from contextlib import asynccontextmanager
from typing import AsyncGenerator

from fastapi import FastAPI

from app.api.routes.auth import router as auth_router
from app.api.routes.attendance import router as attendance_router
from app.api.routes.academic import router as academic_router
from app.api.routes.multilingual import router as multilingual_router
from app.api.routes.classroom import router as classroom_router
from app.api.routes.coordinator import router as coordinator_router
from app.core.database import engine
from app.models import Base


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncGenerator[None, None]:
    Base.metadata.create_all(bind=engine)
    yield


app = FastAPI(
    title="CampusPilot AI API",
    description="Backend API for the CampusPilot AI campus management system.",
    version="0.1.0",
    lifespan=lifespan,
)

app.include_router(auth_router)
app.include_router(attendance_router)
app.include_router(academic_router)
app.include_router(multilingual_router)
app.include_router(classroom_router)
app.include_router(coordinator_router)


@app.get("/health", tags=["health"])
def health_check() -> dict[str, str]:
    return {"status": "ok"}

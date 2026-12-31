from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.routers import auth_router , medications_router , dashboard_router , supervisors_router, reports_router
from app.config import settings
from app.database import Base, engine
from app.models import User, Medication, DailyMedicationLog, DailyReport, Notification, SupervisorLink
from apscheduler.schedulers.background import BackgroundScheduler
from contextlib import asynccontextmanager
from app.services.scheduler import run_end_of_day_reports_job, run_reminders_job

scheduler = BackgroundScheduler(timezone="UTC")
# Create tables on startup (Phase 1 baseline)
Base.metadata.create_all(bind=engine)

app = FastAPI(title=settings.APP_NAME)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    enable_scheduler = os.getenv("ENABLE_SCHEDULER", "true").lower() == "true"
    if enable_scheduler:
        scheduler.add_job(run_reminders_job, "interval", minutes=1, id="reminders", replace_existing=True)
        scheduler.add_job(run_end_of_day_reports_job, "interval", minutes=1, id="eod_reports", replace_existing=True)
        scheduler.start()
    try:
        yield
    finally:
        if scheduler.running:
            scheduler.shutdown(wait=False)
app.include_router(auth_router.router)
app.include_router(medications_router.router)
app.include_router(dashboard_router.router)
app.include_router(supervisors_router.router)
app.include_router(reports_router.router)
@app.get("/health")
def health_check():
    return {"status": "ok", "service": settings.APP_NAME}

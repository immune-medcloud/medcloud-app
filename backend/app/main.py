import json
import logging
import sys
import time
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime

from fastapi import Depends, FastAPI, HTTPException, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import inspect, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, joinedload

from . import models, schedule, schemas
from .config import get_settings
from .database import Base, SessionLocal, engine, get_db

settings = get_settings()


# ---------- Logging estructurado (JSON a stdout) ----------
# CloudWatch Logs (awslogs) y Container Insights / Log Analytics (AKS)
# recogen stdout; en JSON se puede consultar por campo.
class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": datetime.now(UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "msg": record.getMessage(),
            "cloud": settings.cloud_provider,
            "region": settings.cloud_region,
        }
        payload.update(getattr(record, "extra_fields", {}))
        return json.dumps(payload)


handler = logging.StreamHandler(sys.stdout)
handler.setFormatter(JsonFormatter())
logging.basicConfig(level=settings.log_level, handlers=[handler], force=True)
log = logging.getLogger("medcloud")


def seed(db: Session) -> None:
    if db.scalar(select(models.Doctor.id).limit(1)):
        return
    db.add_all(
        [
            models.Doctor(full_name="Dra. Laura Gómez", specialty="Medicina general"),
            models.Doctor(full_name="Dr. Andrés Ruiz", specialty="Cardiología"),
            models.Doctor(full_name="Dra. Sofía Martín", specialty="Pediatría"),
        ]
    )
    db.commit()


def check_legacy_schema() -> None:
    """Falla al arrancar si la BD tiene la tabla 'appointments' provisional que
    creaban versiones antiguas de db-replication.yml (medcloud-infra). Sin esta
    comprobación, create_all la daría por buena y el error saldría al agendar."""
    insp = inspect(engine)
    if insp.has_table("appointments"):
        columns = {c["name"] for c in insp.get_columns("appointments")}
        if "doctor_id" not in columns:
            raise RuntimeError(
                "La tabla 'appointments' tiene el esquema provisional antiguo "
                "(patient_name, specialty...). Ejecuta db-replication.yml en "
                "medcloud-infra con la acción 'reset-legacy' y vuelve a desplegar."
            )


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Para el capstone basta create_all; en producción se usaría Alembic
    # ejecutado como Job de K8s / tarea one-off de ECS antes del rollout.
    check_legacy_schema()
    Base.metadata.create_all(bind=engine)
    if settings.seed_data:
        with SessionLocal() as db:
            seed(db)
    log.info("api started")
    yield


app = FastAPI(
    title="MedCloud API",
    version=settings.app_version,
    lifespan=lifespan,
    docs_url="/api/docs",
    openapi_url="/api/openapi.json",
)

if settings.cors_origins:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["*"],
        allow_headers=["*"],
    )


@app.middleware("http")
async def access_log(request: Request, call_next):
    start = time.perf_counter()
    response = await call_next(request)
    if not request.url.path.startswith("/health"):
        log.info(
            "request",
            extra={
                "extra_fields": {
                    "method": request.method,
                    "path": request.url.path,
                    "status": response.status_code,
                    "duration_ms": round((time.perf_counter() - start) * 1000, 2),
                }
            },
        )
    response.headers["X-Served-By"] = f"{settings.cloud_provider}/{settings.cloud_region}"
    return response


# ---------- Health checks ----------
# liveness: el proceso responde (no toca la BD, para no reiniciar pods
# en cascada si la BD cae). readiness: puede atender tráfico (sí toca la BD).
@app.get("/health/live", tags=["health"])
def live():
    return {"status": "ok"}


@app.get("/health/ready", tags=["health"])
def ready(response: Response):
    try:
        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        return {"status": "ready"}
    except Exception as exc:  # noqa: BLE001
        log.error("readiness failed: %s", exc)
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
        return {"status": "unavailable"}


@app.get("/api/info", tags=["meta"])
def info():
    return {
        "app": settings.app_name,
        "version": settings.app_version,
        "cloud": settings.cloud_provider,
        "region": settings.cloud_region,
        "schedule": schedule.describe(),
    }


# ---------- Médicos ----------
@app.get("/api/doctors", response_model=list[schemas.DoctorOut], tags=["doctors"])
def list_doctors(specialty: str | None = None, db: Session = Depends(get_db)):
    q = select(models.Doctor).order_by(models.Doctor.full_name)
    if specialty:
        q = q.where(models.Doctor.specialty == specialty)
    return db.scalars(q).all()


@app.post("/api/doctors", response_model=schemas.DoctorOut, status_code=201, tags=["doctors"])
def create_doctor(data: schemas.DoctorIn, db: Session = Depends(get_db)):
    doctor = models.Doctor(**data.model_dump())
    db.add(doctor)
    db.commit()
    db.refresh(doctor)
    return doctor


@app.get("/api/doctors/{doctor_id}/availability", tags=["doctors"])
def doctor_availability(doctor_id: int, day: date, db: Session = Depends(get_db)):
    """Turnos de 30 min de un médico para un día, marcando los ocupados."""
    if not db.get(models.Doctor, doctor_id):
        raise HTTPException(404, "Médico no encontrado")
    slots = schedule.slots_for_day(day)
    if not slots:
        return {"day": day, "work_day": False, "slots": []}
    taken = set(
        db.scalars(
            select(models.Appointment.scheduled_at).where(
                models.Appointment.doctor_id == doctor_id,
                models.Appointment.status == "scheduled",
                models.Appointment.scheduled_at >= slots[0],
                models.Appointment.scheduled_at <= slots[-1],
            )
        )
    )
    now = schedule.now_local()
    return {
        "day": day,
        "work_day": True,
        "slots": [
            {"start": s, "time": f"{s:%H:%M}", "available": s > now and s not in taken}
            for s in slots
        ],
    }


# ---------- Pacientes ----------
@app.get("/api/patients", response_model=list[schemas.PatientOut], tags=["patients"])
def list_patients(db: Session = Depends(get_db)):
    return db.scalars(select(models.Patient).order_by(models.Patient.full_name)).all()


@app.post("/api/patients", response_model=schemas.PatientOut, status_code=201, tags=["patients"])
def create_patient(data: schemas.PatientIn, db: Session = Depends(get_db)):
    patient = models.Patient(**data.model_dump())
    db.add(patient)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Ya existe un paciente con ese documento")
    db.refresh(patient)
    return patient


# ---------- Citas ----------
@app.get("/api/appointments", response_model=list[schemas.AppointmentOut], tags=["appointments"])
def list_appointments(doctor_id: int | None = None, db: Session = Depends(get_db)):
    q = (
        select(models.Appointment)
        .options(joinedload(models.Appointment.patient), joinedload(models.Appointment.doctor))
        .order_by(models.Appointment.scheduled_at)
    )
    if doctor_id:
        q = q.where(models.Appointment.doctor_id == doctor_id)
    return db.scalars(q).all()


@app.post(
    "/api/appointments", response_model=schemas.AppointmentOut, status_code=201, tags=["appointments"]
)
def create_appointment(data: schemas.AppointmentIn, db: Session = Depends(get_db)):
    if not db.get(models.Patient, data.patient_id):
        raise HTTPException(404, "Paciente no encontrado")
    if not db.get(models.Doctor, data.doctor_id):
        raise HTTPException(404, "Médico no encontrado")
    scheduled = schedule.to_local_naive(data.scheduled_at)
    error = schedule.slot_error(scheduled)
    if error:
        raise HTTPException(422, error)
    appt = models.Appointment(
        patient_id=data.patient_id,
        doctor_id=data.doctor_id,
        scheduled_at=scheduled,
        reason=data.reason,
    )
    db.add(appt)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "El médico ya tiene una cita en ese turno")
    db.refresh(appt)
    return db.get(models.Appointment, appt.id)


@app.patch(
    "/api/appointments/{appointment_id}/cancel",
    response_model=schemas.AppointmentOut,
    tags=["appointments"],
)
def cancel_appointment(appointment_id: int, db: Session = Depends(get_db)):
    appt = db.get(models.Appointment, appointment_id)
    if not appt:
        raise HTTPException(404, "Cita no encontrada")
    appt.status = "cancelled"
    db.commit()
    db.refresh(appt)
    return appt

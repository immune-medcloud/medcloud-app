"""Reglas de agenda de la clínica.

- Turnos de 30 minutos.
- Primer turno 07:00, último turno 16:30 (termina a las 17:00).
- Solo de lunes a viernes.
- Las horas son hora local de la clínica (CLINIC_TIMEZONE), no UTC:
  así una réplica en AWS us-east-1 y otra en Azure eastus2 aplican
  exactamente las mismas reglas.

Todos los valores se pueden cambiar por variables de entorno.
"""
import os
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

CLINIC_TZ = ZoneInfo(os.getenv("CLINIC_TIMEZONE", "Europe/Madrid"))
SLOT_MINUTES = int(os.getenv("SLOT_MINUTES", "30"))
FIRST_SLOT = time.fromisoformat(os.getenv("FIRST_SLOT", "07:00"))
LAST_SLOT = time.fromisoformat(os.getenv("LAST_SLOT", "16:30"))
# 0 = lunes ... 6 = domingo
WORK_DAYS = {int(d) for d in os.getenv("WORK_DAYS", "0,1,2,3,4").split(",")}

DAY_NAMES = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]


def now_local() -> datetime:
    """Hora actual de la clínica, sin tzinfo (igual que se guarda en la BD)."""
    return datetime.now(CLINIC_TZ).replace(tzinfo=None)


def to_local_naive(dt: datetime) -> datetime:
    """Si llega con zona horaria la convierte a hora de la clínica; si no, se
    asume que ya está en hora de la clínica (lo que envía un datetime-local)."""
    if dt.tzinfo is not None:
        dt = dt.astimezone(CLINIC_TZ).replace(tzinfo=None)
    return dt


def is_work_day(d: date) -> bool:
    return d.weekday() in WORK_DAYS


def slots_for_day(d: date) -> list[datetime]:
    """Todos los inicios de turno de un día (vacío si no es día hábil)."""
    if not is_work_day(d):
        return []
    slots = []
    current = datetime.combine(d, FIRST_SLOT)
    last = datetime.combine(d, LAST_SLOT)
    while current <= last:
        slots.append(current)
        current += timedelta(minutes=SLOT_MINUTES)
    return slots


def slot_error(dt: datetime) -> str | None:
    """Devuelve el motivo por el que dt no es un turno válido, o None."""
    if not is_work_day(dt.date()):
        return f"Solo se agenda de lunes a viernes (el {dt:%Y-%m-%d} es {DAY_NAMES[dt.weekday()]})"
    if dt.second or dt.microsecond or dt.minute % SLOT_MINUTES:
        return f"Las citas son en bloques de {SLOT_MINUTES} minutos (ej. 07:00, 07:30)"
    if not (FIRST_SLOT <= dt.time() <= LAST_SLOT):
        end = (datetime.combine(dt.date(), LAST_SLOT) + timedelta(minutes=SLOT_MINUTES)).time()
        return (
            f"Horario de atención: primer turno {FIRST_SLOT:%H:%M}, "
            f"último turno {LAST_SLOT:%H:%M}-{end:%H:%M}"
        )
    if dt <= now_local():
        return "La cita debe ser en el futuro"
    return None


def describe() -> dict:
    end = (datetime.combine(date.today(), LAST_SLOT) + timedelta(minutes=SLOT_MINUTES)).time()
    return {
        "timezone": str(CLINIC_TZ),
        "slot_minutes": SLOT_MINUTES,
        "first_slot": f"{FIRST_SLOT:%H:%M}",
        "last_slot": f"{LAST_SLOT:%H:%M}",
        "closes_at": f"{end:%H:%M}",
        "work_days": [DAY_NAMES[d] for d in sorted(WORK_DAYS)],
    }

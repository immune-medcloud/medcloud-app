import os
from datetime import date, datetime, timedelta

os.environ["DATABASE_URL"] = "sqlite:///./test.db"

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402


def next_weekday(weekday: int) -> date:
    """Próximo día con ese weekday (0=lunes) a partir de mañana."""
    d = date.today() + timedelta(days=1)
    while d.weekday() != weekday:
        d += timedelta(days=1)
    return d


def at(d: date, hhmm: str) -> str:
    return f"{d.isoformat()}T{hhmm}:00"


def setup(c):
    doctors = c.get("/api/doctors").json()
    p = c.post("/api/patients", json={"full_name": "Ana Pérez", "document_id": "1020",
                                      "email": "ana@example.com"})
    if p.status_code == 409:
        pid = c.get("/api/patients").json()[0]["id"]
    else:
        pid = p.json()["id"]
    return doctors[0]["id"], pid


def test_health_and_info():
    with TestClient(app) as c:
        assert c.get("/health/live").status_code == 200
        assert c.get("/health/ready").status_code == 200
        info = c.get("/api/info").json()
        assert info["schedule"]["first_slot"] == "07:00"
        assert info["schedule"]["last_slot"] == "16:30"
        assert info["schedule"]["closes_at"] == "17:00"


def test_booking_rules():
    with TestClient(app) as c:
        doc, pat = setup(c)
        monday, saturday = next_weekday(0), next_weekday(5)

        def book(when):
            return c.post("/api/appointments",
                          json={"patient_id": pat, "doctor_id": doc, "scheduled_at": when})

        # válidos: primer y último turno
        assert book(at(monday, "07:00")).status_code == 201
        assert book(at(monday, "16:30")).status_code == 201
        # duplicado
        assert book(at(monday, "07:00")).status_code == 409
        # fuera de horario / no múltiplo de 30 / fin de semana / pasado
        assert book(at(monday, "06:30")).status_code == 422
        assert book(at(monday, "17:00")).status_code == 422
        assert book(at(monday, "09:15")).status_code == 422
        assert book(at(saturday, "09:00")).status_code == 422
        assert book(at(next_weekday(6), "09:00")).status_code == 422
        assert book("2020-01-06T09:00:00").status_code == 422

        # cancelar libera el turno
        r = book(at(monday, "10:00"))
        assert r.status_code == 201
        c.patch(f"/api/appointments/{r.json()['id']}/cancel")
        assert book(at(monday, "10:00")).status_code == 201


def test_availability():
    with TestClient(app) as c:
        doc, _ = setup(c)
        tue = next_weekday(1)
        slots = c.get(f"/api/doctors/{doc}/availability", params={"day": tue.isoformat()}).json()["slots"]
        assert len(slots) == 20                      # 07:00 ... 16:30
        assert slots[0]["time"] == "07:00" and slots[-1]["time"] == "16:30"
        sat = c.get(f"/api/doctors/{doc}/availability",
                    params={"day": next_weekday(5).isoformat()}).json()
        assert sat["work_day"] is False and sat["slots"] == []


def test_legacy_schema_is_rejected(tmp_path, monkeypatch):
    """La tabla provisional de medcloud-infra debe detener el arranque con un mensaje claro."""
    import pytest
    from sqlalchemy import create_engine, text

    from app import main

    legacy = create_engine(f"sqlite:///{tmp_path}/legacy.db")
    with legacy.begin() as conn:
        conn.execute(text("CREATE TABLE appointments (id INTEGER PRIMARY KEY, patient_name TEXT, specialty TEXT)"))
    monkeypatch.setattr(main, "engine", legacy)
    with pytest.raises(RuntimeError, match="reset-legacy"):
        main.check_legacy_schema()

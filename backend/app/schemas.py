from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field


class DoctorIn(BaseModel):
    full_name: str = Field(min_length=3, max_length=120)
    specialty: str = Field(min_length=3, max_length=80)


class DoctorOut(DoctorIn):
    model_config = ConfigDict(from_attributes=True)
    id: int


class PatientIn(BaseModel):
    full_name: str = Field(min_length=3, max_length=120)
    document_id: str = Field(min_length=4, max_length=30)
    email: EmailStr
    phone: str | None = None


class PatientOut(PatientIn):
    model_config = ConfigDict(from_attributes=True)
    id: int


class AppointmentIn(BaseModel):
    patient_id: int
    doctor_id: int
    scheduled_at: datetime
    reason: str | None = Field(default=None, max_length=255)


class AppointmentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    scheduled_at: datetime
    reason: str | None
    status: str
    patient: PatientOut
    doctor: DoctorOut

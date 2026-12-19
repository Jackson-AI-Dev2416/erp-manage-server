from datetime import date, datetime
from uuid import UUID

from pydantic import BaseModel, Field, field_validator


class FamilyMemberInput(BaseModel):
    relation: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=128)
    birth_date: date | None = None
    job_title: str | None = Field(default=None, max_length=256)

    @field_validator("relation", "name", "job_title", mode="before")
    @classmethod
    def strip_strings(cls, v: object) -> object:
        if isinstance(v, str):
            s = v.strip()
            return s if s else None
        return v


class FamilyMemberResponse(BaseModel):
    id: str
    relation: str
    name: str
    birth_date: date | None
    job_title: str | None


class EmployeeProfileCreate(BaseModel):
    user_id: UUID
    display_name: str | None = Field(default=None, max_length=128)
    gender: str = Field(min_length=1, max_length=16)
    hire_date: date
    birth_date: date
    blood_type: str | None = Field(default=None, max_length=8)
    height_cm: str | None = Field(default=None, max_length=16)
    weight_kg: str | None = Field(default=None, max_length=16)
    home_address: str | None = Field(default=None, max_length=2000)
    phone_1: str | None = Field(default=None, max_length=64)
    phone_2: str | None = Field(default=None, max_length=64)
    phone_3: str | None = Field(default=None, max_length=64)
    hobby: str | None = Field(default=None, max_length=256)
    disease_relation: str | None = Field(default=None, max_length=512)
    notes: str | None = Field(default=None, max_length=4000)
    family_members: list[FamilyMemberInput] = Field(default_factory=list)
    major: str | None = Field(default=None, max_length=256)
    skills: str | None = Field(default=None, max_length=512)
    display_order: int | None = Field(default=None, ge=1)

    @field_validator(
        "blood_type",
        "height_cm",
        "weight_kg",
        "home_address",
        "phone_1",
        "phone_2",
        "phone_3",
        "hobby",
        "disease_relation",
        "notes",
        "display_name",
        mode="before",
    )
    @classmethod
    def strip_optional_strings(cls, v: object) -> object:
        if isinstance(v, str):
            s = v.strip()
            return s if s else None
        return v


class EmployeeProfileUpdate(BaseModel):
    display_name: str | None = Field(default=None, max_length=128)
    gender: str | None = Field(default=None, max_length=16)
    hire_date: date | None = None
    birth_date: date | None = None
    blood_type: str | None = Field(default=None, max_length=8)
    height_cm: str | None = Field(default=None, max_length=16)
    weight_kg: str | None = Field(default=None, max_length=16)
    home_address: str | None = Field(default=None, max_length=2000)
    phone_1: str | None = Field(default=None, max_length=64)
    phone_2: str | None = Field(default=None, max_length=64)
    phone_3: str | None = Field(default=None, max_length=64)
    hobby: str | None = Field(default=None, max_length=256)
    disease_relation: str | None = Field(default=None, max_length=512)
    notes: str | None = Field(default=None, max_length=4000)
    family_members: list[FamilyMemberInput] | None = None
    major: str | None = Field(default=None, max_length=256)
    skills: str | None = Field(default=None, max_length=512)
    display_order: int | None = Field(default=None, ge=1)
    login_id: str | None = Field(default=None, max_length=64)

    @field_validator(
        "gender",
        "blood_type",
        "height_cm",
        "weight_kg",
        "home_address",
        "phone_1",
        "phone_2",
        "phone_3",
        "hobby",
        "disease_relation",
        "notes",
        "display_name",
        "login_id",
        mode="before",
    )
    @classmethod
    def strip_optional_strings(cls, v: object) -> object:
        if isinstance(v, str):
            s = v.strip()
            return s if s else None
        return v


class AccountCandidate(BaseModel):
    id: str
    login_id: str
    display_name: str
    is_active: bool


class EmployeeProfileResponse(BaseModel):
    id: str
    user_id: str
    display_name: str
    login_id: str
    role: str
    is_active: bool
    gender: str | None
    hire_date: date | None
    birth_date: date | None = None
    blood_type: str | None = None
    height_cm: str | None = None
    weight_kg: str | None = None
    home_address: str | None = None
    phone_1: str | None = None
    phone_2: str | None = None
    phone_3: str | None = None
    hobby: str | None = None
    disease_relation: str | None = None
    notes: str | None = None
    family_members: list[FamilyMemberResponse] = Field(default_factory=list)
    major: str | None
    skills: str | None
    display_order: int
    created_at: datetime
    updated_at: datetime


class EmployeeNextDisplayOrderResponse(BaseModel):
    next: int

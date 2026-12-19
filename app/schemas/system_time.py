from pydantic import BaseModel, Field


class SystemTimeResponse(BaseModel):
    utc: str
    company_timezone: str
    company_local: str


class CompanyTimezoneResponse(BaseModel):
    company_timezone: str


class CompanyTimezoneUpdate(BaseModel):
    company_timezone: str = Field(min_length=1, max_length=64)


class TimezoneListResponse(BaseModel):
    timezones: list[str]

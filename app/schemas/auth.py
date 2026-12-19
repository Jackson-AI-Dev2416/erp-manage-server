from pydantic import BaseModel, Field


class LoginRequest(BaseModel):
    login_id: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)


class UserMeResponse(BaseModel):
    id: str
    login_id: str
    display_name: str
    role: str
    mfa_complete: bool = True
    must_change_password: bool = False


class CsrfResponse(BaseModel):
    csrf_token: str

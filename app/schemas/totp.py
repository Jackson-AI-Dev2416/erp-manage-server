from pydantic import BaseModel, Field


class TotpSetupBeginRequest(BaseModel):
    password: str = Field(min_length=1, max_length=256)


class TotpSetupBeginResponse(BaseModel):
    secret: str
    otpauth_uri: str


class TotpCodeRequest(BaseModel):
    code: str = Field(min_length=6, max_length=16)


class TotpSetupConfirmRequest(BaseModel):
    code: str = Field(min_length=6, max_length=16)


class TotpSetupConfirmResponse(BaseModel):
    recovery_codes: list[str]


class TotpDisableRequest(BaseModel):
    password: str
    code: str = Field(min_length=6, max_length=16)


class TotpRegenerateRequest(BaseModel):
    password: str
    code: str = Field(min_length=6, max_length=16)


class TotpRegenerateResponse(BaseModel):
    recovery_codes: list[str]

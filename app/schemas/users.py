from pydantic import BaseModel, Field

from app.models.user import UserRole


class UserListItem(BaseModel):
    id: str
    login_id: str
    display_name: str
    role: str
    is_active: bool


class CreateUserRequest(BaseModel):
    login_id: str = Field(min_length=2, max_length=64)
    display_name: str = Field(min_length=1, max_length=128)
    password: str | None = Field(default=None, min_length=8, max_length=256)
    role: UserRole


class UpdateUserRequest(BaseModel):
    display_name: str | None = Field(default=None, max_length=128)
    role: UserRole | None = None
    is_active: bool | None = None


class ResetPasswordRequest(BaseModel):
    new_password: str | None = Field(default=None, min_length=8, max_length=256)


class ChangePasswordRequest(BaseModel):
    current_password: str | None = Field(default=None, max_length=256)
    new_password: str = Field(min_length=8, max_length=256)

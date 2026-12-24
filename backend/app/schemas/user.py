"""账号相关的请求和响应结构。"""

from pydantic import BaseModel, ConfigDict, Field, field_validator

ROLES = ("employee", "finance", "admin")
MIN_QUOTA_BYTES = 100 * 1024 * 1024


class UserPublic(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    username: str
    name: str
    department: str | None = None
    job_title: str | None = None
    role: str
    storage_quota_bytes: int
    storage_used_bytes: int
    must_change_password: bool  # 为真时前端直接跳到改密码页


class UserWithStats(UserPublic):
    """后台账号列表里的一行：比别处多一个启用状态和发票数。"""

    is_active: bool = True
    invoice_count: int = 0


class UserCreate(BaseModel):
    username: str = Field(min_length=2, max_length=64, pattern=r"^[A-Za-z0-9._@-]+$")
    password: str = Field(min_length=8, max_length=128)
    name: str = Field(min_length=1, max_length=64)
    department: str | None = Field(default=None, max_length=64)
    job_title: str | None = Field(default=None, max_length=64)
    role: str = "employee"
    storage_quota_bytes: int = Field(default=1_073_741_824, ge=MIN_QUOTA_BYTES)

    @field_validator("username")
    @classmethod
    def _lower(cls, v: str) -> str:
        return v.lower()

    @field_validator("role")
    @classmethod
    def _role(cls, v: str) -> str:
        if v not in ROLES:
            raise ValueError("角色只能是 employee、finance、admin")
        return v


class UserUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=64)
    department: str | None = Field(default=None, max_length=64)
    job_title: str | None = Field(default=None, max_length=64)
    role: str | None = None
    storage_quota_bytes: int | None = Field(default=None, ge=MIN_QUOTA_BYTES)
    is_active: bool | None = None

    @field_validator("role")
    @classmethod
    def _role(cls, v: str | None) -> str | None:
        if v is not None and v not in ROLES:
            raise ValueError("角色只能是 employee、finance、admin")
        return v


class PasswordReset(BaseModel):
    new_password: str = Field(min_length=8, max_length=128)

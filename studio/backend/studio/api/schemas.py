"""Request bodies."""

from typing import Literal

from pydantic import BaseModel, EmailStr, Field


class RegisterIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=256)
    display_name: str = Field(default="", max_length=80)
    invite_code: str | None = Field(default=None, max_length=100)


class LoginIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=256)


class TokenIn(BaseModel):
    token: str = Field(min_length=10, max_length=200)


class EmailIn(BaseModel):
    email: EmailStr


class ResetConfirmIn(BaseModel):
    token: str = Field(min_length=10, max_length=200)
    new_password: str = Field(min_length=1, max_length=256)


class ProfileIn(BaseModel):
    display_name: str = Field(max_length=80)


class ChangePasswordIn(BaseModel):
    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=1, max_length=256)


class ProjectSettingsIn(BaseModel):
    deps: list[str] | None = None
    o3: bool | None = None
    const_eval: bool | None = None
    axioms: list[str] | None = None


class ProjectCreateIn(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    kind: Literal["binary", "library"] = "binary"
    template_id: str | None = Field(default=None, max_length=80)


class ProjectUpdateIn(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    crate_name: str | None = Field(default=None, max_length=48)
    toolchain_version: str | None = Field(default=None, max_length=80)
    settings: ProjectSettingsIn | None = None


class FileWriteIn(BaseModel):
    content: str = Field(max_length=2 * 1024 * 1024)
    # If given, the save is refused when the stored file has changed since the editor loaded it.
    base_sha256: str | None = Field(default=None, max_length=64)


class PathIn(BaseModel):
    path: str = Field(min_length=1, max_length=240)


class RenameIn(BaseModel):
    from_path: str = Field(min_length=1, max_length=240)
    to_path: str = Field(min_length=1, max_length=240)


class CheckpointIn(BaseModel):
    label: str = Field(default="", max_length=120)


class BuildIn(BaseModel):
    mode: Literal["verified", "unproved"] = "verified"


class RunIn(BaseModel):
    build_id: str | None = Field(default=None, max_length=32)
    stdin: str = Field(default="", max_length=256 * 1024)


class ToolchainIn(BaseModel):
    manifest: dict
    make_default: bool = False


class InviteIn(BaseModel):
    days_valid: int = Field(default=14, ge=1, le=365)

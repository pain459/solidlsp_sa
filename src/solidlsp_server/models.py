# SPDX-License-Identifier: LicenseRef-MITNC-1.0

"""Pydantic request/response models for the REST surface."""

from pydantic import BaseModel, Field


class CreateSessionRequest(BaseModel):
    workspace: str = Field(min_length=1, description="Absolute path to the repository or snapshot directory")
    language: str = Field(min_length=1, description="LanguageServerId key, e.g. 'msl', 'python', 'typescript'")


class SessionInfo(BaseModel):
    session_id: str
    workspace: str
    language: str
    created_at: float
    last_used: float
    idle_for_s: float


class FileQuery(BaseModel):
    file_path: str = Field(min_length=1, description="Workspace-relative file path")


class PositionQuery(BaseModel):
    """LSP-native coordinates: line and column are 0-based."""

    file_path: str = Field(min_length=1, description="Workspace-relative file path")
    line: int = Field(ge=0, description="0-based LSP line number")
    column: int = Field(ge=0, description="0-based LSP column number")


class WarmItem(BaseModel):
    workspace: str = Field(min_length=1, description="Absolute path to the repository or snapshot directory")
    language: str = Field(min_length=1, description="LanguageServerId key, e.g. 'msl'")


class WarmRequest(BaseModel):
    """Batch warm pre-allocation: sessions are created for every item that fits
    under the session cap; per-item results are returned (cap failures are explicit)."""

    items: list[WarmItem] = Field(min_length=1)
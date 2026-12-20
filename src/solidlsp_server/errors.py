# SPDX-License-Identifier: LicenseRef-MITNC-1.0

"""Typed error hierarchy. Every failure is explicit - no silent downgrades."""


class SolidlspServerException(Exception):
    """Base error; maps to an HTTP JSON error envelope."""

    status_code = 500
    error_name = "internal_error"

    def __init__(self, message: str, details: dict | None = None):
        super().__init__(message)
        self.message = message
        self.details = details or {}


class InvalidRequestError(SolidlspServerException):
    status_code = 400
    error_name = "invalid_request"


class WorkspaceNotAllowedError(SolidlspServerException):
    status_code = 403
    error_name = "workspace_not_allowed"


class AuthenticationError(SolidlspServerException):
    status_code = 401
    error_name = "unauthorized"


class SessionNotFoundError(SolidlspServerException):
    status_code = 404
    error_name = "session_not_found"


class SessionLimitExceededError(SolidlspServerException):
    status_code = 503
    error_name = "session_limit_exceeded"
"""Shared API error type; safe for the room-only engine to import."""


class APIError(ValueError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status

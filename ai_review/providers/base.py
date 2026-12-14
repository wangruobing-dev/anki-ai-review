"""Errors surfaced to the UI without leaking provider response bodies."""

class ProviderError(Exception):
    def __init__(self, code: str):
        self.code = code
        super().__init__(code)

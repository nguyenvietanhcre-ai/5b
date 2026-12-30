"""Keep the pure game rules importable without the account/database platform.

The existing admission/HTTP methods still resolve the original account API on
demand. Isolated room reducers only require the identical shared error class.
"""
from .api_errors import APIError


class AccountAPI:
    APIError = APIError

    def __getattr__(self, name):
        from . import platform_api
        return getattr(platform_api, name)


api = AccountAPI()

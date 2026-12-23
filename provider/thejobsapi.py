from typing import Any

from dify_plugin import ToolProvider
from dify_plugin.errors.tool import ToolProviderCredentialValidationError

from thejobsapi_client import TheJobsApiClient, TheJobsApiError


class TheJobsApiProvider(ToolProvider):
    def _validate_credentials(self, credentials: dict[str, Any]) -> None:
        """Check the key with ``GET /v1/stats``: one request, no job records."""
        try:
            with TheJobsApiClient(credentials.get("api_key")) as client:
                client.check_key()
        except TheJobsApiError as error:
            # 403: the plan may not include the default country; the key itself is good.
            if error.key_accepted or error.status == 403:
                return
            raise ToolProviderCredentialValidationError(str(error)) from None

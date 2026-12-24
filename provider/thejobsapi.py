from typing import Any

from dify_plugin import ToolProvider
from dify_plugin.errors.tool import ToolProviderCredentialValidationError

from thejobsapi_client import TheJobsApiClient, TheJobsApiError
from thejobsapi_client.client import sample_access


class TheJobsApiProvider(ToolProvider):
    def _validate_credentials(self, credentials: dict[str, Any]) -> None:
        """Validate the selected connection on its own endpoint."""
        try:
            sample = sample_access(credentials)
            with TheJobsApiClient(credentials.get("api_key"), sample=sample) as client:
                client.check_key()
        except TheJobsApiError as error:
            # 403: the plan may not include the default country; the key itself is good.
            if credentials.get("access") != "sample" and (error.key_accepted or error.status == 403):
                return
            raise ToolProviderCredentialValidationError(str(error)) from None

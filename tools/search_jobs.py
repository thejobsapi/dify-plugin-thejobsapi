from collections.abc import Generator
from typing import Any

from dify_plugin import Tool
from dify_plugin.entities.tool import ToolInvokeMessage

from thejobsapi_client import TheJobsApiClient, TheJobsApiError, build_query, render_summary, run_search


class SearchJobsTool(Tool):
    def _invoke(self, tool_parameters: dict[str, Any]) -> Generator[ToolInvokeMessage, None, None]:
        try:
            request = build_query(tool_parameters)
            with TheJobsApiClient(self.runtime.credentials.get("api_key")) as client:
                result = run_search(client, request)
        except TheJobsApiError as error:
            raise ValueError(str(error)) from None
        yield self.create_json_message(result)
        yield self.create_text_message(render_summary(result))

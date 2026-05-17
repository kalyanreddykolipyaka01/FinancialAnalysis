import logging

import httpx

from agent_platform.config import Settings, get_settings
from agent_platform.models import CompletionRequest, CompletionResponse

logger = logging.getLogger(__name__)


class LLMGatewayClient:
    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()

    def complete(self, request: CompletionRequest) -> CompletionResponse:
        url = f"{self.settings.llm_gateway_url.rstrip('/')}/complete"
        with httpx.Client(timeout=self.settings.request_timeout_seconds) as client:
            response = client.post(url, json=request.model_dump())
            response.raise_for_status()
            payload = response.json()
        logger.info("llm gateway call complete", extra={"_provider": payload.get("provider")})
        return CompletionResponse(**payload)

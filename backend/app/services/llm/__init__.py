from app.core.config import settings
from app.services.llm.aitunnel import AITunnelProvider
from app.services.llm.mock import MockProvider
from app.services.llm.provider import LLMProvider

_provider: LLMProvider | None = None


def get_provider() -> LLMProvider:
    """Возвращает провайдер: AITunnel при наличии ключа, иначе mock.

    Требуется перезапуск после установки AITUNNEL_API_KEY.
    """
    global _provider
    if _provider is None:
        if settings.aitunnel_api_key:
            _provider = AITunnelProvider(settings.aitunnel_base_url, settings.aitunnel_api_key)
        else:
            _provider = MockProvider()
    return _provider

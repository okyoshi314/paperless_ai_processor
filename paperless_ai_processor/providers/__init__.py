from .base import BaseProvider, ProviderResult
from .infomaniak_ai import InfomaniakProvider
from .local_llama import LocalLlamaProvider
from .openai_chatgpt import OpenAIProvider

PROVIDERS = {
    LocalLlamaProvider.name: LocalLlamaProvider,
    InfomaniakProvider.name: InfomaniakProvider,
    OpenAIProvider.name: OpenAIProvider,
}

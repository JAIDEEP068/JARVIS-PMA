from abc import ABC, abstractmethod
from typing import List, Dict, Any, AsyncIterator


class ProviderInterface(ABC):
    @abstractmethod
    async def health(self) -> bool:
        ...

    @abstractmethod
    async def list_models(self) -> List[str]:
        ...

    @abstractmethod
    async def chat(self, messages: List[Dict[str, str]], model: str, stream: bool = False) -> Any:
        ...

    @abstractmethod
    def cancel(self):
        ...

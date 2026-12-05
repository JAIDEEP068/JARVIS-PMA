from models.omniroute_provider import OmniRouteProvider


class ModelDiscovery:
    def __init__(self, provider: OmniRouteProvider):
        self.provider = provider

    async def discover(self):
        return await self.provider.list_models()

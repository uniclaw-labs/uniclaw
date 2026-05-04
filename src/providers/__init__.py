"""Vehicle providers package.

Providers are imported lazily in main.py to avoid pulling in heavy
dependencies (aiohttp, bimmer_connected, etc.) when they aren't needed.
Only the always-available providers are eagerly imported here.
"""

from .demo.provider import DemoProvider
from .kia.adapter import KiaProvider

__all__ = [
    "DemoProvider",
    "KiaProvider",
]


def __getattr__(name: str):
    """Lazy-import providers on first access."""
    _lazy = {
        "AudiProvider": ".audi.adapter",
        "BmwProvider": ".bmw.adapter",
        "BydProvider": ".byd.adapter",
        "CupraProvider": ".cupra.adapter",
        "FordProvider": ".ford.adapter",
        "HondaProvider": ".honda.adapter",
        "HyundaiKiaProvider": ".hyundai_kia.adapter",
        "JlrProvider": ".jlr.adapter",
        "LucidProvider": ".lucid.adapter",
        "MazdaProvider": ".mazda.adapter",
        "MercedesProvider": ".mercedes.adapter",
        "NioProvider": ".nio.adapter",
        "NissanProvider": ".nissan.adapter",
        "OnStarProvider": ".onstar.adapter",
        "PolestarProvider": ".polestar.adapter",
        "PorscheProvider": ".porsche.adapter",
        "RenaultProvider": ".renault.adapter",
        "RivianProvider": ".rivian.adapter",
        "SeatProvider": ".seat.adapter",
        "SkodaProvider": ".skoda.adapter",
        "StellantisProvider": ".stellantis.adapter",
        "SubaruProvider": ".subaru.adapter",
        "TeslaProvider": ".tesla.adapter",
        "ToyotaProvider": ".toyota.adapter",
        "VolkswagenProvider": ".volkswagen.adapter",
        "VolvoProvider": ".volvo.adapter",
        "XpengProvider": ".xpeng.adapter",
    }
    if name in _lazy:
        import importlib

        module = importlib.import_module(_lazy[name], __package__)
        return getattr(module, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

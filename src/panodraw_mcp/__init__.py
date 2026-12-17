"""Local electrical schematic authoring and review."""

from importlib.metadata import PackageNotFoundError, version

try:
    __version__ = version("panodraw-mcp")
except PackageNotFoundError:
    __version__ = "uninstalled"

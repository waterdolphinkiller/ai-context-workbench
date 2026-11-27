"""AI Context Workbench (ContextForge) — Local-first AI Context Preparation Studio."""

__version__ = "3.7.0"
__app_name__ = "ContextForge"

from contextforge.models import (
    BlockType,
    ContentBlock,
    ContextChunk,
    ContextPackManifest,
    Project,
    Provenance,
    SourceRecord,
    SourceType,
)

__all__ = [
    "__version__",
    "__app_name__",
    "BlockType",
    "ContentBlock",
    "ContextChunk",
    "ContextPackManifest",
    "Project",
    "Provenance",
    "SourceRecord",
    "SourceType",
]

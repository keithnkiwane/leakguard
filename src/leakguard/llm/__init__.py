"""Phase 3: provider-agnostic LLM layer. The LLM only explains findings and drafts tickets; it never decides what is a leak."""
from .base import LLMResult, get_provider  # noqa: F401

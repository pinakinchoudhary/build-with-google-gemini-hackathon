"""P1/P2 field tools registered with the voice agent."""
from .knowledge import KNOWLEDGE_TOOLS
from .schemes import SCHEME_TOOLS
from .wearable_tools import WEARABLE_TOOLS

EXTRA_TOOLS: list = [*SCHEME_TOOLS, *KNOWLEDGE_TOOLS, *WEARABLE_TOOLS]

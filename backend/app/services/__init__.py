import sys
from ..chatbot import ChatbotService
from .inventory import available_quantity, find_stock, release, reserve
from .orders import build_order
import app.chatbot as _chatbot_pkg

# Backward-compatibility alias for anything importing app.services.chatbot
sys.modules.setdefault('app.services.chatbot', _chatbot_pkg)
if hasattr(_chatbot_pkg, 'security'):
    # pyrefly: ignore [implicit-import]
    sys.modules.setdefault('app.services.chatbot.security', _chatbot_pkg.security)
if hasattr(_chatbot_pkg, 'service'):
    sys.modules.setdefault('app.services.chatbot.service', _chatbot_pkg.service)
if hasattr(_chatbot_pkg, 'tools'):
    # pyrefly: ignore [implicit-import]
    sys.modules.setdefault('app.services.chatbot.tools', _chatbot_pkg.tools)
if hasattr(_chatbot_pkg, 'prompts'):
    # pyrefly: ignore [implicit-import]
    sys.modules.setdefault('app.services.chatbot.prompts', _chatbot_pkg.prompts)

__all__ = [
    'ChatbotService',
    'available_quantity',
    'build_order',
    'find_stock',
    'release',
    'reserve',
]
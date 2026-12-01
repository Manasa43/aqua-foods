"""AquaFoods backend package."""
import os
import sys
from pathlib import Path

# Consolidate all compiled bytecode into one single cache directory instead of per-folder __pycache__
_backend_dir = Path(__file__).resolve().parent.parent
_cache_dir = _backend_dir / '.pycache'
sys.pycache_prefix = str(_cache_dir)
os.environ.setdefault('PYTHONPYCACHEPREFIX', str(_cache_dir))

from .api.routes import (
    app,
    get_connection,
    initialize_database,
    load_master_data,
    persist_runtime_data,
    refresh_runtime_data,
    save_master_data,
)

__all__ = [
    'app',
    'get_connection',
    'initialize_database',
    'load_master_data',
    'save_master_data',
    'refresh_runtime_data',
    'persist_runtime_data',
]

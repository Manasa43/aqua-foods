import os
import sys
from pathlib import Path

# Consolidate all compiled bytecode into one single cache directory instead of per-folder __pycache__
_cache_dir = Path(__file__).resolve().parent.parent / '.pycache'
sys.pycache_prefix = str(_cache_dir)
os.environ.setdefault('PYTHONPYCACHEPREFIX', str(_cache_dir))

from .api.routes import app

__all__ = ['app']


if __name__ == '__main__':
    reloader = os.getenv('FLASK_USE_RELOADER', 'true').lower() in {'true', '1'}
    app.run(host='0.0.0.0', port=5000, debug=False, use_reloader=reloader)

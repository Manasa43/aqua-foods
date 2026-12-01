"""Load explicitly approved business documents, never arbitrary workspace files."""
from pathlib import Path
from .security import sanitize_business_data

KNOWLEDGE_DIR = Path(__file__).with_name('knowledge')


def get_approved_documents(user_context):
    if not user_context:
        return []
    shared = user_context.get('shared_application_access') is True
    if not shared and user_context.get('authenticated') is not True:
        return []
    allowed = user_context.get('document_ids', [])
    if not isinstance(allowed, (list, tuple, set)):
        allowed = []
    root = KNOWLEDGE_DIR.resolve()
    documents = []
    for path in sorted(root.glob('*.md')):
        if path.resolve().parent != root or path.is_symlink():
            continue
        if not shared and path.name not in allowed:
            continue
        content = path.read_text(encoding='utf-8')
        # Sanitize individual paragraphs so one suspicious passage does not
        # discard all of the approved document's useful business information.
        content = '\n\n'.join(sanitize_business_data(p) for p in content.split('\n\n'))
        documents.append({'document_id': path.name, 'content': content})
    return documents

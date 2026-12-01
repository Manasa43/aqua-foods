"""Chat request and payload validation schemas."""


class ChatValidationError(ValueError):
    """Raised when chat request payload is malformed or invalid."""
    pass


def parse_chat_payload(payload):
    """
    Validate and extract message and history from incoming chat payload.

    Args:
        payload (dict): Parsed JSON body

    Returns:
        tuple[str, list]: (message, history)

    Raises:
        ChatValidationError: If payload is invalid
    """
    if not isinstance(payload, dict):
        raise ChatValidationError('Request body must be a JSON object')

    message = payload.get('message', '')
    if not isinstance(message, str):
        raise ChatValidationError('Field "message" must be a string')

    if len(message) > 8000:
        raise ChatValidationError('Message must be at most 8000 characters')

    history = payload.get('history', [])
    if not isinstance(history, list):
        raise ChatValidationError('Field "history" must be a list of message objects')

    if len(history) > 24:
        raise ChatValidationError('History must contain at most 24 messages')
    validated_history = []
    for item in history:
        if (not isinstance(item, dict)
                or item.get('role') not in {'user', 'assistant', 'model'}
                or not isinstance(item.get('content'), str)):
            raise ChatValidationError('History requires user or assistant roles and string content')
        if len(item['content']) > 16000:
            raise ChatValidationError('History message is too long')
        if isinstance(item, dict) and 'role' in item and 'content' in item:
            validated_history.append({
                'role': str(item['role']),
                'content': str(item['content'])
            })

    return message.strip(), validated_history

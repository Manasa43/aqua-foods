"""Flask API routes for the AquaFoods AI chatbot."""

import logging
from flask import Blueprint, jsonify, request, g, current_app
from ..schemas.chat import ChatValidationError, parse_chat_payload
from ..chatbot.service import ChatbotService, GeminiUnavailableError

logger = logging.getLogger('abc_seafoods.api.chat')
chatbot_bp = Blueprint('chatbot', __name__)


@chatbot_bp.post('/api/chat')
def chat():
    """
    Handle natural language inquiries regarding AquaFoods operations.

    Request Body:
        {
            "message": "How much inventory do we have?",
            "history": [{"role": "user", "content": "..."}, {"role": "assistant", "content": "..."}]
        }

    Response:
        {
            "response": "..."
        }
    """
    try:
        payload = request.get_json(silent=True)

        try:
            message, history = parse_chat_payload(payload)
        except ChatValidationError as val_err:
            return jsonify({'response': str(val_err)}), 400

        from ..services.auth import get_authenticated_user
        user = get_authenticated_user()
        context = getattr(g, 'chat_user_context', None)
        if context is None:
            if user:
                context = {'user_id': user['id'], 'role': user['role'], 'authenticated': True, 'shared_application_access': True}
            elif current_app.config.get('CHAT_DATA_ACCESS') == 'shared':
                context = {'shared_application_access': True}
        result = ChatbotService.process_message(
            message=message,
            history=history,
            user_context=context,
        )

        return jsonify(result), 200

    except GeminiUnavailableError as error:
        return jsonify({'response': str(error), 'error_code': error.code}), 503
    except Exception as error:
        logger.error('Chat processing error: %s', type(error).__name__)
        return jsonify({
            'response': 'An error occurred while processing your request. Please try again later.'
        }), 500

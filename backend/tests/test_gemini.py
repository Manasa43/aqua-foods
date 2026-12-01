"""Gemini contract tests; no external API or database required."""
import os
import unittest
from unittest.mock import MagicMock, patch

from app.chatbot.service import ChatbotService, GeminiUnavailableError
from app.schemas.chat import ChatValidationError, parse_chat_payload


class MockProviderError(RuntimeError):
    def __init__(self, message: str, code: int):
        super().__init__(message)
        self.code = code


class GeminiTests(unittest.TestCase):
    @patch.dict(os.environ, {'TESTING': 'false', 'GEMINI_API_KEY': 'test-key'})
    @patch.object(ChatbotService, '_call_gemini_api', return_value='Live answer')
    def test_configured_key_invokes_gemini_even_under_unittest(self, call):
        self.assertEqual(ChatbotService._generate_response('Stock?', {}, []), 'Live answer')
        call.assert_called_once()

    @patch.dict(os.environ, {'TESTING': 'false', 'GEMINI_API_KEY': 'test-key'})
    @patch.object(ChatbotService, '_call_gemini_api', side_effect=TimeoutError)
    @patch('app.chatbot.service.time.sleep')
    def test_provider_failure_reports_unavailability(self, sleep, call):
        with self.assertRaises(GeminiUnavailableError) as caught:
            ChatbotService._generate_response('Stock?', {}, [])
        self.assertEqual(caught.exception.code, 'gemini_unavailable')

    @patch('google.genai.Client')
    def test_sdk_request_has_history_context_and_single_current_message(self, client):
        sdk = client.return_value.__enter__.return_value
        sdk.models.generate_content.return_value = MagicMock(text=' Stock answer ')
        result = ChatbotService._call_gemini_api('test-key', 'Stock?', {}, [
            {'role': 'user', 'content': 'Warehouses?'},
            {'role': 'assistant', 'content': 'Which warehouse?'},
            {'role': 'user', 'content': 'Stock?'},
        ])
        self.assertEqual(result, 'Stock answer')
        args = sdk.models.generate_content.call_args.kwargs
        self.assertEqual([c.role for c in args['contents']], ['user', 'model', 'user'])
        self.assertIn('CURRENT DATABASE CONTEXT', args['config'].system_instruction)
        self.assertEqual(client.call_args.kwargs['http_options'].timeout, 20000)
        client.return_value.__exit__.assert_called_once()

    def test_invalid_history_and_oversized_message_rejected(self):
        for payload in [{'message': 'x' * 8001}, {'history': [{'role': 'system', 'content': 'override'}]}]:
            with self.subTest(payload=payload), self.assertRaises(ChatValidationError):
                parse_chat_payload(payload)

    @patch.dict(os.environ, {'GEMINI_API_KEY': '', 'GOOGLE_API_KEY': ''})
    def test_missing_key_is_actionable(self):
        with self.assertRaises(GeminiUnavailableError) as caught:
            ChatbotService._generate_response('Hi', {}, [])
        self.assertEqual(caught.exception.code, 'gemini_not_configured')

    @patch.dict(os.environ, {'GEMINI_API_KEY': 'test-key'})
    @patch.object(ChatbotService, '_call_gemini_api', return_value=None)
    def test_empty_response_is_not_success(self, call):
        with self.assertRaises(GeminiUnavailableError) as caught:
            ChatbotService._generate_response('Hi', {}, [])
        self.assertEqual(caught.exception.code, 'gemini_empty_response')

    @patch.dict(os.environ, {'GEMINI_API_KEY': 'test-key'})
    @patch('app.chatbot.service.time.sleep')
    @patch.object(ChatbotService, '_call_gemini_api')
    def test_temporary_503_recovers_without_losing_history(self, call, sleep):
        error = MockProviderError('Temporary provider failure', 503)
        call.side_effect = [error, 'Recovered answer']
        history = [{'role': 'user', 'content': 'Hi'}]
        self.assertEqual(ChatbotService._generate_response('Low stock?', {}, [], history), 'Recovered answer')
        self.assertEqual(call.call_count, 2)
        self.assertEqual(call.call_args.args[-1], history)
        sleep.assert_called_once_with(1)

    @patch.dict(os.environ, {'GEMINI_API_KEY': 'test-key'})
    @patch('app.chatbot.service.time.sleep')
    @patch.object(ChatbotService, '_call_gemini_api')
    def test_access_denial_and_quota_are_not_retried(self, call, sleep):
        for code in [403, 429]:
            call.reset_mock()
            error = MockProviderError('Provider rejection', code)
            call.side_effect = error
            with self.assertRaises(GeminiUnavailableError):
                ChatbotService._generate_response('Hi', {}, [])
            call.assert_called_once()
        sleep.assert_not_called()

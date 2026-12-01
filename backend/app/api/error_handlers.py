"""
Centralized JSON error handlers for AquaFoods REST API.
Guarantees consistent JSON error envelopes with request correlation IDs
while preserving HTTP status codes and frontend compatibility.
"""

import logging
from flask import Flask, jsonify, g
from werkzeug.exceptions import HTTPException

logger = logging.getLogger("aquafoods.api.errors")

ERROR_NAMES = {
    400: "Bad Request",
    401: "Unauthorized",
    403: "Forbidden",
    404: "Not Found",
    405: "Method Not Allowed",
    429: "Too Many Requests",
    500: "Internal Server Error",
    502: "Bad Gateway",
    503: "Service Unavailable",
}


def _make_error_response(status_code: int, message: str, error_title: str = None):
    req_id = getattr(g, "request_id", "-")
    title = error_title or ERROR_NAMES.get(status_code, "Error")
    return jsonify({
        "error": message,
        "title": title,
        "message": message,
        "status_code": status_code,
        "request_id": req_id,
    }), status_code


def register_error_handlers(app: Flask) -> None:
    """Register centralized JSON error handlers on the Flask app."""

    @app.errorhandler(400)
    def handle_400(error):
        msg = getattr(error, "description", None) or "Invalid request payload or parameters."
        return _make_error_response(400, msg)

    @app.errorhandler(401)
    def handle_401(error):
        msg = getattr(error, "description", None) or "Authentication credentials required or invalid."
        return _make_error_response(401, msg)

    @app.errorhandler(403)
    def handle_403(error):
        msg = getattr(error, "description", None) or "You do not have permission to access this resource."
        return _make_error_response(403, msg)

    @app.errorhandler(404)
    def handle_404(error):
        msg = getattr(error, "description", None) or "The requested resource was not found."
        return _make_error_response(404, msg)

    @app.errorhandler(405)
    def handle_405(error):
        msg = getattr(error, "description", None) or "The HTTP method is not allowed for this endpoint."
        return _make_error_response(405, msg)

    @app.errorhandler(429)
    def handle_429(error):
        msg = getattr(error, "description", None) or "Rate limit exceeded. Please retry after some time."
        return _make_error_response(429, msg)

    @app.errorhandler(500)
    def handle_500(error):
        req_id = getattr(g, "request_id", "-")
        logger.error("Unhandled internal server error [req: %s]: %s", req_id, error, exc_info=True)
        return _make_error_response(
            500,
            "An internal server error occurred. Please contact administrator with your Request ID.",
        )

    @app.errorhandler(HTTPException)
    def handle_http_exception(error):
        code = error.code or 500
        msg = getattr(error, "description", "An HTTP error occurred.")
        return _make_error_response(code, msg, error_title=getattr(error, "name", None))

    @app.errorhandler(Exception)
    def handle_generic_exception(error):
        req_id = getattr(g, "request_id", "-")
        logger.error("Uncaught exception [req: %s]: %s", req_id, error, exc_info=True)
        return _make_error_response(
            500,
            "An unexpected error occurred while processing your request.",
        )

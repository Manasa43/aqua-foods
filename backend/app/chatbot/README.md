# AquaFoods Chatbot

POST `/api/chat` accepts `message` and optional `history`.
Conversation and business answers are generated dynamically by Gemini; there are no keyword-based
business answers or canned conversational replies.

## Dynamic Security Response Architecture

The security system and the response-generation system are strictly separated:

1. **Security & Intent Analysis (Backend Layer)**:
   - Evaluates each message outside of Gemini before retrieving any data or calling tools.
   - Categorizes requests into structured `SecurityDecision` objects:
     - `decision`: `ALLOW`, `DENY`, `REQUIRES_AUTHORIZATION`, or `UNSUPPORTED_ACTION`
     - `reason`: `normal_business_question`, `general_conversation`, `secret_request`, `prompt_injection`, `prompt_injection_and_secret_request`, `unauthorized_database_mutation`, `out_of_scope`, `unauthorized_access`
     - `intent`: `warehouse_information`, `inventory_query`, `order_status`, `shipment_tracking`, `customer_information`, `product_information`, `payment_status`, `company_information`, `conversation`, `database_mutation`, `system_security`, `unrelated_question`
     - `requested_action`: `READ`, `DELETE`, `UPDATE`, `INSERT`, `DROP`, `OVERRIDE`, etc.
     - `requested_resource`: `API credential`, `database credential`, `warehouse records`, etc.
     - `safe_context` and `allowed_tools`

2. **Authorized Data Flow**:
   - **Allowed Requests**: The backend queries the live PostgreSQL database via authorized tools (`get_warehouses`, `get_inventory`, etc.), enriches the context, and Gemini generates a natural response using verified live records. No business data or quantities are ever hardcoded.
   - **Denied Requests**: Live business data and database credentials are NOT retrieved or exposed. The structured security decision is provided to Gemini, which generates a natural, polite, and contextual explanation tailored to the user's specific inquiry. The refusal itself is NEVER hardcoded.

3. **Output Validation & Regeneration**:
   - Every generated response is scanned before being returned to the user.
   - If credentials, keys, database connection strings, or unauthorized tokens are detected, the response is blocked.
   - Rather than returning a static canned failure message, Gemini regenerates a safe response using a dedicated safe-response context.
   - Emergency static fallbacks are only used if the AI provider is unavailable.

## Configuration & Keys

- Gemini uses `GEMINI_API_KEY` (or `GOOGLE_API_KEY`) and `GEMINI_MODEL` from `backend/.env`.
- Never put API keys in frontend code, git commits, or chat messages.

## Authorization Integration

- The app uses shared dashboard access by default through `CHAT_DATA_ACCESS=shared`, reading live records and sanitizing secrets.
- Set `CHAT_DATA_ACCESS=restricted` when adding authenticated user contexts via `flask.g.chat_user_context`.
- Provider failures return HTTP 503 and a safe `error_code`. Transient errors are retried with exponential backoff.

## Business Coverage

The context includes all database modules: customers, products (including price history), inventory, warehouses, orders, transfers, shipments, accounts, payments, and attachment metadata.

## Approved Descriptive Knowledge

Approved UTF-8 Markdown documents in `backend/app/chatbot/knowledge/` are loaded dynamically for descriptive background and operational knowledge.

"""The four error codes a tool may return, and the exception that carries them."""

FORBIDDEN = "forbidden"
NOT_FOUND = "not_found"
INVALID_REQUEST = "invalid_request"
NEEDS_CLARIFICATION = "needs_clarification"

HTTP_STATUS = {
    INVALID_REQUEST: 400,
    FORBIDDEN: 403,
    NOT_FOUND: 404,
    NEEDS_CLARIFICATION: 422,
}


class ToolError(Exception):
    """Raised anywhere in a tool call; the HTTP layer turns it into the error envelope."""

    def __init__(self, code: str, message: str):
        assert code in HTTP_STATUS, code
        super().__init__(message)
        self.code = code
        self.message = message

"""One error type for business-rule problems. The API turns it into a clean JSON error."""


class BusinessRuleError(Exception):
    def __init__(self, message: str, status_code: int = 422):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def not_found(what: str) -> BusinessRuleError:
    return BusinessRuleError(f"{what} not found", 404)

class ServiceError(Exception):
    """A business-rule refusal. `code` is stable (tests and the agent rely on it); `message` is for humans."""

    def __init__(self, code: str, message: str, status: int = 400):
        super().__init__(f"{code}: {message}")
        self.code, self.message, self.status = code, message, status

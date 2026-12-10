class PdfError(Exception):
    """An expected failure with a message for the user."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code

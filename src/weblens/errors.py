class WeblensError(Exception):
    """Base error for Weblens failures."""


class NetworkError(WeblensError):
    """The page could not be retrieved due to a network failure."""


class BlockedError(WeblensError):
    """The target appears to be blocked by anti-bot or access controls."""


class AuthenticationError(WeblensError):
    """The target requires authentication or the session is invalid."""


class JavaScriptRequiredError(WeblensError):
    """The target appears to require JavaScript rendering."""


class ExtractionError(WeblensError):
    """Readable content could not be extracted from the response."""

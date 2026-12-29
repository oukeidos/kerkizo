"""Present system errors without translating paths or user content."""

from ..i18n import tr


def describe(error):
    text = str(error)
    if isinstance(error, BlockingIOError) and error.strerror:
        return error.strerror
    if isinstance(error, FileNotFoundError):
        return tr("File not found · {details}").format(details=text)
    if isinstance(error, PermissionError):
        return tr("Permission denied · {details}").format(details=text)
    if isinstance(error, (OSError, RuntimeError)):
        return tr("Operation failed · {details}").format(details=text)
    return text

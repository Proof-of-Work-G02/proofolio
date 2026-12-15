"""User-safe failure texts, one per error code (contracts ``error-code`` enum).

Used wherever Core writes the message itself: ``website.failed``, the DLQ listener,
the watchdog and rejected extraction results. A code without a text of its own gets
``GENERIC_MESSAGE``. No text here may contain technical detail or personal data.
"""

from proofolio_contracts.models import ErrorCode

GENERIC_MESSAGE = "Something went wrong on our side. Please try again."

MESSAGES: dict[ErrorCode, str] = {
    ErrorCode.SOURCE_UNREADABLE: "The uploaded file could not be read.",
    ErrorCode.SOURCE_NOT_FOUND: "The source could not be found.",
    ErrorCode.SOURCE_EMPTY: "The source has no usable content.",
    ErrorCode.AI_OUTPUT_INVALID: (
        "We could not generate a valid result. Please try again."
    ),
    ErrorCode.AI_PROVIDER_UNAVAILABLE: (
        "The AI service is unavailable right now. Please try again later."
    ),
    ErrorCode.EXTERNAL_RATE_LIMITED: (
        "An external service is busy. Please try again later."
    ),
    ErrorCode.STORAGE_ERROR: "We could not read or save your data. Please try again.",
    ErrorCode.INTERNAL_ERROR: GENERIC_MESSAGE,
    ErrorCode.TIMEOUT: "This took longer than expected and was stopped.",
    ErrorCode.RETRIES_EXHAUSTED: (
        "We could not finish this after several attempts. Please try again."
    ),
    ErrorCode.SLUG_TAKEN: "That site address is already taken. Please choose another.",
    ErrorCode.PUBLISH_ASSET_ERROR: (
        "We could not publish your website. Please try again."
    ),
}


def user_message(code: str) -> str:
    """The text for ``code``; unknown codes get the generic one."""
    try:
        return MESSAGES.get(ErrorCode(code), GENERIC_MESSAGE)
    except ValueError:
        return GENERIC_MESSAGE

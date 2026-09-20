class DomainError(Exception):
    """Base class for all domain-layer errors."""


class ConstraintError(DomainError):
    """A structured or free-text constraint is invalid or fails to parse."""


class DealGenerationError(DomainError):
    """No deals could be generated consistent with the given constraints."""


class IllegalPlayError(DomainError):
    """A requested card play is not legal in the current position."""

from dataclasses import dataclass

from endplay.types import Denom, Player

from .errors import DomainError


@dataclass(frozen=True)
class Contract:
    level: int
    denom: Denom
    declarer: Player = Player.south

    def __post_init__(self) -> None:
        if not 1 <= self.level <= 7:
            raise DomainError(f"contract level must be 1-7, got {self.level}")

    @property
    def tricks_needed(self) -> int:
        return self.level + 6

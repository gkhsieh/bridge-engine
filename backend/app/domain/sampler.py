"""Monte Carlo deal sampling: given a predeal (fixed/known cards per seat,
built by the caller from the real North/South hands plus whatever is known
or has been played by East/West) and a set of bidding-derived constraints,
produce N plausible complete starting deals via endplay's dealer."""
import warnings
from dataclasses import dataclass
from typing import Optional

from endplay.types import Deal
from endplay.dealer import generate_deals
from endplay.dealer.generate import DealNotGeneratedWarning

from .errors import DealGenerationError


@dataclass
class SampleResult:
    deals: list[Deal]
    requested: int
    warning: Optional[str] = None


class DealSampler:
    """Samples full 52-card starting deals consistent with a predeal and a
    set of AND-combined dealer-syntax constraint fragments."""

    def sample(
        self,
        predeal: Deal,
        constraint_fragments: list[str],
        num_samples: int,
        max_attempts: int = 1_000_000,
    ) -> SampleResult:
        if num_samples <= 0:
            raise ValueError("num_samples must be positive")

        with warnings.catch_warnings(record=True):
            warnings.simplefilter("ignore")
            deals = list(
                generate_deals(
                    *constraint_fragments,
                    predeal=predeal,
                    produce=num_samples,
                    max_attempts=max_attempts,
                    strict=False,
                )
            )

        if not deals:
            raise DealGenerationError(
                "no deals could be generated consistent with these constraints"
            )

        warning = None
        if len(deals) < num_samples:
            warning = f"only found {len(deals)}/{num_samples} deals consistent with these constraints"
        return SampleResult(deals=deals, requested=num_samples, warning=warning)

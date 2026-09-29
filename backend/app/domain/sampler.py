"""Monte Carlo deal sampling: given a predeal (fixed/known cards per seat,
built by the caller from the real North/South hands plus whatever is known
or has been played by East/West) and a set of bidding-derived constraints,
produce N plausible complete starting deals (see fast_sampler.py for how)."""
from dataclasses import dataclass
from typing import Optional

from endplay.types import Deal

from .errors import DealGenerationError
from .fast_sampler import iter_sample_deals, sample_deals

DEFAULT_MAX_ATTEMPTS = 200_000


@dataclass
class SampleResult:
    deals: list[Deal]
    requested: int
    warning: Optional[str] = None
    attempts: Optional[int] = None  # candidate deals actually tried, when known


def _too_few_deals_warning(found: int, max_attempts: int) -> str:
    # Denominator is max_attempts (how many candidate deals were actually
    # tried), not num_samples (how many were wanted) -- per feedback, "x/10"
    # read as if 10 were the total pool size, when it was really just the
    # target count; showing it against the real attempt budget instead
    # answers the question a user actually has ("how rare is this
    # combination?") instead of a mostly-meaningless ratio against a
    # target they picked themselves.
    noun = "deal" if found == 1 else "deals"
    return f"only found {found} {noun} consistent with these constraints out of {max_attempts}"


class DealSampler:
    """Samples full 52-card starting deals consistent with a predeal and a
    set of AND-combined dealer-syntax constraint fragments."""

    def sample(
        self,
        predeal: Deal,
        constraint_fragments: list[str],
        num_samples: int,
        max_attempts: int = DEFAULT_MAX_ATTEMPTS,
    ) -> SampleResult:
        if num_samples <= 0:
            raise ValueError("num_samples must be positive")

        deals = self._generate(predeal, constraint_fragments, num_samples, max_attempts)

        if not deals and constraint_fragments:
            # The bidding-derived constraints couldn't be satisfied at all --
            # rather than blocking the user from seeing any suggestion,
            # fall back to random deals consistent with just what's actually
            # known (the predeal: North/South's real hands plus whatever's
            # pinned/played for East/West), ignoring the constraints.
            deals = self._generate(predeal, [], num_samples, max_attempts)
            if not deals:
                raise DealGenerationError(
                    "no deals could be generated even ignoring constraints -- "
                    "check the known/pinned cards for a contradiction"
                )
            warning = (
                "no deals satisfied the given constraints -- showing results for random deals "
                "consistent only with the known cards instead"
            )
            return SampleResult(deals=deals, requested=num_samples, warning=warning)

        if not deals:
            raise DealGenerationError(
                "no deals could be generated consistent with these constraints"
            )

        warning = None
        if len(deals) < num_samples:
            warning = _too_few_deals_warning(len(deals), max_attempts)
        return SampleResult(deals=deals, requested=num_samples, warning=warning)

    def sample_without_fallback(
        self,
        predeal: Deal,
        constraint_fragments: list[str],
        num_samples: int,
        max_attempts: int = DEFAULT_MAX_ATTEMPTS,
    ) -> SampleResult:
        """Like sample(), but never falls back to ignoring the constraints
        on failure -- used for previewing example hands during setup, where
        silently substituting unconstrained hands would misleadingly show
        hands that don't actually satisfy what the user typed."""
        if num_samples <= 0:
            raise ValueError("num_samples must be positive")

        deals = self._generate(predeal, constraint_fragments, num_samples, max_attempts)
        if not deals:
            raise DealGenerationError(
                "no deals could be generated consistent with these constraints"
            )

        warning = None
        if len(deals) < num_samples:
            warning = _too_few_deals_warning(len(deals), max_attempts)
        return SampleResult(deals=deals, requested=num_samples, warning=warning)

    def sample_without_fallback_iter(
        self,
        predeal: Deal,
        constraint_fragments: list[str],
        num_samples: int,
        max_attempts: int = DEFAULT_MAX_ATTEMPTS,
    ):
        """Generator form of sample_without_fallback(): yields ("progress",
        (found, num_samples)) as batches of candidates are tried (so a
        caller can report progress and stop between batches by closing it),
        then ("done", SampleResult) -- or raises DealGenerationError."""
        if num_samples <= 0:
            raise ValueError("num_samples must be positive")

        deals: list[Deal] = []
        attempts: Optional[int] = None
        for kind, payload in iter_sample_deals(predeal, constraint_fragments, num_samples, max_attempts):
            if kind == "progress":
                attempts, found = payload
                yield ("progress", (found, num_samples))
            else:
                deals = payload
        if not deals:
            raise DealGenerationError(
                "no deals could be generated consistent with these constraints"
            )

        warning = None
        if len(deals) < num_samples:
            warning = _too_few_deals_warning(len(deals), max_attempts)
        yield ("done", SampleResult(deals=deals, requested=num_samples, warning=warning, attempts=attempts))

    def _generate(
        self, predeal: Deal, constraint_fragments: list[str], num_samples: int, max_attempts: int
    ) -> list[Deal]:
        return sample_deals(predeal, constraint_fragments, num_samples, max_attempts)

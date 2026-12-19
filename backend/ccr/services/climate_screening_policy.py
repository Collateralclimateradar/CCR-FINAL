"""Organization-specific climate screening freshness policy."""

from typing import Any


def get_climate_screening_max_age_days(
    organization: Any,
) -> int | None:
    """Return the configured screening age limit for an organization.

    None means no age-based freshness policy is configured.
    Invalid configured values are rejected rather than silently ignored.
    """

    max_age_days = getattr(
        organization,
        "climate_screening_max_age_days",
        None,
    )

    if max_age_days is None:
        return None

    if (
        isinstance(max_age_days, bool)
        or not isinstance(max_age_days, int)
        or max_age_days < 1
    ):
        raise ValueError(
            "climate_screening_max_age_days must be "
            "a positive integer or None."
        )

    return max_age_days

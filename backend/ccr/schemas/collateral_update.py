
"""Backward-compatible import for the collateral update schema.

The canonical CollateralUpdate schema is defined in collateral.py.
"""

from ccr.schemas.collateral import CollateralUpdate

__all__ = ["CollateralUpdate"]

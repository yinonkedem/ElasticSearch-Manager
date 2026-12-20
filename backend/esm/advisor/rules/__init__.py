"""Importing this package registers every rule."""

from esm.advisor.rules import governance, indices, lifecycle, mappings, modes, resilience, security, sharding

__all__ = ["governance", "indices", "lifecycle", "mappings", "modes", "resilience", "security", "sharding"]

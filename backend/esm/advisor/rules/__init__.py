"""Importing this package registers every rule."""

from esm.advisor.rules import governance, lifecycle, mappings, modes, resilience, security, sharding

__all__ = ["governance", "lifecycle", "mappings", "modes", "resilience", "security", "sharding"]

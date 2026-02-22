"""Vendor receipt downloaders.

Import all vendor modules so they self-register via @register_vendor.
"""
from vendors import uber  # noqa: F401
from vendors import trainline  # noqa: F401
from vendors import anthropic_vendor  # noqa: F401
from vendors import cursor  # noqa: F401

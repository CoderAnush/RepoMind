"""Tracks whether the relational database was reachable at startup.

Kept in its own module so both ``app.main`` and the health routes can read it
without a circular import.
"""

ready: bool = False

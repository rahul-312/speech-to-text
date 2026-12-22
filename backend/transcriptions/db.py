"""PostgreSQL conflict handling for short, database-only reservations."""

from functools import wraps

from django.db import DatabaseError, connection


def retry_reservation(reserve):
    """Retry only after rollback, never inside a caller-owned transaction."""

    @wraps(reserve)
    def wrapped(*args, **kwargs):
        for attempt in range(3):
            try:
                return reserve(*args, **kwargs)
            except DatabaseError as exc:
                # get_or_create already retries duplicate inserts. A concurrent
                # delete can remove the winner before Django's second lookup.
                code = getattr(exc.__cause__, "sqlstate", None)
                if (
                    attempt == 2
                    or connection.in_atomic_block
                    or code not in {"23505", "40001", "40P01"}
                ):
                    raise

    return wrapped

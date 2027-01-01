"""One report over a whole portfolio at a time.

Such a report needs the memory of every record and keeps the processor busy, so
several at once are not faster. Without a queue, ten people who open the
overview of a large bank together would use up the memory of the server.
"""

import threading
from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy.orm import Session

from ccr.core.security import ServerBusyError

MAX_WAIT_SECONDS = 60

_turn = threading.BoundedSemaphore(1)
# Each one that waits holds a thread. The other threads stay free for the
# small pages.
_places = threading.BoundedSemaphore(20)


@contextmanager
def report_turn(db: Session) -> Iterator[None]:
    """Wait for the turn. Call it before the request has changed anything."""

    places = _places
    if not places.acquire(blocking=False):
        raise ServerBusyError()
    try:
        # Gives the database connection back, so that waiting needs none.
        db.commit()
        if not _turn.acquire(timeout=MAX_WAIT_SECONDS):
            raise ServerBusyError()
        try:
            yield
        finally:
            _turn.release()
    finally:
        places.release()

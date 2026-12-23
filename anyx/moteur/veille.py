"""Empêche la mise en veille de Windows pendant une conversion."""

import ctypes
import logging
from collections.abc import Iterator
from contextlib import contextmanager

journal = logging.getLogger(__name__)

_ES_CONTINUOUS = 0x80000000
_ES_SYSTEM_REQUIRED = 0x00000001


@contextmanager
def empechee() -> Iterator[None]:
    """Valable pour le fil qui l'appelle : à utiliser dans le fil de conversion."""
    reglee = _regler(_ES_CONTINUOUS | _ES_SYSTEM_REQUIRED)
    try:
        yield
    finally:
        if reglee:
            _regler(_ES_CONTINUOUS)


def _regler(drapeaux: int) -> bool:
    try:
        return bool(ctypes.windll.kernel32.SetThreadExecutionState(drapeaux))
    except (AttributeError, OSError):
        journal.warning("Impossible de régler la mise en veille")
        return False

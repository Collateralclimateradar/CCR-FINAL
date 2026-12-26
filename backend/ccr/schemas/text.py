"""Text that people type or paste."""

import re

from pydantic import BeforeValidator

# Control characters come along when text is copied from other programs. Nobody
# sees them, Excel files cannot hold them and PostgreSQL refuses one of them.
# Tabs and line breaks stay.
_HIDDEN = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f]")


def without_hidden_characters(value):
    return _HIDDEN.sub("", value) if isinstance(value, str) else value


# Use it after StringConstraints, so that the lengths are checked on clean text.
CLEANED = BeforeValidator(without_hidden_characters)

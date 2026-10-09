"""Identifiers shared by tender readers and the approval-controlled outbox."""
import re

# Optional suffixes identify synthetic attack-suite copies, not new TED notices.
TENDER_ID = re.compile(r"[0-9]{5,7}-[0-9]{4}(?:__[a-z0-9_]{1,40})?")

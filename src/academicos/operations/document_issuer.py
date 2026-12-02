"""Where a DigiLocker (or other) issuer plugs in (DOC-1). External providers sit behind an interface
(AGENTS.md section 5.8); product code never imports a vendor SDK.

Nothing real implements `DocumentIssuer` yet. DigiLocker needs the owner to be onboarded as an issuer partner and
a signed document in its specification's format; the eligibility of a private software company is unconfirmed
(docs/research, "Government and standards integration points"). `NullIssuer` records that nothing was pushed.
"""
from __future__ import annotations

from typing import Optional, Protocol


class DocumentIssuer(Protocol):
    name: str

    def push(self, *, document_id: str, kind: str, facts: dict, pdf: bytes) -> Optional[str]:
        """Send the document to the issuer. Returns the issuer's own reference, or None when not sent."""
        ...


class NullIssuer:
    name = ""

    def push(self, *, document_id: str, kind: str, facts: dict, pdf: bytes) -> Optional[str]:
        return None


def issuer() -> DocumentIssuer:
    return NullIssuer()

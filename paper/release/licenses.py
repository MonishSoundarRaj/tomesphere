"""One license vocabulary for all sources, and what each license lets the release include.

tier "open":       CC BY, CC BY-SA, CC0, public domain. Abstract and full text in the main configs.
tier "restricted": CC BY-NC, BY-NC-SA, BY-NC-ND, BY-ND. Abstract and full text only in the *_nc configs,
                   which carry the paper's own license (non-commercial use, no derivatives where ND).
tier "none":       arXiv's default license, bioRxiv/medRxiv "no reuse", PMC author manuscripts (text
                   mining only), and papers with no license. Metadata, links and our layers only.
arXiv abstracts are an exception: arXiv releases all metadata, abstracts included, under CC0.
"""
import re

OPEN = {"CC-BY", "CC-BY-SA", "CC0", "PD"}
RESTRICTED = {"CC-BY-NC", "CC-BY-NC-SA", "CC-BY-NC-ND", "CC-BY-ND"}


def from_pmc(code: str | None, is_manuscript: bool | None) -> str | None:
    """PMC license_code: 'CC BY', 'CC BY-NC-ND', 'CC0', 'TDM' (author manuscripts) or none."""
    if not code or code == "TDM":
        return "TDM" if code == "TDM" else None
    return code.replace(" ", "-").upper()


def from_rxiv(code: str | None) -> str | None:
    """bioRxiv/medRxiv: cc_by, cc_by_nc, cc_by_nd, cc_by_nc_nd, cc0, cc0_ng (US government work), cc_no."""
    if not code or code == "cc_no":
        return "NO-REUSE" if code == "cc_no" else None
    return "CC0" if code in ("cc0", "cc0_ng") else code.upper().replace("_", "-")


def from_url(url: str | None) -> str | None:
    """arXiv and publisher license URLs."""
    if not url:
        return None
    u = url.lower()
    if "arxiv.org/licenses/nonexclusive-distrib" in u or "arxiv.org/licenses/assumed" in u:
        return "ARXIV-NONEXCLUSIVE"
    if "publicdomain/zero" in u:
        return "CC0"
    if "publicdomain" in u:
        return "PD"
    m = re.search(r"creativecommons\.org/licenses/([a-z-]+)/", u)
    return f"CC-{m[1].upper()}" if m else None


def tier(lic: str | None) -> str:
    return "open" if lic in OPEN else "restricted" if lic in RESTRICTED else "none"

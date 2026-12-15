"""The publication date Tomesphere's search filters on (route.ts publishedDate()): bioRxiv and
medRxiv DOIs carry the posting date; arXiv ids give the month of first submission (its last day,
or the stored date if earlier); everything else uses the stored date."""
import re
from datetime import date, timedelta


def published(pid: str, stored: str | None) -> str:
    stored = (stored or "")[:10]
    if m := re.match(r"^10\.\d+/(\d{4})\.(\d{2})\.(\d{2})\.\d+", pid):
        return f"{m[1]}-{m[2]}-{m[3]}"
    ax = re.match(r"^(\d{2})(\d{2})\.\d{4,5}(v\d+)?$", pid) or re.match(r"^[a-z-]+(?:\.[A-Z]{2})?[/_](\d{2})(\d{2})\d{3}(v\d+)?$", pid)
    if ax:
        yy, m = int(ax[1]), int(ax[2])
        y = 1900 + yy if yy >= 91 and not re.match(r"^\d{4}\.", pid) else 2000 + yy
        if not 1 <= m <= 12:
            return stored
        end = (date(y + (m == 12), m % 12 + 1, 1) - timedelta(days=1)).isoformat()
        return stored if re.match(r"^\d{4}-\d{2}-\d{2}$", stored) and stored < end else end
    return stored

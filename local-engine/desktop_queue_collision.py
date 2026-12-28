"""Bounded queue-display collision helpers, never task/admission identities."""
from __future__ import annotations

import hashlib
import re
from collections import Counter


def common_title_parts(values):
    """Return common grapheme prefix/suffix and each exact differing middle."""
    from desktop_native_v17 import _status_clusters

    rows = [_status_clusters(value) for value in values]
    if not rows:
        return [], [], []
    shortest = min(map(len, rows))
    leading = 0
    while leading < shortest and len({row[leading] for row in rows}) == 1:
        leading += 1
    trailing = 0
    while trailing < shortest-leading and len({row[-trailing-1] for row in rows}) == 1:
        trailing += 1
    prefix = rows[0][:leading]
    suffix = rows[0][-trailing:] if trailing else []
    middles = [row[leading:len(row)-trailing if trailing else len(row)] for row in rows]
    return prefix, middles, suffix


def _random_id_digest(job_id: str) -> str:
    # QueuedMediaJob IDs are generated UUID4 hex. A synthetic or older ID
    # is still presentation-only: derive from that ID, never from its job.
    if re.fullmatch(r"[0-9a-fA-F]{32}",job_id):
        return job_id.upper()
    return hashlib.sha256(job_id.encode("utf-8")).hexdigest().upper()


def pending_queue_display_codes(job_ids, previous: dict[str, str], *, retired=()) -> dict[str, str]:
    """Unique, stable short codes for the complete waiting snapshot.

    Already allocated pending codes never change on reordering or admission;
    new IDs try an eight-hex unique prefix against the whole snapshot and
    extend if necessary. Exact matching uses these issued values, not a
    guessed prefix. Duplicate full IDs are never issued a code.
    """
    counts = Counter(job_id for job_id in job_ids if job_id)
    unique = sorted(job_id for job_id,count in counts.items() if count==1)
    digests = {job_id:_random_id_digest(job_id) for job_id in unique}
    old_codes = Counter(previous.values())
    retired = set(retired)
    issued = {job_id:previous[job_id] for job_id in unique if job_id in previous
              and old_codes[previous[job_id]]==1 and previous[job_id] not in retired}
    used = set(issued.values()) | retired
    for job_id in unique:
        if job_id in issued:
            continue
        digest = digests[job_id]
        for length in range(8,len(digest)+1):
            prefix = digest[:length]
            candidate = "Q-" + prefix
            if candidate not in used and all(other==job_id or other_digest[:length]!=prefix
                                             for other,other_digest in digests.items()):
                issued[job_id] = candidate
                break
        else:
            # Even an artificial equal digest is unambiguous. There are at
            # most 25 waiters, so the bounded discriminator cannot exhaust.
            for serial in range(1,256):
                candidate = f"Q-{digest[:12]}{serial:02X}"
                if candidate not in used:
                    issued[job_id] = candidate
                    break
        if job_id in issued:
            used.add(issued[job_id])
    return issued

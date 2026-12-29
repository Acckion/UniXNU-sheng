# SPDX-License-Identifier: MIT
"""R23 policy profiles and numeric telemetry. Offline only."""
from pathlib import Path
import re
import sheng_refresh

PROFILES = (("Observe", "dual-p23", "R23P"),
            ("Gold", "dual-s23", "R23S"),
            ("Memory", "dual-d23", "R23D"))
TAGS = {tag.encode(): i for i, (_, tag, _) in enumerate(PROFILES)}
RELEASES = {label: tag.encode() for _, tag, label in PROFILES}
# The state reuse trial deliberately shares the R23P kernel. USB alone identifies
# the governor profile. The package tag and Metal stream identify the plugin.
STATE_TAG = "dual-r24"
TAGS[b"dual-f23"] = 0
RELEASES["R23F"] = b"dual-f23"
TAGS[STATE_TAG.encode()] = 0
RELEASES["R24"] = STATE_TAG.encode()
for release, tag in sheng_refresh.RELEASES.items():
    TAGS[tag.encode()] = 0
    RELEASES[release] = tag.encode()
NAMES = ("profile valid windows framing boosted headroom gold_possible gold_requested "
         "gold_raised contacts bcm_ready memory_possible memory_requested memory_sent "
         "tier1 tier2 limited failures gpu_busy").split()
LAYOUT = {"governor": len(NAMES)}
MARKER = b"sheng-ui-v1:"


def require(value, message):
    if not value:
        raise ValueError(message)


def profile(root=None):
    if root is None:
        root = Path(__file__).resolve().parents[1]
    text = (root / "package/ShengUiPolicy.h").read_text()
    names = re.findall(r"^constexpr Mode kMode = (\w+);$", text, re.M)
    hits = [i for i, (name, _, _) in enumerate(PROFILES) if names == [name]]
    require(len(hits) == 1, "unknown or ambiguous sheng policy source")
    return hits[0]


def kernel_tag(blob, root=None):
    i = profile(root)
    require(blob.count(MARKER) == 1 and MARKER + str(i).encode() + b"\0" in blob,
            "wrong or missing linked sheng policy profile")
    return PROFILES[i][1]


def state_tag(blob):
    require(kernel_tag(blob) == "dual-p23", "R24 requires the passive R23P kernel")
    return STATE_TAG


def check_vector(values):
    require(len(values) == len(NAMES) and all(type(v) is int and 0 <= v < (1 << 32) for v in values),
            "malformed governor vector")
    p, valid, total, frames, boosted, cool, gp, gr, raised, touches, ready, mp, mr, sent, t1, t2, lim, _, gpu = values
    require(p < len(PROFILES) and valid <= 1, "invalid governor profile")
    if not valid:
        require(not any(values[2:]), "inconsistent unavailable governor sample")
        return
    require(max(frames, boosted, cool, touches, ready) <= total and gpu <= frames,
            "inconsistent governor window count")
    require(raised <= gr <= gp <= min(frames - gpu, total - boosted, cool) and (gr == 0 or p == 1),
            "inconsistent Gold requests")
    require(sent <= mr <= mp <= min(touches, boosted, total - frames, ready, cool) and
            (mr == 0 or p == 2) and t1 + t2 <= ready and lim <= ready and sent <= t1,
            "inconsistent memory requests")


def mode(row):
    return row["governor"][0] if "governor" in row else None


def report(rows):
    """Counters span logger snapshots, never an individual frame or finger movement."""
    p = mode(rows[0])
    require(p is not None and all(mode(r) == p and r.get("start_us") == rows[0].get("start_us")
                                  for r in rows), "mixed governor profiles or boots")
    versions = [name for name, tag in RELEASES.items() if TAGS[tag] == p]
    result = {"release": versions[0] if len(versions) == 1 else None,
              "kernel_profile": PROFILES[p][2], "profile": PROFILES[p][0],
              "compatible_releases": versions,
              "missing_samples": 0, "counts": None}
    prev = first = None
    indices = []
    for row in rows:
        now = row["governor"]
        check_vector(now)
        if not now[1]:
            result["missing_samples"] += 1
            continue
        if prev is not None:
            require(all(b >= a for a, b in zip(prev[2:], now[2:])), "governor counter reset or wrap")
            check_vector([p, 1] + [b-a for a, b in zip(prev[2:], now[2:])])
        prev = now
        if first is None:
            first = now
        indices.append(row["seq"])
    if len(indices) >= 2:
        result["slots"] = [indices[0], indices[-1]]
        result["counts"] = dict(zip(NAMES[2:], (b-a for a, b in zip(first[2:], prev[2:])), strict=True))
    return result

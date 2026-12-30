# SPDX-License-Identifier: MIT
"""R23 policy profiles and numeric telemetry. Offline only."""
from pathlib import Path
import re
import sys

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sheng import sheng_refresh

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
INTERACTION = b"sheng-interaction-v1\0"
ECO = "adaptive sustained released_tail lower_little lower_gold lower_prime eligible light_idle gpu_resync".split()
ECO_LAYOUT = {"eco": len(ECO)}


def require(value, message):
    if not value:
        raise ValueError(message)


def profile(root=None):
    if root is None:
        root = Path(__file__).resolve().parents[2]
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


def check_interaction(governor, counters):
    require(len(counters) == len(ECO) and all(type(x) is int and 0 <= x < 2**32 for x in counters),
            "malformed interaction counters")
    on, active, tail, little, gold, prime, eligible, quiet, _ = counters
    require(governor[0] == 0 and on in (0, 1), "wrong R26 mode")
    require((on and governor[1]) or not any(counters[:-1]), "unexpected interaction work")
    require(max(little, gold, prime) <= active <= governor[3] and active + max(tail, quiet) <= eligible <= governor[2],
            "inconsistent interaction totals")


def interaction_report(rows):
    require(all("eco" in r for r in rows), "missing R26 interaction record")
    for row in rows:
        check_interaction(row["governor"], row["eco"])
    valid = [r for r in rows if r["governor"][1]]
    result = {"adaptive": bool(valid[0]["eco"][0]) if valid else None, "counts": None}
    for a, b in zip(valid, valid[1:]):
        require(a["eco"][0] == b["eco"][0], "mixed R26 modes")
        delta = [b["eco"][0]] + [y-x for x, y in zip(a["eco"][1:], b["eco"][1:], strict=True)]
        check_interaction([0, 1] + [y-x for x, y in zip(a["governor"][2:], b["governor"][2:], strict=True)],
                          delta)
    if len(valid) >= 2:
        lo, hi = valid[0], valid[-1]
        result["slots"] = [lo["seq"], hi["seq"]]
        result["counts"] = dict(zip(ECO[1:], (y-x for x, y in zip(lo["eco"][1:], hi["eco"][1:])), strict=True))
    return result


def mode(row):
    return row["governor"][0] if "governor" in row else None


def matches_release(row, tag):
    """USB alone cannot distinguish R26C from R26. Do not infer an active shader."""
    if tag not in TAGS and tag not in (b"dual-r18", b"dual-r19", b"dual-r20",
                                        b"dual-r22", b"dual-c22", b"dual-r23"):
        return False
    if TAGS.get(tag) != mode(row):
        return False
    paired = {k.encode() for k in sheng_refresh.PAIRED}
    if (tag in paired) != ("eco" in row):
        return False
    if tag not in paired or not row["governor"][1]:
        return True
    return row["eco"][0] == int(tag != sheng_refresh.BASELINE.encode())


def report(rows):
    """Counters span logger snapshots, never an individual frame or finger movement."""
    p = mode(rows[0])
    require(p is not None and all(mode(r) == p and r.get("start_us") == rows[0].get("start_us")
                                  for r in rows), "mixed governor profiles or boots")
    versions = [name for name, tag in RELEASES.items() if TAGS[tag] == p]
    if any("eco" in r for r in rows):
        interaction = interaction_report(rows)
        versions = [n for n in versions if n.startswith("R26") and
                    (interaction["adaptive"] is None or interaction["adaptive"] == (n != "R26B"))]
    else:
        versions = [n for n in versions if not n.startswith("R26")]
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
    if "eco" in rows[0]:
        result["kernel_profile"] = "R26"
        result["interaction"] = interaction
    return result

# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Single ordered recipe for expanding and checking the 24A446 graphics archive."""
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import tomllib

from . import Profile


RUNTIME_METAL = "19d7e705ad716b3659908a7bc2eb7536de0b65e0"
RECIPE = Path("patches/tablet-gpu")


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def tree_digest(root):
    files = {str(p.relative_to(root)): digest(p) for p in root.rglob("*") if p.is_file()}
    return sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()


def fingerprint(receipt):
    # JSON object equality alone does not check patch order.
    ordered = [receipt["original"], list(receipt["patches"].items())]
    return sha256(json.dumps(ordered, separators=(",", ":")).encode()).hexdigest()


def stages(device):
    doc = tomllib.loads((device / RECIPE / "series.toml").read_text())
    if doc["revision"] != RUNTIME_METAL:
        raise ValueError("unexpected NativeMetal revision")
    if [stage["name"] for stage in doc["stage"]] != [p.label for p in Profile]:
        raise ValueError("missing, repeated or reordered graphics stage")
    return doc


def inputs(device, doc, profile):
    seen = set()
    for stage in doc["stage"][:profile + 1]:
        for item in stage["input"]:
            name = item["file"]
            if name in seen or Path(name).name != name:
                raise ValueError(f"invalid or duplicate graphics input {name}")
            seen.add(name)
            if "target" in item or item.get("method") == "msl":
                path = device / "scripts/tablet-graphics" / name
            else:
                path = device / RECIPE / "runtime" / name
            if digest(path) != item["sha256"]:
                raise ValueError(f"unreviewed {stage['name']} input {name}")
            yield path, item


def receipt(items):
    return dict(original=RUNTIME_METAL, patches={p.name: step["sha256"] for p, step in items})


def verify_receipt(device, record, revision):
    """Identify the exact recipe, including the byte-equivalent pre-refactor release."""
    if (revision != RUNTIME_METAL or set(record) != {"original", "patches"}
            or record["original"] != revision or not isinstance(record["patches"], dict)):
        raise ValueError("unexpected graphics receipt or driver revision")
    doc = stages(device)
    bindings = tomllib.loads((device / RECIPE / "equivalence.toml").read_text())
    identity = fingerprint(record)
    for profile in Profile:
        # Don't require later, unused inputs to verify an earlier profile.
        binding = bindings[profile.label]
        count = sum(len(s["input"]) for s in doc["stage"][:profile + 1])
        previous = identity == binding["previous"]
        if not previous and len(record["patches"]) != count:
            continue
        current = fingerprint(receipt(inputs(device, doc, profile)))
        if identity == current or (previous and current == binding["current"]):
            return profile
    raise ValueError("NativeMetal input order or source hashes changed since packaging")


def apply_patch(source, patch, env):
    for args in (["--whitespace=error"], ["--reverse", "--check"]):
        subprocess.run(["git", "apply", "--no-index", *args, patch], cwd=source, env=env, check=True)


def expand(device, source, profile, msl):
    """Only write inside the caller's new git archive, never a component checkout."""
    doc = stages(device)
    if tree_digest(source) != doc["upstream"]:
        raise ValueError("unexpected NativeMetal archive contents")
    items = list(inputs(device, doc, profile))
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env["GIT_CEILING_DIRECTORIES"] = str(source.parent.resolve())
    for path, item in items:
        if "target" in item:
            dest = source / item["target"]
            if dest.name != path.name or not dest.resolve().is_relative_to(source.resolve()):
                raise ValueError(f"invalid header destination {dest}")
            with dest.open("xb") as out:
                out.write(path.read_bytes())
        elif item.get("method") == "msl":
            if path.resolve() != msl.PATCH.resolve():
                raise ValueError("unexpected MSL patch")
            unit = source / msl.FILE
            unit.write_text(msl.apply(unit.read_text()))
        elif "method" not in item:
            apply_patch(source, path, env)
        else:
            raise ValueError("unknown NativeMetal transform")
        if tree_digest(source) != item["tree"]:
            raise ValueError(f"unexpected source tree after {path.name}")
    (source / ".driver-rev").write_text(RUNTIME_METAL + "\n")
    return receipt(items)

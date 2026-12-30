#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Check a staged sheng tree against the board and its saved kernel inputs."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import shlex
import tomllib


BOARD = Path(__file__).resolve().parents[2]


def digest(path):
    return sha256(path.read_bytes()).hexdigest()


def check_patches(paths, saved):
    """The prebuilt kernel can have a different root, never a different series."""
    if not paths or len(paths) != len(saved):
        raise ValueError(f"kernel input counts differ: status={len(paths)} receipt={len(saved)}")
    ordered = []
    for number, (path, item) in enumerate(zip(paths, saved, strict=True), 1):
        name, checksum = path.name, digest(path)
        if name != Path(item["path"]).name or checksum != item["sha256"]:
            raise ValueError(f"kernel patch #{number} changed: {name}; regenerate kernel inputs")
        ordered.append((name, checksum))
    return sha256(json.dumps(ordered, separators=(",", ":")).encode()).hexdigest()


def inputs(root):
    return {p.relative_to(root): p for p in root.rglob("*")
            if p.is_file() and "__pycache__" not in p.parts and p.name != ".DS_Store"}


def check_scripts(scripts, layers):
    """Match unixnu.tree's core -> SoC -> board overlay, including nested imports."""
    expected = {}
    for layer in layers:
        expected.update(inputs(layer))
    rules = layers[0] / "compatibility.toml"
    if rules.is_file():
        for alias, target in tomllib.loads(rules.read_text()).get("scripts", {}).items():
            if Path(target) in expected:
                expected.setdefault(Path(alias), expected[Path(target)])
    actual = inputs(scripts)
    missing = sorted(expected.keys() - actual.keys())
    extra = sorted(actual.keys() - expected.keys())
    changed = sorted(k for k in expected.keys() & actual.keys() if digest(expected[k]) != digest(actual[k]))
    if missing or extra or changed:
        def names(items):
            return ", ".join(map(str, items[:5])) or "-"
        raise ValueError(f"stale scripts: missing {names(missing)}, orphaned {names(extra)}, "
                         f"changed {names(changed)}. Assemble in a fresh UNIXNU_OUT.")
    return len(expected)


def declarations(data):
    if isinstance(data, dict):
        for value in data.values():
            yield from declarations(value)
    elif isinstance(data, list):
        for value in data:
            yield from declarations(value)
    elif isinstance(data, str) and data.startswith(("device:scripts/", "scripts/")):
        yield shlex.split(data)[0]


def check_tools(config, board, tree):
    """Resolve device: inputs against the checkout and other tools against the overlay."""
    tools = set(declarations(config))
    if not tools:
        raise ValueError("no script declarations in board.toml")
    for name in sorted(tools):
        root = board if name.startswith("device:") else tree
        path = Path(name.removeprefix("device:"))
        if ".." in path.parts or not (root / path).is_file():
            raise ValueError(f"missing or invalid board tool: {name}")
    return len(tools)


def check_revision(profile, receipt):
    revision = profile["os"]["xnu_revision"]
    if not revision or revision != receipt["commit"]:
        raise ValueError("the saved XNU commit does not match the OS profile")
    return revision


def inspect(status, receipt, core):
    if (not status["configured"] or status["configuration"] != "sheng_ipados27_defconfig"
            or Path(status["device"]).resolve() != BOARD
            or status["board"]["board"]["name"] != "sheng"
            or Path(status["profiles"]["os"]).name != "ipados-27.0.1-24A446"):
        raise ValueError("use status for this checkout and the sheng 24A446 profile")
    profile = Path(status["profiles"]["os"]) / "profile.toml"
    revision = check_revision(tomllib.loads(profile.read_text()), receipt)
    paths = [Path(p) for p in status["patch_order"]]
    order_hash = check_patches(paths, receipt["patches"])
    tree = Path(status["output"]) / "tree"
    layers = [core / "scripts", Path(status["profiles"]["soc"]) / "scripts", BOARD / "scripts"]
    if not all(path.is_dir() for path in (layers[0], layers[2], tree / "scripts")):
        raise ValueError("core, board and assembled scripts are required")
    count = check_scripts(tree / "scripts", layers)
    tools = check_tools(tomllib.loads((BOARD / "board.toml").read_text()), BOARD, tree)
    return dict(configuration=status["configuration"], components=len(status["components"]),
                scripts=count, declared_tools=tools, kernel_patches=len(paths), board_patches=sum(
                    p.resolve().is_relative_to(BOARD) for p in paths),
                series_sha256=order_hash, kernel_source=revision)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--unixnu", required=True, type=Path)
    parser.add_argument("--status", required=True, type=Path, help="unixnu status --json")
    parser.add_argument("--inputs", required=True, type=Path, help="saved xnu-inputs.json")
    args = parser.parse_args()
    try:
        result = inspect(json.loads(args.status.read_bytes()), json.loads(args.inputs.read_bytes()), args.unixnu)
    except (ValueError, KeyError, OSError) as exc:
        parser.error(str(exc))
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()

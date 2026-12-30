# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Replay XNU compilation records while retaining the board's original flag ordering."""


def command(record, root, src, dst, extra=(), *, c=False, assembly=False):
    if c and assembly:
        raise ValueError("the assembly postprocessor expects a C++ input")
    args = record["arguments"]
    cmd = []
    i = 0
    while i < len(args):
        value = args[i]
        if value == record["file"]:
            cmd.append(str(src))
        elif value == "-o":
            cmd.extend(("-o", str(dst)))
            i += 1
        elif value in ("-MF", "-MT", "-MJ"):
            i += 1
        elif value == "-Xclang" and args[i + 1].startswith("-W"):
            i += 1
        elif assembly and value == "-c":
            cmd.append("-S")
        elif not value.startswith("-W"):
            cmd.append(value)
        i += 1

    cmd += ["-Os", "-Wall", "-Wextra", "-Werror"]
    if c:
        cmd.append("-mgeneral-regs-only")
    else:
        cmd += ["-Wno-unused-parameter", "-Wno-unnecessary-virtual-specifier", "-Wno-c99-designator",
                "-Wno-reorder-init-list", "-Wno-deprecated-enum-enum-conversion"]
    cmd += ["-I", str(root / ".cache/xnu-work/osfmk")]
    if c:
        cmd += ["-I", str(root / "kits/sheng")]
    return [*cmd, *extra]

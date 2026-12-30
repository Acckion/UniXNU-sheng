# SPDX-License-Identifier: GPL-3.0-only
"""Command line contract for dual candidate verification."""
import argparse
from pathlib import Path


def parse_options(description):
    p = argparse.ArgumentParser(description=description)
    for arg in ('image', 'payload', 'kshim', 'stock-boot', 'ipados-boot', 'tree', 'os-root',
                'ipsw-cache', 'runtime', 'prelink', 'previous'):
        p.add_argument('--' + arg, type=lambda v: Path(v).resolve(strict=True), required=True)
    p.add_argument('--uefi-fd', type=Path, help='same optional replacement as menu.py')
    p.add_argument('--reference-r4', nargs=3, metavar=('TREE', 'IMAGE', 'PAYLOAD'),
                   type=lambda v: Path(v).resolve(strict=True),
                   help='check the original R4 runtime against its complete control image')
    p.add_argument('--reference-r5', nargs=2, metavar=('IMAGE', 'PAYLOAD'),
                   type=lambda v: Path(v).resolve(strict=True),
                   help='verify the R5 control built with the original R4 runtime')
    p.add_argument('--reference-uefi-fd', type=Path, help='pre-R18 32 MiB loader if absent from donor')
    p.add_argument('--reference-r25t', nargs=4, metavar=('IMAGE', 'PAYLOAD', 'RECEIPT', 'REPEAT'),
                   type=lambda v: Path(v).resolve(strict=True),
                   help='R26 only. Unpack an independently checked R25T control and compare its two receipts.')
    p.add_argument('--reference-r22c', nargs=3, metavar=('IMAGE', 'PAYLOAD', 'RECEIPT'),
                   type=lambda v: Path(v).resolve(strict=True),
                   help='R23 requires the R22C AIR and region control')
    p.add_argument('--reference-r22', nargs=3, metavar=('IMAGE', 'PAYLOAD', 'RECEIPT'),
                   type=lambda v: Path(v).resolve(strict=True),
                   help='R22C requires the region-only R22 control')
    p.add_argument('--reference-r20', nargs=3, metavar=('IMAGE', 'PAYLOAD', 'RECEIPT'),
                   type=lambda v: Path(v).resolve(strict=True),
                   help='R22 requires the qualified R20 image, FAT payload and host receipt')
    p.add_argument('--reference-r19', nargs=3, metavar=('IMAGE', 'PAYLOAD', 'RECEIPT'),
                   type=lambda v: Path(v).resolve(strict=True),
                   help='verified 16 GiB R19 image, FAT payload and host receipt')
    p.add_argument('--reference-r18a', nargs=3, metavar=('IMAGE', 'PAYLOAD', 'RECEIPT'),
                   type=lambda v: Path(v).resolve(strict=True),
                   help='verified 16 GiB R18A image, FAT payload and host receipt')
    p.add_argument('--reference-r17', nargs=2, metavar=('IMAGE', 'PAYLOAD'),
                   type=lambda v: Path(v).resolve(strict=True),
                   help='check the 16 GiB handoff against the R17 firmware and kernel')
    p.add_argument('--reference-r16', nargs=2, metavar=('IMAGE', 'PAYLOAD'),
                   type=lambda v: Path(v).resolve(strict=True),
                   help='compare the input boost with the R16 panel release')
    p.add_argument('--reference-r15', nargs=2, metavar=('IMAGE', 'PAYLOAD'),
                   type=lambda v: Path(v).resolve(strict=True),
                   help='check the four interface fields against the unchanged R15 kernel and runtime')
    p.add_argument('--reference-r14', nargs=2, metavar=('IMAGE', 'PAYLOAD'),
                   type=lambda v: Path(v).resolve(strict=True),
                   help='compare the tablet capability release with the last installed R14')
    p.add_argument('--reference-r13', nargs=2, metavar=('IMAGE', 'PAYLOAD'),
                   type=lambda v: Path(v).resolve(strict=True),
                   help='compare the AWDL transport and board changes against R13')
    p.add_argument('--reference-r12', nargs=2, metavar=('IMAGE', 'PAYLOAD'),
                   type=lambda v: Path(v).resolve(strict=True),
                   help='compare tablet sensors, display link and suspend against R12')
    p.add_argument('--reference-r11', nargs=2, metavar=('IMAGE', 'PAYLOAD'),
                   type=lambda v: Path(v).resolve(strict=True),
                   help='verify the single board job difference against R11')
    p.add_argument('--reference-r10', nargs=2, metavar=('IMAGE', 'PAYLOAD'),
                   type=lambda v: Path(v).resolve(strict=True),
                   help='check the USB service build against the installed R10')
    p.add_argument('--reference-r9i', nargs=2, metavar=('IMAGE', 'PAYLOAD'),
                   type=lambda v: Path(v).resolve(strict=True),
                   help='verify R10 against the installed iPadOS-first R9I')
    p.add_argument('--reference-r8', nargs=2, metavar=('IMAGE', 'PAYLOAD'),
                   type=lambda v: Path(v).resolve(strict=True),
                   help='compare R9 against the installed R8 menu')
    p.add_argument('--reference-r7', nargs=2, metavar=('IMAGE', 'PAYLOAD'),
                   type=lambda v: Path(v).resolve(strict=True),
                   help='compare R8 against the installed R7 menu')
    p.add_argument('--reference-r6', nargs=2, metavar=('IMAGE', 'PAYLOAD'),
                   type=lambda v: Path(v).resolve(strict=True),
                   help='compare R7 against the installed two-layer R6')
    p.add_argument('--out', type=Path, required=True)
    p.add_argument('--control-kernel', type=lambda v: Path(v).resolve(strict=True),
                   help='pinned R20 kernel when --tree is the freshly built R26 trial')
    trials = p.add_mutually_exclusive_group()
    trials.add_argument('--policy-trial', nargs=2, metavar=('PRELINKED', 'NATIVE'),
                        type=lambda v: Path(v).resolve(strict=True),
                        help='verify a separately relinked R23 input policy')
    p.add_argument('--reference-r24', nargs=3, metavar=('IMAGE', 'PAYLOAD', 'RECEIPT'),
                   type=lambda v: Path(v).resolve(strict=True),
                   help='compare an R25 image with the measured R24 control')
    p.add_argument('--reference-r23p', nargs=3, metavar=('IMAGE', 'PAYLOAD', 'RECEIPT'),
                   type=lambda v: Path(v).resolve(strict=True),
                   help='verify the R24 graphics change against the measured R23P control')
    p.add_argument('--reference-r23', nargs=3, metavar=('IMAGE', 'PAYLOAD', 'RECEIPT'),
                   type=lambda v: Path(v).resolve(strict=True),
                   help='R23 policy profiles require the R23 Metal-only control')
    trials.add_argument('--query-trial', nargs=2, metavar=('PRELINKED', 'NATIVE'),
                   type=lambda v: Path(v).resolve(strict=True),
                   help='verify a separate sheng query link against the original R20 runtime tree')
    return p.parse_args()

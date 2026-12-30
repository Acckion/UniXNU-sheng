#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Measure only the real before/after pass-hoist loops on the host, outside image assembly."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile

PIN = "19d7e705ad716b3659908a7bc2eb7536de0b65e0"
ORIGINAL = "d6501a7f62f137eb8a97304e0f62c7c739d2a962c5c651a6d4336f505cdc4176"
MODIFIED = "819cdebbe45caa658a4f8584e5d855cfabd831a81cf5a41332d5881eb6480f6c"
RUST = "rust/metal-plan/src/"
FILE = RUST + "batch_builder.rs"
TABLET = "9cadae2e53fa887fc9c467f6562dac84e0dc77a555210895e56d89a7b470cd28"
DEVICE = Path(__file__).resolve().parents[2]
PATCH = DEVICE / "patches/tablet-gpu/runtime/fuxi-first-slot.patch"


def loop(name, path):
    data = path.read_text()
    start = data.index("if !hoist_seen.is_empty() {")
    end = data.index("if ds_read_only_for_hazards {", data.index("last_hoist = (key, idx);", start))
    return """
#[inline(never)]
fn %s(words: &[Entry], hoist_seen: &mut Table, hoist_targets: &mut Vec<Entry>) {
    %s
    for &(tok,stg,acc) in words { add_hoist(tok,stg,acc); }
}
""" % (name, data[start:end])


MAIN = """
use std::hint::black_box;
use std::time::Instant;
type Entry = (NmResourceToken, u32, u32);
type Table = FxHashMap<(u64, u32, u16, u16), usize>;
type Handler = fn(&[Entry], &mut Table, &mut Vec<Entry>);

fn inputs(count: usize, step: u64, turns: u32, variant: bool) -> Vec<Entry> {
    let mut input = vec![];
    for i in 0..turns {
        for j in 0..count {
            let a = if i % 2 == 0 { j } else { count-1-j };
            let t = NmResourceToken {
                id: if variant && a == 0 { 0 } else { 1 + step * a as u64 },
                generation: if variant { 3+i%3 } else { 1 },
                kind: 1 + if variant { (i%2) as u16 } else { 0 },
                flags: if variant { (i%4) as u16 } else { 0 },
            };
            input.push((t, 1u32<<((a as u32+i)%18), 1+((a as u32+i)%7)));
            if variant { input.push((t, 2, 0)); input.push((t, 16, 7)); }
        }
    }
    input
}

fn time(f: Handler, d: &[Entry], n: usize) -> u128 {
    let (mut h, mut out) = (Table::default(), Vec::new());
    f(d, &mut h, &mut out);
    let start=Instant::now();
    for _ in 0..n {
        f(black_box(d), &mut h, &mut out);
        black_box(&out);
    }
    start.elapsed().as_nanos()
}
fn main() {
    let mut a = Vec::new();
    let mut b = Vec::new();
    let mut total = 0usize;
    let (mut ha,mut hb) = (Table::default(), Table::default());
    for n in [0,1,2,3,4,7,8,16,31,64,80,128,255,256,257,511,512,65534,65535,65536,65537] {
        for step in [1,3,16,32,255,256,257,512,65536] {
            for variant in [true,false] {
                let d = inputs(n,step,if n>512 {2} else {8},variant);
                before(&d,&mut ha,&mut a);
                after(&d,&mut hb,&mut b);
                assert_eq!(a,b);
                total += d.len();
            }
        }
    }
    println!("inputs {}", total);
    for (n,step,turns) in [(1,1,1),(4,1,2),(16,1,4),(64,1,4),(128,3,4),(256,1,4),(64,16,4),(64,256,4),(64,257,4),
                            (64,512,4),(64,65536,4),(512,1,2)] {
        let d = inputs(n,step,turns,false);
        let reps = 400_000 / d.len();
        for i in 0..11 {
            let x;
            let y;
            if i % 2 == 0 {
                x=time(before,&d,reps); y=time(after,&d,reps);
            } else {
                y=time(after,&d,reps); x=time(before,&d,reps);
            }
            println!("{} {} {} {} {} {}",n,step,turns,reps,x,y);
        }
    }
}
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("metal", type=Path)
    parser.add_argument("--reference-index", action="store_true", help="compare unchanged fuxi index to R19")
    args = parser.parse_args()

    def source(name):
        return subprocess.check_output(["git", "-C", args.metal, "show", PIN+":"+name])

    with tempfile.TemporaryDirectory(prefix="sheng-plan-") as tmp:
        root = Path(tmp)
        src = root / FILE
        src.parent.mkdir(parents=True)
        data = source(FILE)
        if hashlib.sha256(data).hexdigest() != ORIGINAL:
            raise ValueError("unexpected baseline")
        src.write_bytes(data)
        left = loop("before", src)
        subprocess.run(["git", "apply", "--no-index", "--whitespace=error", PATCH], cwd=root, check=True)
        if hashlib.sha256(src.read_bytes()).hexdigest() != MODIFIED:
            raise ValueError("unexpected patched source")
        if not args.reference_index:
            subprocess.run(["git", "apply", "--no-index", "--whitespace=error", PATCH.with_name("sheng-pass-index.patch")],
                           cwd=root, check=True)
            if hashlib.sha256(src.read_bytes()).hexdigest() != TABLET:
                raise ValueError("unexpected tablet source")
        right = loop("after", src)
        lib = source(RUST+"lib.rs").decode()
        hasher = lib[lib.index("#[derive(Debug, Default, Clone)]\npub struct FxHasher"):lib.index("pub type FxHashSet")]
        schema = source("schema/rust/src/resource.rs").decode()
        pos = schema.index("pub struct NmResourceToken {")
        token = schema[schema.rindex("#[repr(C)]", 0, pos):schema.index("\n}", pos)+2]
        access = "\n".join(line for line in source(RUST+"sync.rs").decode().splitlines()
                           if line.startswith(("pub const ACCESS_READ:", "pub const ACCESS_WRITE:", "pub const ACCESS_EXEC:")))
        (root/"test.rs").write_text("\n".join((hasher, token, access, left, right, MAIN)))
        subprocess.run(["rustc", "--edition=2021", "-O", "test.rs", "-o", "planner"], cwd=root, check=True)
        text = subprocess.check_output([root/"planner"], text=True).splitlines()
        result = {}
        for line in text[1:]:
            n, step, turns, reps, x, y = map(int, line.split())
            group = result.setdefault((n, step, turns), [[], []])
            for values, elapsed in zip(group, (x, y)):
                values.append(elapsed/reps)
        from statistics import median
        print(json.dumps(dict(kind="host loop only", index="fuxi" if args.reference_index else "sheng",
                         equivalent_inputs=int(text[0].split()[1]), samples=[
            dict(tokens=n, stride=step, repeats=turns, pairs=len(a), r19_ns=round(median(a), 2),
                 r20_ns=round(median(b), 2), change_pct=round(100*(median(b)/median(a)-1), 2),
                 faster_pairs=sum(x>y for x,y in zip(a,b)))
            for (n,step,turns), (a,b) in result.items()]), indent=2))


if __name__ == "__main__":
    main()

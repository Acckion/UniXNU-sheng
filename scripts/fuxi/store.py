# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Fuxi's job-cache serializer verbatim, Kerfand/UniXNU-fuxi 46ca35c,
scripts/build-fuxi-runtime.py lines 174-213. Use only for new owner jobs.
License and attribution are in the device repository LICENSE.
"""
import hashlib
import plistlib
import subprocess


def run(*command):
    subprocess.run(command, check=True)


def merge_launchd_cache(source, daemons, destination, job_environment=None, job_overrides=None):
    original = plistlib.loads(source.read_bytes())
    merged = plistlib.loads(source.read_bytes())
    jobs = merged['LaunchDaemons']
    added = []
    for path in sorted(daemons.glob('*.plist')):
        job = plistlib.loads(path.read_bytes())
        if not job['Label'].startswith('org.unixnu.'):
            raise ValueError('owner service label required: ' + str(path))
        key = '/System/Library/LaunchDaemons/' + path.name
        if key in jobs:
            raise ValueError('OS launchd cache already owns ' + key)
        jobs[key] = job
        added.append(key)
    if not added and not job_environment and not job_overrides:
        raise ValueError('no owner launchd jobs or selected OS job changes')
    for label, environment in (job_environment or {}).items():
        matches = [jobs[key] for key, job in original['LaunchDaemons'].items() if job.get('Label') == label]
        if len(matches) != 1:
            raise ValueError(f'expected one OS launchd job for {label}, found {len(matches)}')
        matches[0].setdefault('EnvironmentVariables', {}).update(environment)
    fields = {'UserName': str, 'EnableTransactions': bool, 'EnablePressuredExit': bool, 'ThrottleInterval': int}
    for label, changes in (job_overrides or {}).items():
        matches = [jobs[key] for key, job in original['LaunchDaemons'].items() if job.get('Label') == label]
        if len(matches) != 1:
            raise ValueError(f'expected one OS launchd job for {label}, found {len(matches)}')
        if not changes or not isinstance(changes, dict) or not set(changes) <= fields.keys():
            raise ValueError('unsupported OS launchd job override: ' + label)
        matches[0].update(changes)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(plistlib.dumps(merged, fmt=plistlib.FMT_XML, sort_keys=False))
    run('plutil', '-convert', 'binary1', destination)
    assert plistlib.loads(destination.read_bytes()) == merged
    return dict(
        source_sha256=hashlib.sha256(source.read_bytes()).hexdigest(),
        output_sha256=hashlib.sha256(destination.read_bytes()).hexdigest(),
        original_jobs=len(original['LaunchDaemons']),
        added_jobs=added,
        serializer='Apple plutil binary1',
    )

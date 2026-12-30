# SPDX-License-Identifier: BSD-2-Clause-Patent
"""Reviewed IOHIDEventService ABI for the sheng J820AP iPadOS 27.0.1 collection."""
from hashlib import sha256

SHA = '38e6d9fa5f789b8228f4617ef4c6d2a3fd8ab564abdc9b62920f1db53fc1780a'
VT = 0xfffffe000834e758  # First method. Slot 7 returns the registered 200-byte class's metaclass.
COUNT = 219
# C2 installs VT, D2 calls the same parent as slot 0. The type-12 factory
# takes integer illuminance and four channels. The color overload is a
# different entry. Never reuse another device's 24A446 addresses.
# IOHIDEvent::vendorDefinedEvent(time, page, usage, version, data, length, options).
# The J820AP factory stores page and usage at 16/18, version and length
# at 20/24, then copies length bytes at 28. Check both identity and size.
VENDOR = 0xfffffe000a1e7f18
VENDOR_SHA = '98c9bcc69d77796d8e35794ffe45964965a8840078a2a098244cc2642a3c293c'
FUNCTIONS = {
    '__ZN10IOHIDEvent18vendorDefinedEventEyjjjPhjj': VENDOR,
    '__ZN17IOHIDEventServiceC2EPK11OSMetaClass': 0xfffffe000a1da5e0,
    '__ZN17IOHIDEventServiceD2Ev': 0xfffffe000a1da650,
    '__ZN10IOHIDEvent23ambientLightSensorEventEyjjjjjj': 0xfffffe000a1e7114,
}


def fixture(path, image):
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != SHA:
        raise ValueError('IOHIDEventService requires the sheng J820AP 24A446 collection')
    collection = image(raw)
    hid = image(raw, collection.entries['com.apple.iokit.IOHIDFamily'][1])
    if not set(FUNCTIONS.values()).issubset(hid.function_starts()):
        raise ValueError('Unexpected IOHIDFamily function table')
    if VENDOR + 284 not in hid.function_starts() or sha256(hid.read(VENDOR, 284)).hexdigest() != VENDOR_SHA:
        raise ValueError('Unexpected J820AP vendor event factory')
    fixups = collection.fixups()
    slots = []
    for index in range(COUNT):
        method, auth, key, diversity, address_diversity = fixups[VT + index * 8]
        if (auth, key, address_diversity) != (1, 0, 1):
            raise ValueError(f'Unexpected IOHIDEventService entry {index}')
        slots.append([hex(method), hex(diversity)])
    if fixups.get(VT + COUNT * 8, (0, 0))[1]:
        raise ValueError('Unexpected IOHIDEventService size')
    bindings = {name: hex(va) for name, va in FUNCTIONS.items()}
    bindings.update({
        '__ZN17IOHIDEventService10gMetaClassE': '0xfffffe000bb413b8',
        '__ZTV17IOHIDEventService': hex(VT - 16),
        '__ZN17IOHIDEventService4freeEv': slots[14][0],
    })
    return dict(kernelcache_sha256=SHA, slots=slots, bindings=bindings)

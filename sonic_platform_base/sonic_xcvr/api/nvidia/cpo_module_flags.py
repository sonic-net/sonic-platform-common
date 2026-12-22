#
# SPDX-FileCopyrightText: NVIDIA CORPORATION & AFFILIATES
# Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
# http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
#

"""
Share the clear-on-read flag fields of an NVIDIA CPO vModule that hold flags
of both its optical engine (OE) and its laser source (ELS).

A read of such a field by either clears the flags of the other. A process
therefore keeps, for each module and field address, the flags it read that
their owner has not read yet.

Only reads through read_shared_flags() keep the flags of the other device. A
read of a wider field that spans such a field, such as the OE's
get_transceiver_info() at start-up, and a read by another process clear them
for good; a condition that persists is latched again by the module. The kept
flags of a module are discarded by discard_kept_flags() when the OE or the ELS
is (re)inserted, so that they are not reported on a new module.

Today the only such field is lower page 00h byte 9 (consts.MODULE_FLAG_BYTE1):
the OE case temperature flags in its low nibble and the ELS supply voltage
flags in its high nibble.
"""

import threading

OE_MODULE_FLAG_BYTE1_BITS = 0x0F
ELS_MODULE_FLAG_BYTE1_BITS = 0xF0

# (sdk_index, address) -> the flags read there that their owner has not read yet
_unread = {}
_unread_lock = threading.Lock()


def _module_of(xcvr_eeprom):
    device = getattr(xcvr_eeprom.reader, '__self__', None)
    sdk_index = getattr(device, 'sdk_index', None)
    if not isinstance(sdk_index, int):
        return None
    return sdk_index


def read_shared_flags(xcvr_eeprom, field_name, bits):
    """
    Read a flag field that the OE and the ELS share, for the device that owns bits.

    Args:
        field_name: the name of the field in the memory map, whose address
            keys the flags kept for the other device
        bits: the bits of the field that the reading device owns

    Returns:
        The field masked to bits, with the flags that a read by the other
        device cleared, or None if the read failed
    """
    value = xcvr_eeprom.read(field_name)
    if value is None:
        return None
    sdk_index = _module_of(xcvr_eeprom)
    if sdk_index is not None:
        key = (sdk_index, xcvr_eeprom.mem_map.get_field(field_name).get_offset())
        with _unread_lock:
            value |= _unread.pop(key, 0)
            remaining = value & ~bits
            if remaining:
                _unread[key] = remaining
    return value & bits


def discard_kept_flags(xcvr_eeprom, field_name, bits):
    """
    For a newly inserted module: discard the flags that read_shared_flags()
    kept for the device owning bits of field_name, so that flags of the
    replaced module are not reported on it without dropping unread flags
    kept for the sibling device. The module's own flags are neither read
    nor cleared.
    """
    sdk_index = _module_of(xcvr_eeprom)
    if sdk_index is None:
        return
    key = (sdk_index, xcvr_eeprom.mem_map.get_field(field_name).get_offset())
    with _unread_lock:
        remaining = _unread.get(key, 0) & ~bits
        if remaining:
            _unread[key] = remaining
        else:
            _unread.pop(key, None)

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

"""Tests for lower page 00h byte 9, which the NVIDIA CPO OE and ELS of a module share."""
from unittest.mock import MagicMock

import pytest

from sonic_platform_base.sonic_xcvr.api.nvidia import cpo_module_flags
from sonic_platform_base.sonic_xcvr.api.nvidia.cpo_els import NvidiaCpoElsCmisApi
from sonic_platform_base.sonic_xcvr.api.nvidia.cpo_module_flags import (
    ELS_MODULE_FLAG_BYTE1_BITS,
    OE_MODULE_FLAG_BYTE1_BITS,
    discard_kept_flags,
    read_shared_flags,
)
from sonic_platform_base.sonic_xcvr.api.nvidia.cpo_oe import NvidiaCpoOeCmisApi
from sonic_platform_base.sonic_xcvr.api.public.elsfp import ElsfpApi
from sonic_platform_base.sonic_xcvr.cpo.cmis import CpoCmisApi
from sonic_platform_base.sonic_xcvr.codes.nvidia.cpo_els import NvidiaCpoElsCodes
from sonic_platform_base.sonic_xcvr.codes.nvidia.cpo_oe import NvidiaCpoOeCodes
from sonic_platform_base.sonic_xcvr.fields import consts
from sonic_platform_base.sonic_xcvr.mem_maps.nvidia.cpo_els import (
    NVIDIA_ELS_MODULE_FLAG_BYTE1,
    NVIDIA_ELS_MODULE_FLAG_BYTE3,
    NVIDIA_ELS_MODULE_STATUS_PAGE,
    NvidiaCpoElsCmisMemMap,
)
from sonic_platform_base.sonic_xcvr.mem_maps.nvidia.cpo_oe import NvidiaCpoOeMemMap
from sonic_platform_base.sonic_xcvr.mem_maps.public.cmis.pages.consts import (
    CMIS_ARCH_PAGES,
    CMIS_EEPROM_PAGE_SIZE,
)
from sonic_platform_base.sonic_xcvr.xcvr_eeprom import XcvrEeprom

FIRMWARE_FAULT_BYTE = 8
VCC_TEMP_FLAG_BYTE = 9
CUSTOM_MON_FLAG_BYTE = 11
# Byte 11 of the B0 mirror, which shifts lower memory up by 128.
B0_CUSTOM_MON_FLAG_BYTE = NVIDIA_ELS_MODULE_STATUS_PAGE * 128 + 128 + CUSTOM_MON_FLAG_BYTE

MODULE_STATE_CHANGED = 1 << 0
# Byte 9: the OE's temperature in the low nibble, the ELS's supply voltage in the high one.
TEMP_HIGH_ALARM = 1 << 0
VCC_HIGH_ALARM = 1 << 4
CUSTOM_MON_HIGH_ALARM = 1 << 4

MODULE_FLAG_BYTES = range(8, 12)


@pytest.fixture(autouse=True)
def _fresh_unread_flags(monkeypatch):
    monkeypatch.setattr(cpo_module_flags, '_unread', {})


class _VModule:
    """The EEPROM of one vModule. Lower page 00h bytes 8-11 clear on read."""

    def __init__(self):
        self.memory = bytearray(CMIS_ARCH_PAGES * CMIS_EEPROM_PAGE_SIZE)
        self.reads = []

    def read(self, offset, size):
        self.reads.append((offset, size))
        data = bytes(self.memory[offset:offset + size])
        for address in range(max(offset, 8), min(offset + size, 12)):
            self.memory[address] = 0
        return data


class _Device:
    """A platform device reading the vModule, as the OE or the ELS of a port."""

    def __init__(self, vmodule, sdk_index=1, asic_index=0):
        self.vmodule = vmodule
        self.sdk_index = sdk_index
        self.asic_index = asic_index

    def read_eeprom(self, offset, size):
        return self.vmodule.read(offset, size)

    def write_eeprom(self, offset, size, data):
        self.vmodule.memory[offset:offset + size] = data
        return True


def _oe_api(vmodule, sdk_index=1, bank=0):
    device = _Device(vmodule, sdk_index)
    mem_map = NvidiaCpoOeMemMap(NvidiaCpoOeCodes, bank=bank)
    return NvidiaCpoOeCmisApi(XcvrEeprom(device.read_eeprom, device.write_eeprom, mem_map))


def _els_api(vmodule, sdk_index=1):
    device = _Device(vmodule, sdk_index)
    mem_map = NvidiaCpoElsCmisMemMap(NvidiaCpoElsCodes)
    return NvidiaCpoElsCmisApi(XcvrEeprom(device.read_eeprom, device.write_eeprom, mem_map),
                               init_cdb_fw_handler=False)


class TestTheElsFlagsAreTheLiveOnes:
    """The B0 copy of the module flags is a static snapshot."""

    def test_the_live_flag_bytes_are_bytes_9_and_11_of_page00(self):
        mem_map = NvidiaCpoElsCmisMemMap(NvidiaCpoElsCodes)
        assert mem_map.get_field(NVIDIA_ELS_MODULE_FLAG_BYTE1).get_offset() == VCC_TEMP_FLAG_BYTE
        assert mem_map.get_field(NVIDIA_ELS_MODULE_FLAG_BYTE3).get_offset() == CUSTOM_MON_FLAG_BYTE

    def test_a_flag_set_only_in_the_live_byte_is_reported(self):
        vmodule = _VModule()
        vmodule.memory[CUSTOM_MON_FLAG_BYTE] = CUSTOM_MON_HIGH_ALARM

        assert _els_api(vmodule).get_non_banked_elsfp_dom_flags()["temperature_alarm_high"] is True

    def test_a_flag_set_only_in_the_b0_mirror_is_not_reported(self):
        vmodule = _VModule()
        vmodule.memory[B0_CUSTOM_MON_FLAG_BYTE] = CUSTOM_MON_HIGH_ALARM

        assert _els_api(vmodule).get_non_banked_elsfp_dom_flags()["temperature_alarm_high"] is False


class TestTheOeAndTheElsBothSeeEachFlag:
    """Bytes 8-11 clear on read, and xcvrd reads the OE's flags before the ELS's."""

    def setup_method(self):
        self.vmodule = _VModule()
        self.oe = _oe_api(self.vmodule)
        self.els = _els_api(self.vmodule)
        self.vmodule.memory[VCC_TEMP_FLAG_BYTE] = TEMP_HIGH_ALARM | VCC_HIGH_ALARM
        self.vmodule.memory[CUSTOM_MON_FLAG_BYTE] = CUSTOM_MON_HIGH_ALARM

    def test_the_vcc_flags_are_the_els_only(self):
        assert not [key for key in self.oe.get_non_banked_transceiver_dom_flags() if key.startswith("vcc")]

    def test_the_els_sees_the_flags_that_the_oe_read_cleared(self):
        assert self.oe.get_non_banked_transceiver_dom_flags()["tempHAlarm"] is True
        assert self.vmodule.memory[VCC_TEMP_FLAG_BYTE] == 0

        flags = self.els.get_non_banked_elsfp_dom_flags()
        assert flags["voltage_alarm_high"] is True
        assert flags["temperature_alarm_high"] is True

    def test_the_oe_sees_the_flags_that_the_els_read_cleared(self):
        assert self.els.get_non_banked_elsfp_dom_flags()["voltage_alarm_high"] is True

        assert self.oe.get_non_banked_transceiver_dom_flags()["tempHAlarm"] is True

    def test_each_of_them_sees_a_flag_once(self):
        self.oe.get_non_banked_transceiver_dom_flags()
        self.els.get_non_banked_elsfp_dom_flags()

        assert self.oe.get_non_banked_transceiver_dom_flags()["tempHAlarm"] is False
        flags = self.els.get_non_banked_elsfp_dom_flags()
        assert flags["voltage_alarm_high"] is False
        assert flags["temperature_alarm_high"] is False

    def test_a_flag_latched_again_is_seen_again(self):
        self.oe.get_non_banked_transceiver_dom_flags()
        self.els.get_non_banked_elsfp_dom_flags()
        self.vmodule.memory[VCC_TEMP_FLAG_BYTE] = TEMP_HIGH_ALARM | VCC_HIGH_ALARM

        assert self.els.get_non_banked_elsfp_dom_flags()["voltage_alarm_high"] is True
        assert self.oe.get_non_banked_transceiver_dom_flags()["tempHAlarm"] is True

    def test_the_banks_of_the_oe_read_as_one(self):
        """xcvrd reads the module-wide flags once per OE, through any of its banks."""
        other_bank = _oe_api(self.vmodule, bank=1)
        self.oe.get_non_banked_transceiver_dom_flags()

        assert other_bank.get_non_banked_transceiver_dom_flags()["tempHAlarm"] is False

    def test_the_els_does_not_clear_the_firmware_fault_flags(self):
        self.vmodule.memory[FIRMWARE_FAULT_BYTE] = MODULE_STATE_CHANGED
        self.els.get_non_banked_elsfp_status_flags()

        assert self.vmodule.memory[FIRMWARE_FAULT_BYTE] == MODULE_STATE_CHANGED

    def test_another_module_does_not_share_the_flags(self):
        other = _VModule()
        other_els = _els_api(other, sdk_index=2)
        self.oe.get_non_banked_transceiver_dom_flags()

        assert other_els.get_non_banked_elsfp_dom_flags()["voltage_alarm_high"] is False


class TestAnInsertedModuleGetsNoKeptFlags:
    """xcvrd reads the OE's transceiver info and the ELS's info when a module is inserted."""

    def setup_method(self):
        self.vmodule = _VModule()
        self.oe = _oe_api(self.vmodule)
        self.els = _els_api(self.vmodule)
        self.vmodule.memory[VCC_TEMP_FLAG_BYTE] = TEMP_HIGH_ALARM | VCC_HIGH_ALARM

    def test_the_els_info_drops_the_flags_kept_for_the_els(self, monkeypatch):
        monkeypatch.setattr(ElsfpApi, 'get_elsfp_info', lambda self: {})
        self.oe.get_non_banked_transceiver_dom_flags()

        assert self.els.get_elsfp_info() == {}
        assert self.els.get_non_banked_elsfp_dom_flags()["voltage_alarm_high"] is False

    def test_the_els_info_keeps_the_flags_kept_for_the_oe(self, monkeypatch):
        monkeypatch.setattr(ElsfpApi, 'get_elsfp_info', lambda self: {})
        self.els.get_non_banked_elsfp_dom_flags()

        assert self.els.get_elsfp_info() == {}
        assert self.oe.get_non_banked_transceiver_dom_flags()["tempHAlarm"] is True

    def test_the_oe_info_drops_the_flags_kept_for_the_oe(self, monkeypatch):
        monkeypatch.setattr(CpoCmisApi, 'get_transceiver_info', lambda self: None)
        self.els.get_non_banked_elsfp_dom_flags()

        assert self.oe.get_transceiver_info() is None
        assert self.oe.get_non_banked_transceiver_dom_flags()["tempHAlarm"] is False

    def test_the_oe_info_keeps_the_flags_kept_for_the_els(self, monkeypatch):
        monkeypatch.setattr(CpoCmisApi, 'get_transceiver_info', lambda self: None)
        self.oe.get_non_banked_transceiver_dom_flags()

        assert self.oe.get_transceiver_info() is None
        assert self.els.get_non_banked_elsfp_dom_flags()["voltage_alarm_high"] is True

    def test_another_module_keeps_its_flags(self):
        other = _VModule()
        other.memory[VCC_TEMP_FLAG_BYTE] = VCC_HIGH_ALARM
        _oe_api(other, sdk_index=2).get_non_banked_transceiver_dom_flags()

        discard_kept_flags(self.els.xcvr_eeprom, NVIDIA_ELS_MODULE_FLAG_BYTE1, ELS_MODULE_FLAG_BYTE1_BITS)

        assert _els_api(other, sdk_index=2).get_non_banked_elsfp_dom_flags()["voltage_alarm_high"] is True


class TestTheOeReadsOnlyTheFlagsItPublishes:
    """The other clear-on-read bytes are left to their owner."""

    def setup_method(self):
        self.vmodule = _VModule()
        self.oe = _oe_api(self.vmodule)

    def _read_flag_bytes(self):
        return {address for offset, size in self.vmodule.reads
                for address in range(offset, offset + size) if address in MODULE_FLAG_BYTES}

    def test_the_dom_flags_read_byte_9_only(self):
        self.oe.get_non_banked_transceiver_dom_flags()

        assert self._read_flag_bytes() == {VCC_TEMP_FLAG_BYTE}

    def test_the_dom_flags_do_not_clear_the_els_temperature_flags(self):
        self.vmodule.memory[CUSTOM_MON_FLAG_BYTE] = CUSTOM_MON_HIGH_ALARM
        self.oe.get_non_banked_transceiver_dom_flags()

        assert self.vmodule.memory[CUSTOM_MON_FLAG_BYTE] == CUSTOM_MON_HIGH_ALARM

    def test_the_dom_flags_are_the_case_temperature_ones(self):
        assert sorted(self.oe.get_non_banked_transceiver_dom_flags()) == \
            ['tempHAlarm', 'tempHWarn', 'tempLAlarm', 'tempLWarn']

    @pytest.mark.parametrize("state, lpmode", [(1, True), (3, False)])
    def test_lpmode_reads_the_module_state_only(self, state, lpmode):
        self.oe.is_flat_memory = MagicMock(return_value=False)
        self.oe.get_lpmode_support = MagicMock(return_value=True)
        self.vmodule.memory[3] = state << 1

        assert self.oe.get_lpmode() is lpmode
        assert (3, 1) in self.vmodule.reads
        assert self._read_flag_bytes() == set()


class TestReadSharedFlags:

    def test_a_device_that_names_no_module_reads_the_field_as_is(self):
        xcvr_eeprom = MagicMock()
        xcvr_eeprom.read.return_value = 0x11

        assert read_shared_flags(xcvr_eeprom, consts.MODULE_FLAG_BYTE1, OE_MODULE_FLAG_BYTE1_BITS) == 0x01
        assert cpo_module_flags._unread == {}

    def test_the_flags_are_kept_at_the_address_of_the_field(self):
        vmodule = _VModule()
        vmodule.memory[VCC_TEMP_FLAG_BYTE] = TEMP_HIGH_ALARM | VCC_HIGH_ALARM
        _oe_api(vmodule).get_non_banked_transceiver_dom_flags()

        assert cpo_module_flags._unread == {(1, VCC_TEMP_FLAG_BYTE): VCC_HIGH_ALARM}

    def test_another_field_does_not_get_the_flags_of_byte_9(self):
        vmodule = _VModule()
        vmodule.memory[VCC_TEMP_FLAG_BYTE] = VCC_HIGH_ALARM
        _oe_api(vmodule).get_non_banked_transceiver_dom_flags()
        els = _els_api(vmodule)

        assert read_shared_flags(els.xcvr_eeprom, NVIDIA_ELS_MODULE_FLAG_BYTE3, 0xF0) == 0
        assert read_shared_flags(els.xcvr_eeprom, NVIDIA_ELS_MODULE_FLAG_BYTE1, 0xF0) == VCC_HIGH_ALARM

    def test_a_failed_read_keeps_the_unread_flags(self):
        vmodule = _VModule()
        vmodule.memory[VCC_TEMP_FLAG_BYTE] = VCC_HIGH_ALARM
        _oe_api(vmodule).get_non_banked_transceiver_dom_flags()
        els = _els_api(vmodule)
        read = els.xcvr_eeprom.read
        els.xcvr_eeprom.read = lambda field: None if field == NVIDIA_ELS_MODULE_FLAG_BYTE1 else read(field)

        assert els.get_non_banked_elsfp_dom_flags() is None
        els.xcvr_eeprom.read = read
        assert els.get_non_banked_elsfp_dom_flags()["voltage_alarm_high"] is True

    def test_a_failed_byte_11_read_keeps_the_voltage_flags(self):
        vmodule = _VModule()
        vmodule.memory[VCC_TEMP_FLAG_BYTE] = VCC_HIGH_ALARM
        _oe_api(vmodule).get_non_banked_transceiver_dom_flags()
        els = _els_api(vmodule)
        read = els.xcvr_eeprom.read
        els.xcvr_eeprom.read = lambda field: None if field == NVIDIA_ELS_MODULE_FLAG_BYTE3 else read(field)

        assert els.get_non_banked_elsfp_dom_flags() is None
        els.xcvr_eeprom.read = read
        assert els.get_non_banked_elsfp_dom_flags()["voltage_alarm_high"] is True

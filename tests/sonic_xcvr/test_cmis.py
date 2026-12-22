from unittest.mock import patch
from mock import MagicMock
import copy
import pytest
import traceback
import random
from sonic_platform_base.sonic_xcvr.api.public.cmis import CmisApi, CMIS_VDM_KEY_TO_DB_PREFIX_KEY_MAP, THRESHOLD_TYPE_STR_MAP
from sonic_platform_base.sonic_xcvr.api.public.cmis import FLAG_TYPE_STR_MAP, CMIS_XCVR_INFO_DEFAULT_DICT
from sonic_platform_base.sonic_xcvr.api.public.cdb_fw import CmisCdbFw
from sonic_platform_base.sonic_xcvr.mem_maps.public.cmis import (
    CmisMemMap,
    CMIS_ARCH_PAGES,
    CMIS_EEPROM_PAGE_SIZE,
)
from sonic_platform_base.sonic_xcvr.mem_maps.public.cmis.pages.page import CmisPage
from sonic_platform_base.sonic_xcvr.mem_maps.public.cmis.pages import CmisAdministrativeLowerPage
from sonic_platform_base.sonic_xcvr.xcvr_eeprom import XcvrEeprom
from sonic_platform_base.sonic_xcvr.codes.public.cmis import CmisCodes
from sonic_platform_base.sonic_xcvr.codes.public.sff8024 import Sff8024
from sonic_platform_base.sonic_xcvr.fields import consts
from sonic_platform_base.sonic_xcvr.fields import cdb_consts

# Bytes per bank in the optoe linear EEPROM file (32 KiB).
BYTES_PER_BANK = CMIS_ARCH_PAGES * CMIS_EEPROM_PAGE_SIZE


class TestCmisMemMap:
    """
    Unit tests for CmisMemMap.
    """

    codes = CmisCodes

    @staticmethod
    def _field_layout(mem_map):
        return {name: (field.get_offset(), field.get_size(), type(field))
                for name, field in mem_map._get_all_fields().items()}

    @staticmethod
    def _mem_map_without(*pages, bank=0):
        class Reduced(CmisMemMap):
            UNSUPPORTED_PAGES = pages
        return Reduced(CmisCodes, bank=bank)

    def test_unsupported_pages_default_changes_nothing(self):
        assert CmisMemMap.UNSUPPORTED_PAGES == ()
        numbers = [page.page for page in CmisMemMap(self.codes).pages]
        assert numbers == [0x00, 0x00, 0x01, 0x02, 0x10, 0x11, 0x12, 0x13, 0x2F, 0x9F]

    def test_unsupported_pages_are_not_registered_and_the_others_are_kept(self):
        mem_map = self._mem_map_without(0x12, 0x13, bank=1)
        assert [page.page for page in mem_map.pages] == \
            [0x00, 0x00, 0x01, 0x02, 0x10, 0x11, 0x2F, 0x9F]

    def test_unsupported_page_fields_exclusive_to_it_are_absent(self):
        mem_map = self._mem_map_without(0x13)
        for name in (consts.TRANS_LOOPBACK_FIELD, consts.LOOPBACK_CAPABILITY,
                     consts.MEDIA_OUTPUT_LOOPBACK, consts.HOST_INPUT_LOOPBACK):
            with pytest.raises(KeyError):
                mem_map.get_field(name)

    def test_unsupported_page_leaves_the_shared_groups_with_the_other_pages_members(self):
        """Page 12h shares Module Monitors with 01h and Lane Status with 11h."""
        reference = CmisMemMap(self.codes)
        mem_map = self._mem_map_without(0x12)

        dropped = {name for page in reference.pages if page.page == 0x12
                   for group in page.fields.values() for field in group
                   for name in [field.name, *field.get_fields()]
                   # Generic bit names (Bit4...) are shared by many fields
                   if not name.startswith("Bit")}
        shared = {consts.MODULE_MONITORS_FIELD, consts.LANE_DATAPATH_STATUS_FIELD}
        expected = {k: v for k, v in self._field_layout(reference).items()
                    if k not in dropped and k not in shared}
        actual = self._field_layout(mem_map)

        assert not dropped & set(actual)
        assert {k: v for k, v in actual.items() if k not in shared} == expected
        # The shared groups remain, still provided by the other pages.
        assert shared <= set(actual)

    # The linear_offset() tests encode the optoe driver's linear addressing
    # contract: each bank is a 256-page (32 KiB) block in the EEPROM
    # file, and the lower 128 bytes of page 00h are not shifted.

    @pytest.mark.parametrize("bank", [0, 1, 2, 3])
    @pytest.mark.parametrize("offset", [0, 1, 64, 127])
    def test_linear_offset_lower_memory_invariant_across_banks(self, bank, offset):
        """Lower memory (page 0, offset < 128) maps to the same linear
        offset for every bank."""
        assert CmisPage.linear_offset(0, bank, offset) == offset

    @pytest.mark.parametrize("page,offset", [
        (0x00, 128),    # Upper page 00h, first byte
        (0x00, 255),    # Upper page 00h, last byte
        (0x01, 200),    # Page 01h, advertising region
        (0x10, 128),    # First banked page per CMIS spec
        (0x11, 154),    # TX power monitor region
        (0x9F, 134),    # CDB reply length
    ])
    def test_linear_offset_bank_zero_matches_legacy_linear_offset(self, page, offset):
        """With bank=0, linear_offset() must collapse to the pre-banking
        formula (page * 128 + offset). Guards against silent regression
        for existing single-bank consumers."""
        assert CmisPage.linear_offset(page, 0, offset) == page * CMIS_EEPROM_PAGE_SIZE + offset

    @pytest.mark.parametrize("bank", [1, 2, 3])
    @pytest.mark.parametrize("page,offset", [
        (0x10, 128),    # First banked page per CMIS spec
        (0x11, 200),    # TX power monitor region
        (0x12, 222),    # Laser tuning page
        (0x60, 150),    # Mid banked range
        (0x9E, 200),    # Last banked page before CDB region
        (0xB0, 128),    # First banked page after CDB region
        (0xFF, 255),    # Last banked page
    ])
    def test_linear_offset_banked_pages_shift_by_32kb_per_bank(self, bank, page, offset):
        """Banked pages (10h-9Eh and B0h-FFh) shift by exactly bank * 32 KiB
        versus bank 0. This is the formula's load-bearing invariant."""
        bank0 = CmisPage.linear_offset(page, 0, offset)
        bankn = CmisPage.linear_offset(page, bank, offset)
        assert bankn - bank0 == bank * BYTES_PER_BANK

    @pytest.mark.parametrize("bank", [1, 2, 3])
    @pytest.mark.parametrize("page,offset", [
        # Pages 00h-0Fh: non-banked per CMIS 5.x
        (0x00, 128),    # Upper page 00h, first byte
        (0x00, 255),    # Upper page 00h, last byte
        (0x01, 142),    # BanksSupported field byte
        (0x05, 200),    # Mid non-banked range
        (0x0F, 255),    # Last spec-defined non-banked page
        # Pages 9Fh-AFh: CDB region, also treated as non-banked here
        (0x9F, 128),    # First CDB page
        (0xA5, 200),    # Mid CDB range
        (0xAF, 255),    # Last CDB page
    ])
    def test_linear_offset_non_banked_pages_share_offset_across_banks(self, bank, page, offset):
        """Pages 00h-0Fh and CDB pages 9Fh-AFh produce the same linear offset
        regardless of the bank argument: linear_offset() clamps bank to 0
        because there is no reason to write the BankSelect register for these
        pages."""
        bank0 = CmisPage.linear_offset(page, 0, offset)
        bankn = CmisPage.linear_offset(page, bank, offset)
        assert bankn == bank0

    @pytest.mark.parametrize("bank,page,offset,expected", [
        # bank=0 baseline: formula collapses to page * 128 + offset
        (0, 0x00, 128, 128),
        (0, 0x10, 128, 0x10 * 128 + 128),                    # 2176
        # Banked page (>= 0x10, not in CDB range) shifts by bank * 32KiB
        (1, 0x10, 128, BYTES_PER_BANK + 0x10 * 128 + 128),   # 34944
        (3, 0xFF, 255, (3 * 256 + 0xFF) * 128 + 255),        # 131199
        # Non-banked page (< 0x10) clamps to bank 0 regardless of self.bank
        (1, 0x00, 128, 128),
        (2, 0x05, 200, 0x05 * 128 + 200),                    # 840
        # CDB pages 9Fh-AFh also clamp to bank 0
        (3, 0xAF, 255, 0xAF * 128 + 255),                    # 22655
    ])
    def test_linear_offset_specific_worked_examples(self, bank, page, offset, expected):
        """Concrete numeric checks for both branches of the clamp, so a
        future reader can verify the formula without redoing the arithmetic."""
        assert CmisPage.linear_offset(page, bank, offset) == expected

    @pytest.mark.parametrize("api_method", ["freeze_vdm_stats", "unfreeze_vdm_stats"])
    @pytest.mark.parametrize("raw_data", [None, bytearray()], ids=["read-failed", "empty-read"])
    def test_vdm_freeze_request_skips_write_when_control_byte_is_unavailable(
            self, api_method, raw_data):
        mem_map = CmisMemMap(self.codes)
        freeze_request = mem_map.get_field(consts.VDM_FREEZE_REQUEST)
        reader = MagicMock(return_value=raw_data)
        writer = MagicMock()
        api = CmisApi(XcvrEeprom(reader, writer, mem_map))
        reader.reset_mock()

        assert getattr(api, api_method)() is False
        reader.assert_called_once_with(freeze_request.get_offset(), 1)
        writer.assert_not_called()

    @pytest.mark.parametrize("api_method, initial_value, expected_value", [
        ("freeze_vdm_stats", 0x55, 0xD5),
        ("unfreeze_vdm_stats", 0xD5, 0x55),
        ("freeze_vdm_stats", 0x00, 0x80),
    ])
    def test_vdm_freeze_request_preserves_other_control_bits(
            self, api_method, initial_value, expected_value):
        """FreezeRequest is Page 2Fh byte 144 bit 7 in CMIS 5.4."""
        mem_map = CmisMemMap(self.codes)
        freeze_request = mem_map.get_field(consts.VDM_FREEZE_REQUEST)
        reader = MagicMock(return_value=bytes([initial_value]))
        writer = MagicMock(return_value=True)
        api = CmisApi(XcvrEeprom(reader, writer, mem_map))
        reader.reset_mock()

        assert getattr(api, api_method)() is True
        reader.assert_called_once_with(freeze_request.get_offset(), 1)
        writer.assert_called_once_with(
            freeze_request.get_offset(), 1, bytearray([expected_value]))

    @pytest.mark.parametrize("bank", [0, 1])
    @pytest.mark.parametrize("page", [0x01, 0x10, 0x9F, 0xB0, 0xFF])
    @pytest.mark.parametrize("offset", [0, 1, 127])
    def test_linear_offset_rejects_lower_memory_offset_in_upper_memory(self, bank, page, offset):
        """CMIS offsets 0-127 are lower memory, which is fixed and has no paging.
        As a result, any offset < 128 should raise on every page other than 0.
        """
        with pytest.raises(ValueError):
            CmisPage.linear_offset(page, bank, offset)

    @pytest.mark.parametrize("bank", [0, 1])
    @pytest.mark.parametrize("page", [0x00, 0x01, 0x10, 0x9F, 0xB0, 0xFF])
    @pytest.mark.parametrize("offset", [256, 300])
    def test_linear_offset_rejects_offset_past_end_of_page(self, bank, page, offset):
        """A page ends at offset 255; anything higher would land on a following page."""
        with pytest.raises(ValueError, match="valid offsets in upper memory are 128-255"):
            CmisPage.linear_offset(page, bank, offset)


class TestCmisAdministrativeLowerPage:
    """Lower memory addressing, unpaged and when mirrored onto a page."""

    MIRROR_PAGE = 0xB0

    @pytest.mark.parametrize("offset", [0, 14, 127])
    def test_default_page_is_linear_offset(self, offset):
        # Unpaged lower memory is the first 128 bytes of the EEPROM file.
        assert CmisAdministrativeLowerPage(CmisCodes).getaddr(offset) == offset

    @pytest.mark.parametrize("offset", [0, 14, 127])
    def test_mirrored_page_lands_in_upper_half(self, offset):
        # Only upper memory is pageable, so if the lower-memory page is remapped
        # elsewhere, its contents should occupy bytes 128-255.
        page = CmisAdministrativeLowerPage(CmisCodes, page=self.MIRROR_PAGE)
        assert page.getaddr(offset) == \
            CmisPage.linear_offset(self.MIRROR_PAGE, 0, CMIS_EEPROM_PAGE_SIZE + offset)

    @pytest.mark.parametrize("offset", [128, 200, 255])
    def test_mirrored_page_rejects_offset_outside_lower_memory(self, offset):
        # A mirrored lower memory is still 128 bytes; anything past it would
        # land beyond the end of the mirror page.
        lower = CmisAdministrativeLowerPage(CmisCodes, page=self.MIRROR_PAGE)
        with pytest.raises(ValueError):
            lower.getaddr(offset)

    def test_mirrored_page_fields_all_within_upper_half(self):
        page = CmisAdministrativeLowerPage(CmisCodes, page=self.MIRROR_PAGE)
        first = CmisPage.linear_offset(self.MIRROR_PAGE, 0, CMIS_EEPROM_PAGE_SIZE)
        end = first + CMIS_EEPROM_PAGE_SIZE
        fields = [f for contribs in page.fields.values() for f in contribs]
        assert fields
        for field in fields:
            assert first <= field.get_offset() < end, field.name


class TestCmis(object):
    codes = CmisCodes
    mem_map = CmisMemMap(codes)
    reader = MagicMock(return_value=None)
    writer = MagicMock()
    eeprom = XcvrEeprom(reader, writer, mem_map)
    old_read_func = eeprom.read
    api = CmisApi(eeprom)

    def clear_cache(self, method_name=None):
        """
        Clear cached API return values for methods decorated with read_only_cached_api_return.
        If method_name is provided, clear only that cache; otherwise clear all caches.
        """
        if method_name:
            cache_name = f'_{method_name}_cache'
            if hasattr(self.api, cache_name):
                delattr(self.api, cache_name)
        else:
            for attr in list(self.api.__dict__.keys()):
                if attr.startswith('_') and attr.endswith('_cache'):
                    delattr(self.api, attr)

    def setup_method(self, method):
        """Clear cached values and CDB handler state before each test case."""
        self.clear_cache()
        self.api._cdb_fw_hdlr = None
        self.api._init_cdb_fw_handler = False

    @pytest.mark.parametrize("mock_response, expected", [
        ("1234567890", "1234567890"),
        ("ABCD", "ABCD")
    ])
    def test_get_model(self, mock_response, expected):
        """
        Verify all api access valid fields
        """
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.read.return_value = mock_response
        result = self.api.get_model()
        assert result == expected

    def test_get_cable_length_type(self):
        assert self.api.get_cable_length_type() == "Length Cable Assembly(m)"

    @pytest.mark.parametrize("mock_response, expected", [
        ("0.0", "0.0"),
        ("1.2", "1.2")
    ])
    def test_get_cable_length(self, mock_response, expected):
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.read.return_value = mock_response
        result = self.api.get_cable_length()
        assert result == expected

    @pytest.mark.parametrize("mock_response, expected", [
        ("0.0", "0.0"),
        ("1.2", "1.2")
    ])
    def test_get_vendor_rev(self, mock_response, expected):
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.read.return_value = mock_response
        result = self.api.get_vendor_rev()
        assert result == expected

    @pytest.mark.parametrize("mock_response, expected", [
        ("100000000", "100000000")
    ])
    def test_get_serial(self, mock_response, expected):
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.read.return_value = mock_response
        result = self.api.get_serial()
        assert result == expected

    @pytest.mark.parametrize("mock_response, expected", [
        (
            'QSFP-DD Double Density 8X Pluggable Transceiver',
            'QSFP-DD Double Density 8X Pluggable Transceiver'
        )
    ])
    def test_get_module_type(self, mock_response, expected):
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.read.return_value = mock_response
        result = self.api.get_module_type()
        assert result == expected

    @pytest.mark.parametrize("mock_response, expected", [
        ("LC", "LC")
    ])
    def test_get_connector_type(self, mock_response, expected):
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.read.return_value = mock_response
        result = self.api.get_connector_type()
        assert result == expected

    @pytest.mark.parametrize("mock_response, expected", [
        ([0, 1], '0.1')
    ])
    def test_get_module_hardware_revision(self, mock_response, expected):
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.read.side_effect = mock_response
        self.api.is_flat_memory = MagicMock()
        self.api.is_flat_memory.return_value = False
        result = self.api.get_module_hardware_revision()
        assert result == expected

    @pytest.mark.parametrize("mock_response, expected", [
        ([5,0], '5.0')
    ])
    def test_get_cmis_rev(self, mock_response, expected):
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.read.side_effect = mock_response
        result = self.api.get_cmis_rev()
        assert result == expected

    @pytest.mark.parametrize("rev_str, expected", [
        ("5.3", True),    # CMIS 5.3 -> PasswordCmdResult defined
        ("5.4", True),    # CMIS 5.4
        ("6.0", True),    # CMIS 6.0
        ("5.2", False),   # CMIS 5.2 -> register reserved
        ("4.0", False),   # CMIS 4.0
        ("None.None", False),  # unreadable revision
        ("", False),      # unparseable
    ])
    def test_supports_password_cmd_result(self, rev_str, expected):
        """_supports_password_cmd_result gates on CMIS >= 5.3"""
        self.api.get_cmis_rev = MagicMock(return_value=rev_str)
        try:
            assert self.api._supports_password_cmd_result() is expected
        finally:
            # self.api is shared across tests; leaving the mock in place would
            # make every later get_cmis_rev() caller see this revision.
            del self.api.get_cmis_rev

    @patch("sonic_platform_base.sonic_xcvr.api.public.cdb_fw.time.sleep", MagicMock())
    def test_read_password_cmd_result_polls_past_in_progress(self):
        """_read_password_cmd_result polls past 'in progress'/unreadable states"""
        self.api.xcvr_eeprom.read = MagicMock(side_effect=[
            consts.PASSWORD_RESULT_IN_PROGRESS,
            None,  # module may reject reads until the result is determined
            consts.PASSWORD_RESULT_HOST_ACCEPTED,
        ])
        assert self.api._read_password_cmd_result() == consts.PASSWORD_RESULT_HOST_ACCEPTED
        assert self.api.xcvr_eeprom.read.call_count == 3

    @patch("sonic_platform_base.sonic_xcvr.api.public.cdb_fw.time.sleep", MagicMock())
    def test_read_password_cmd_result_timeout(self):
        """_read_password_cmd_result returns None when the result never resolves"""
        self.api.xcvr_eeprom.read = MagicMock(return_value=consts.PASSWORD_RESULT_IN_PROGRESS)
        assert self.api._read_password_cmd_result() is None

    def test_enter_password_via_memory_write_fails(self):
        """enter_password_via_memory returns False when the Password Entry Area write fails"""
        self.api.xcvr_eeprom.write = MagicMock(return_value=False)
        self.api._supports_password_cmd_result = MagicMock(return_value=True)
        self.api.xcvr_eeprom.read = MagicMock()
        assert self.api.enter_password_via_memory(0x00001011) is False
        self.api.xcvr_eeprom.write.assert_called_once_with(consts.PASSWORD_ENTRY, 0x00001011)
        # Write failed -> PasswordCmdResult is never read
        self.api.xcvr_eeprom.read.assert_not_called()

    def test_enter_password_via_memory_pre_5_3_best_effort(self):
        """enter_password_via_memory is best-effort on pre-5.3 without reading PasswordCmdResult"""
        self.api.xcvr_eeprom.write = MagicMock(return_value=True)
        self.api._supports_password_cmd_result = MagicMock(return_value=False)
        self.api.xcvr_eeprom.read = MagicMock()
        assert self.api.enter_password_via_memory(0x00001011) is True
        self.api.xcvr_eeprom.write.assert_called_once_with(consts.PASSWORD_ENTRY, 0x00001011)
        self.api.xcvr_eeprom.read.assert_not_called()

    @pytest.mark.parametrize("result_code, expected", [
        (consts.PASSWORD_RESULT_HOST_ACCEPTED, True),
        (consts.PASSWORD_RESULT_MODULE_ACCEPTED, True),
        (consts.PASSWORD_RESULT_NOT_ACCEPTED, False),
        (consts.PASSWORD_RESULT_NOT_SUPPORTED, True),  # no confirmation -> best-effort
    ])
    def test_enter_password_via_memory_result_codes(self, result_code, expected):
        """enter_password_via_memory honors PasswordCmdResult on CMIS 5.3+"""
        self.api.xcvr_eeprom.write = MagicMock(return_value=True)
        self.api._supports_password_cmd_result = MagicMock(return_value=True)
        self.api._read_password_cmd_result = MagicMock(return_value=result_code)
        assert self.api.enter_password_via_memory(0x00001011) is expected

    def test_enter_password_via_memory_result_undetermined_best_effort(self):
        """enter_password_via_memory is best-effort when PasswordCmdResult can't be determined"""
        self.api.xcvr_eeprom.write = MagicMock(return_value=True)
        self.api._supports_password_cmd_result = MagicMock(return_value=True)
        self.api._read_password_cmd_result = MagicMock(return_value=None)
        assert self.api.enter_password_via_memory(0x00001011) is True

    @pytest.mark.parametrize("mock_response, expected", [
        ("ModuleReady", "ModuleReady")
    ])
    def test_get_module_state(self, mock_response, expected):
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.read.return_value = mock_response
        result = self.api.get_module_state()
        assert result == expected

    @pytest.mark.parametrize("mock_response, expected", [
        ("No Fault detected", "No Fault detected")
    ])
    def test_get_module_fault_cause(self, mock_response, expected):
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.read.return_value = mock_response
        result = self.api.get_module_fault_cause()
        assert result == expected

    @pytest.mark.parametrize("mock_response, expected", [
        ([0, 1], '0.1'),
        # A failed register read must not be stringified into a version
        ([None, 1], 'N/A'),
        ([None, None], 'N/A'),
    ])
    def test_get_module_active_firmware(self, mock_response, expected):
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.read.side_effect = mock_response
        self.api.is_flat_memory = MagicMock()
        self.api.is_flat_memory.return_value = False
        result = self.api.get_module_active_firmware()
        assert result == expected

    @pytest.mark.parametrize("mock_response, expected", [
        ([0, 1], '0.1'),
        ([1, None], 'N/A'),
        ([None, None], 'N/A'),
    ])
    def test_get_module_inactive_firmware(self, mock_response, expected):
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.read.side_effect = mock_response
        result = self.api.get_module_inactive_firmware()
        assert result == expected

    @pytest.mark.parametrize("mock_response, expected", [
        ([True, 55.0], 55.0),
        ([False, 55.0], 'N/A'),
        ([True, None], None),
    ])
    def test_get_module_temperature(self, mock_response, expected):
        self.api.get_temperature_support = MagicMock()
        self.api.get_temperature_support.return_value = mock_response[0]
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.read.return_value = mock_response[1]
        result = self.api.get_module_temperature()
        assert result == expected

    @pytest.mark.parametrize("mock_response, expected", [
        ([True, 3.0], 3.0),
        ([False, 3.0], 'N/A'),
        ([True, None], None),
    ])
    def test_get_voltage(self, mock_response, expected):
        self.api.get_voltage_support = MagicMock()
        self.api.get_voltage_support.return_value = mock_response[0]
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.read.return_value = mock_response[1]
        result = self.api.get_voltage()
        assert result == expected

    def test_is_copper(self):
      with patch.object(self.api, 'xcvr_eeprom') as mock_eeprom:
         mock_eeprom.read = MagicMock()
         mock_eeprom.read.return_value = None
         assert self.api.is_copper() is None
         self.api.get_module_media_type = MagicMock()
         self.api.get_module_media_type.return_value = "passive_copper_media_interface"
         assert self.api.is_copper()
         self.api.get_module_media_type.return_value = "active_cable_media_interface"
         assert not self.api.is_copper()
         self.api.get_module_media_type.return_value = "sm_media_interface"
         assert not self.api.is_copper()

    @pytest.mark.parametrize("mock_response, expected", [
        # Test case 1: No application advertisement
        (None, False),
        # Test case 2: Empty application advertisement
        ({}, False),
        # Test case 3: Non-LPO host electrical interface
        ({
            1: {
                'host_electrical_interface_id': '400GAUI-8 C2M (Annex 120E)',  # ID 17, not LPO
                'module_media_interface_id': '400GBASE-DR4 (Cl 124)'
            }
        }, False),
        # Test case 4: LPO host electrical interface LEI-100G-PAM4-1 (ID 32)
        ({
            1: {
                'host_electrical_interface_id': 'LEI-100G-PAM4-1',  # LPO
                'module_media_interface_id': '100GBASE-DR (Cl 140)'
            }
        }, True),
        # Test case 5: LPO host electrical interface LEI-200G-PAM4-2 (ID 33)
        ({
            1: {
                'host_electrical_interface_id': 'LEI-200G-PAM4-2',  # LPO
                'module_media_interface_id': '200GBASE-DR2 (Clause 138)'
            }
        }, True),
        # Test case 6: LPO host electrical interface LEI-400G-PAM4-4 (ID 34)
        ({
            1: {
                'host_electrical_interface_id': 'LEI-400G-PAM4-4',  # LPO
                'module_media_interface_id': '400GBASE-DR4 (Cl 124)'
            }
        }, True),
        # Test case 7: LPO host electrical interface LEI-800G-PAM4-8 (ID 35)
        ({
            1: {
                'host_electrical_interface_id': 'LEI-800G-PAM4-8',  # LPO
                'module_media_interface_id': '800GBASE-DR8 (placeholder)'
            }
        }, True),
        # Test case 8: LPO SM media interface 100G-DR1-LPO (ID 151)
        ({
            1: {
                'host_electrical_interface_id': '100GAUI-2 C2M (Annex 135G)',
                'module_media_interface_id': '100G-DR1-LPO'  # LPO
            }
        }, True),
        # Test case 9: LPO SM media interface 200G-DR2-LPO (ID 152)
        ({
            1: {
                'host_electrical_interface_id': '200GAUI-4 C2M (Annex 120E)',
                'module_media_interface_id': '200G-DR2-LPO'  # LPO
            }
        }, True),
        # Test case 10: LPO SM media interface 400G-DR4-LPO (ID 153)
        ({
            1: {
                'host_electrical_interface_id': '400GAUI-8 C2M (Annex 120E)',
                'module_media_interface_id': '400G-DR4-LPO'  # LPO
            }
        }, True),
        # Test case 11: LPO SM media interface 800G-DR8-LPO (ID 154)
        ({
            1: {
                'host_electrical_interface_id': '800GAUI-16 C2M (Annex 120C)',
                'module_media_interface_id': '800G-DR8-LPO'  # LPO
            }
        }, True),
        # Test case 12: Multiple applications, one with LPO
        ({
            1: {
                'host_electrical_interface_id': '400GAUI-8 C2M (Annex 120E)',  # Non-LPO
                'module_media_interface_id': '400GBASE-DR4 (Cl 124)'
            },
            2: {
                'host_electrical_interface_id': 'LEI-200G-PAM4-2',  # LPO
                'module_media_interface_id': '200GBASE-DR2 (Clause 138)'
            }
        }, True),
        # Test case 13: Both host and media interfaces match LPO
        ({
            1: {
                'host_electrical_interface_id': 'LEI-400G-PAM4-4',  # LPO
                'module_media_interface_id': '400G-DR4-LPO'  # LPO
            }
        }, True),
        # Test case 14: Application with missing keys
        ({
            1: {
                'host_electrical_interface_id': '100GAUI-2 C2M (Annex 135G)',
                # Missing module_media_interface_id
            },
            2: {
                # Missing host_electrical_interface_id
                'module_media_interface_id': '100GBASE-DR (Cl 140)'
            }
        }, False),
    ])
    def test_is_lpo(self, mock_response, expected):
        """Test is_lpo() method with various application advertisement scenarios"""
        with patch.object(self.api, 'get_application_advertisement') as mock_get_app_adv:
            mock_get_app_adv.return_value = mock_response
            result = self.api.is_lpo()
            assert result == expected

    @pytest.mark.parametrize("mock_response, expected", [
        (False, False)
    ])
    def test_is_flat_memory(self, mock_response, expected):
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.read.return_value = mock_response
        result = self.api.is_flat_memory()
        assert result == expected

    @pytest.mark.parametrize("mock_response, expected", [
        (False, True)
    ])
    def test_get_temperature_support(self, mock_response, expected):
        self.api.is_flat_memory = MagicMock()
        self.api.is_flat_memory.return_value = mock_response
        result = self.api.get_temperature_support()
        assert result == expected

    @pytest.mark.parametrize("mock_response, expected", [
        (False, True)
    ])
    def test_get_voltage_support(self, mock_response, expected):
        self.api.is_flat_memory = MagicMock()
        self.api.is_flat_memory.return_value = mock_response
        result = self.api.get_voltage_support()
        assert result == expected

    @pytest.mark.parametrize("mock_response, expected", [
        ([False, True], True)
    ])
    def test_get_rx_los_support(self, mock_response, expected):
        self.api.is_flat_memory = MagicMock()
        self.api.is_flat_memory.return_value = mock_response[0]
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.read.return_value = mock_response[1]
        result = self.api.get_rx_los_support()
        assert result == expected

    @pytest.mark.parametrize("mock_response, expected", [
        ([False, True], True)
    ])
    def test_get_tx_cdr_lol_support(self, mock_response, expected):
        self.api.is_flat_memory = MagicMock()
        self.api.is_flat_memory.return_value = mock_response[0]
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.read.return_value = mock_response[1]
        result = self.api.get_tx_cdr_lol_support()
        assert result == expected

    @pytest.mark.parametrize("mock_response, expected", [
        ([True, {'TxCDRLOL1': 0}], [False]),
        ([False, {'TxCDRLOL1': 0}], ['N/A','N/A','N/A','N/A','N/A','N/A','N/A','N/A']),
        ([None, None], None),
        ([True, None], None)
    ])
    def test_get_tx_cdr_lol(self, mock_response, expected):
        self.api.get_tx_cdr_lol_support = MagicMock()
        self.api.get_tx_cdr_lol_support.return_value = mock_response[0]
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.read.return_value = mock_response[1]
        result = self.api.get_tx_cdr_lol()
        assert result == expected

    @pytest.mark.parametrize("mock_response, expected", [
        ([True, {'RxLOS1': 0}], [False]),
        ([False, {'RxLOS1': 0}], ['N/A','N/A','N/A','N/A','N/A','N/A','N/A','N/A']),
        ([None, None], None),
        ([True, None], None)
    ])
    def test_get_rx_los(self, mock_response, expected):
        self.api.get_rx_los_support = MagicMock()
        self.api.get_rx_los_support.return_value = mock_response[0]
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.read.return_value = mock_response[1]
        result = self.api.get_rx_los()
        assert result == expected

    @pytest.mark.parametrize("mock_response, expected", [
        ([False, True], True)
    ])
    def test_get_rx_cdr_lol_support(self, mock_response, expected):
        self.api.is_flat_memory = MagicMock()
        self.api.is_flat_memory.return_value = mock_response[0]
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.read.return_value = mock_response[1]
        result = self.api.get_rx_cdr_lol_support()
        assert result == expected

    @pytest.mark.parametrize("mock_response, expected", [
        ([True, {'RxCDRLOL1': 0}], [False]),
        ([False, {'RxCDRLOL1': 0}], ['N/A','N/A','N/A','N/A','N/A','N/A','N/A','N/A']),
        ([None, None], None),
        ([True, None], None)
    ])
    def test_get_rx_cdr_lol(self, mock_response, expected):
        self.api.get_rx_cdr_lol_support = MagicMock()
        self.api.get_rx_cdr_lol_support.return_value = mock_response[0]
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.read.return_value = mock_response[1]
        result = self.api.get_rx_cdr_lol()
        assert result == expected

    @pytest.mark.parametrize("mock_response, expected", [
        (
            {
                consts.TX_POWER_HIGH_ALARM_FLAG: {'TxPowerHighAlarmFlag1': 0},
                consts.TX_POWER_LOW_ALARM_FLAG: {'TxPowerLowAlarmFlag1': 0},
                consts.TX_POWER_HIGH_WARN_FLAG: {'TxPowerHighWarnFlag1': 0},
                consts.TX_POWER_LOW_WARN_FLAG: {'TxPowerLowWarnFlag1': 0}
            },
            {
                'tx_power_high_alarm': {'TxPowerHighAlarmFlag1': False},
                'tx_power_low_alarm': {'TxPowerLowAlarmFlag1': False},
                'tx_power_high_warn': {'TxPowerHighWarnFlag1': False},
                'tx_power_low_warn': {'TxPowerLowWarnFlag1': False}
            }
        ),
        (None, None)
    ])
    def test_get_tx_power_flag(self, mock_response, expected):
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.read.return_value = mock_response
        result = self.api.get_tx_power_flag()
        assert result == expected

    @pytest.mark.parametrize("mock_response, expected", [
        (
            {
                consts.TX_BIAS_HIGH_ALARM_FLAG: {'TxBiasHighAlarmFlag1': 0},
                consts.TX_BIAS_LOW_ALARM_FLAG: {'TxBiasLowAlarmFlag1': 0},
                consts.TX_BIAS_HIGH_WARN_FLAG: {'TxBiasHighWarnFlag1': 0},
                consts.TX_BIAS_LOW_WARN_FLAG: {'TxBiasLowWarnFlag1': 0}
            },
            {
                'tx_bias_high_alarm': {'TxBiasHighAlarmFlag1': False},
                'tx_bias_low_alarm': {'TxBiasLowAlarmFlag1': False},
                'tx_bias_high_warn': {'TxBiasHighWarnFlag1': False},
                'tx_bias_low_warn': {'TxBiasLowWarnFlag1': False}
            }
        ),
        (None, None)
    ])
    def test_get_tx_bias_flag(self, mock_response, expected):
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.read.return_value = mock_response
        result = self.api.get_tx_bias_flag()
        assert result == expected

    @pytest.mark.parametrize("mock_response, expected", [
        (
            {
                consts.RX_POWER_HIGH_ALARM_FLAG: {'RxPowerHighAlarmFlag1': 0},
                consts.RX_POWER_LOW_ALARM_FLAG: {'RxPowerLowAlarmFlag1': 0},
                consts.RX_POWER_HIGH_WARN_FLAG: {'RxPowerHighWarnFlag1': 0},
                consts.RX_POWER_LOW_WARN_FLAG: {'RxPowerLowWarnFlag1': 0}
            },
            {
                'rx_power_high_alarm': {'RxPowerHighAlarmFlag1': False},
                'rx_power_low_alarm': {'RxPowerLowAlarmFlag1': False},
                'rx_power_high_warn': {'RxPowerHighWarnFlag1': False},
                'rx_power_low_warn': {'RxPowerLowWarnFlag1': False}
            }
        ),
        (None, None)
    ])
    def test_get_rx_power_flag(self, mock_response, expected):
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.read.return_value = mock_response
        result = self.api.get_rx_power_flag()
        assert result == expected

    @pytest.mark.parametrize("mock_response, expected", [
        ({'TxOutputStatus1': 1}, {'TxOutputStatus1': True}),
        (None, None),
    ])
    def test_get_tx_output_status(self, mock_response, expected):
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.read.return_value = mock_response
        result = self.api.get_tx_output_status()
        assert result == expected

    @pytest.mark.parametrize("mock_response, expected", [
        ({'RxOutputStatus1': 1}, {'RxOutputStatus1': True}),
        (None, None),
    ])
    def test_get_rx_output_status(self, mock_response, expected):
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.read.return_value = mock_response
        result = self.api.get_rx_output_status()
        assert result == expected

    @pytest.mark.parametrize("mock_response, expected", [
        ([False, True], True)
    ])
    def test_get_tx_bias_support(self, mock_response, expected):
        self.api.is_flat_memory = MagicMock()
        self.api.is_flat_memory.return_value = mock_response[0]
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.read.return_value = mock_response[1]
        result = self.api.get_tx_bias_support()
        assert result == expected

    @pytest.mark.parametrize("mock_response, expected", [
        ([True, 2, {'LaserBiasTx1Field': 2, 'LaserBiasTx2Field': 2, 'LaserBiasTx3Field': 2, 'LaserBiasTx4Field': 2, 'LaserBiasTx5Field': 2, 'LaserBiasTx6Field': 2, 'LaserBiasTx7Field': 2, 'LaserBiasTx8Field': 2}],
        [8, 8, 8, 8, 8, 8, 8, 8]),
        ([True, 3, {'LaserBiasTx1Field': 2, 'LaserBiasTx2Field': 2, 'LaserBiasTx3Field': 2, 'LaserBiasTx4Field': 2, 'LaserBiasTx5Field': 2, 'LaserBiasTx6Field': 2, 'LaserBiasTx7Field': 2, 'LaserBiasTx8Field': 2}],
        [2, 2, 2, 2, 2, 2, 2, 2]),
        ([False, 0, {'LaserBiasTx1Field': 0}], ['N/A','N/A','N/A','N/A','N/A','N/A','N/A','N/A']),
        ([None, 0, None], None)
    ])
    def test_get_tx_bias(self, mock_response, expected):
        self.api.get_tx_bias_support = MagicMock()
        self.api.get_tx_bias_support.return_value = mock_response[0]
        self.api.xcvr_eeprom.read = MagicMock()
        # Deep copied because get_tx_bias() scales the dict it reads in place, and
        # mock_response is a literal owned by the parametrize mark above: mutating it
        # would leak the scaled values into any later run of this case, e.g. when a
        # subclass re-runs this suite against another api.
        self.api.xcvr_eeprom.read.side_effect = copy.deepcopy(mock_response[1:])
        result = self.api.get_tx_bias()
        assert result == expected

    def test_get_tx_bias_neg(self):
        self.api.get_tx_bias_support = MagicMock(return_value=True)
        self.api.xcvr_eeprom.read = MagicMock()
        # scale_raw is None, verify no crash
        self.api.xcvr_eeprom.read.return_value = None
        self.api.get_tx_bias()
        # scale_raw is 1, tx_bias is None, verify no crash
        self.api.xcvr_eeprom.read.side_effect = [1, None]
        self.api.get_tx_bias()

    @pytest.mark.parametrize("mock_response, expected", [
        ([False, True], True)
    ])
    def test_get_tx_power_support(self, mock_response, expected):
        self.api.is_flat_memory = MagicMock()
        self.api.is_flat_memory.return_value = mock_response[0]
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.read.return_value = mock_response[1]
        result = self.api.get_tx_power_support()
        assert result == expected

    @pytest.mark.parametrize("mock_response, expected", [
        (
            [
                True,
                {
                    'OpticalPowerTx1Field': 0, 'OpticalPowerTx2Field': 0,
                    'OpticalPowerTx3Field': 0, 'OpticalPowerTx4Field': 0,
                    'OpticalPowerTx5Field': 0, 'OpticalPowerTx6Field': 0,
                    'OpticalPowerTx7Field': 0, 'OpticalPowerTx8Field': 0
                }
            ],
            [0, 0, 0, 0, 0, 0, 0, 0]
        ),
        ([False, {'OpticalPowerTx1Field': 0}], ['N/A','N/A','N/A','N/A','N/A','N/A','N/A','N/A']),
        ([True, None], None)
    ])
    def test_get_tx_power(self, mock_response, expected):
        self.api.get_tx_power_support = MagicMock()
        self.api.get_tx_power_support.return_value = mock_response[0]
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.read.return_value = mock_response[1]
        result = self.api.get_tx_power()
        assert result == expected

    @pytest.mark.parametrize("mock_response, expected", [
        ([False, True], True)
    ])
    def test_get_rx_power_support(self, mock_response, expected):
        self.api.is_flat_memory = MagicMock()
        self.api.is_flat_memory.return_value = mock_response[0]
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.read.return_value = mock_response[1]
        result = self.api.get_rx_power_support()
        assert result == expected

    @pytest.mark.parametrize("mock_response, expected", [
        (
            [
                True,
                {
                    'OpticalPowerRx1Field': 0, 'OpticalPowerRx2Field': 0,
                    'OpticalPowerRx3Field': 0, 'OpticalPowerRx4Field': 0,
                    'OpticalPowerRx5Field': 0, 'OpticalPowerRx6Field': 0,
                    'OpticalPowerRx7Field': 0, 'OpticalPowerRx8Field': 0
                }
            ],
            [0, 0, 0, 0, 0, 0, 0, 0]
        ),
        ([False, {'OpticalPowerRx1Field': 0}], ['N/A','N/A','N/A','N/A','N/A','N/A','N/A','N/A']),
        ([True, None], None)
    ])
    def test_get_rx_power(self, mock_response, expected):
        self.api.get_rx_power_support = MagicMock()
        self.api.get_rx_power_support.return_value = mock_response[0]
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.read.return_value = mock_response[1]
        result = self.api.get_rx_power()
        assert result == expected

    @pytest.mark.parametrize("mock_response, expected", [
        ([False, True], True)
    ])
    def test_get_tx_fault_support(self, mock_response, expected):
        self.api.is_flat_memory = MagicMock()
        self.api.is_flat_memory.return_value = mock_response[0]
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.read.return_value = mock_response[1]
        result = self.api.get_tx_fault_support()
        assert result == expected

    @pytest.mark.parametrize("mock_response, expected", [
        ([True, {'TxFault1': 0}], [False]),
        ([False, {'TxFault1': 0}], ['N/A','N/A','N/A','N/A','N/A','N/A','N/A','N/A']),
        ([None, None], None),
        ([True, None], None)
    ])
    def test_get_tx_fault(self, mock_response, expected):
        self.api.get_tx_fault_support = MagicMock()
        self.api.get_tx_fault_support.return_value = mock_response[0]
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.read.return_value = mock_response[1]
        result = self.api.get_tx_fault()
        assert result == expected

    @pytest.mark.parametrize("mock_response, expected", [
        ([False, True], True)
    ])
    def test_get_tx_los_support(self, mock_response, expected):
        self.api.is_flat_memory = MagicMock()
        self.api.is_flat_memory.return_value = mock_response[0]
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.read.return_value = mock_response[1]
        result = self.api.get_tx_los_support()
        assert result == expected

    @pytest.mark.parametrize("mock_response, expected", [
        ([True, {'TxLOS1': 0}], [False]),
        ([False, {'TxLOS1': 0}], ['N/A','N/A','N/A','N/A','N/A','N/A','N/A','N/A']),
        ([None, None], None),
        ([True, None], None)
    ])
    def test_get_tx_los(self, mock_response, expected):
        self.api.get_tx_los_support = MagicMock()
        self.api.get_tx_los_support.return_value = mock_response[0]
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.read.return_value = mock_response[1]
        result = self.api.get_tx_los()
        assert result == expected

    @pytest.mark.parametrize("mock_response, expected", [
        ([False, True], True)
    ])
    def test_get_tx_disable_support(self, mock_response, expected):
        self.api.is_flat_memory = MagicMock()
        self.api.is_flat_memory.return_value = mock_response[0]
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.read.return_value = mock_response[1]
        result = self.api.get_tx_disable_support()
        assert result == expected

    @pytest.mark.parametrize("mock_response, expected", [
        ([True, 0x00], [False, False, False, False, False, False, False, False]),
        ([False, 0x00], ['N/A','N/A','N/A','N/A','N/A','N/A','N/A','N/A']),
        ([None, None], None),
        ([True, None], None)
    ])
    def test_get_tx_disable(self, mock_response, expected):
        self.api.get_tx_disable_support = MagicMock()
        self.api.get_tx_disable_support.return_value = mock_response[0]
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.read.return_value = mock_response[1]
        result = self.api.get_tx_disable()
        assert result == expected

    @pytest.mark.parametrize("input_param",[
        (True), (False)
    ])
    def test_tx_disable(self,input_param):
        self.api.tx_disable(input_param)

    @pytest.mark.parametrize("mock_response, expected", [
        ([True, 0x00], 0),
        ([False, 0x00], 'N/A'),
        ([None, None], None)
    ])
    def test_get_tx_disable_channel(self, mock_response, expected):
        self.api.get_tx_disable_support = MagicMock()
        self.api.get_tx_disable_support.return_value = mock_response[0]
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.read.return_value = mock_response[1]
        result = self.api.get_tx_disable_channel()
        assert result == expected

    @pytest.mark.parametrize("mock_response, input_param",[
        (0, (0xff, True)),
        (0, (0, True)),
        (None, (0, False))
    ])
    def test_tx_disable_channel(self, mock_response, input_param):
        self.api.get_tx_disable_channel = MagicMock()
        self.api.get_tx_disable_channel.return_value = mock_response
        self.api.tx_disable_channel(*input_param)

    @pytest.mark.parametrize("mock_response, expected", [
        ([True, {'RxLOS1': 0}], [False]),
        ([False, {'RxLOS1': 0}], ['N/A', 'N/A', 'N/A', 'N/A', 'N/A', 'N/A', 'N/A', 'N/A']),
        ([None, None], None),
        ([True, None], None)
    ])
    def test_get_rx_los(self, mock_response, expected):
        self.api.get_rx_los_support = MagicMock()
        self.api.get_rx_los_support.return_value = mock_response[0]
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.read.return_value = mock_response[1]
        result = self.api.get_rx_los()
        assert result == expected

    @pytest.mark.parametrize("mock_response, expected", [
        ([False, True], True)
    ])
    def test_get_rx_disable_support(self, mock_response, expected):
        self.api.is_flat_memory = MagicMock()
        self.api.is_flat_memory.return_value = mock_response[0]
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.read.return_value = mock_response[1]
        result = self.api.get_rx_disable_support()
        assert result == expected

    @pytest.mark.parametrize("mock_response, expected", [
        ([True, 0x00], [False, False, False, False, False, False, False, False]),
        ([False, 0x00], ['N/A', 'N/A', 'N/A', 'N/A', 'N/A', 'N/A', 'N/A', 'N/A']),
        ([None, None], None),
        ([True, None], None)
    ])
    def test_get_rx_disable(self, mock_response, expected):
        self.api.get_rx_disable_support = MagicMock()
        self.api.get_rx_disable_support.return_value = mock_response[0]
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.read.return_value = mock_response[1]
        result = self.api.get_rx_disable()
        assert result == expected

    @pytest.mark.parametrize("input_param", [
        (True), (False)
    ])
    def test_rx_disable(self, input_param):
        rc = self.api.rx_disable(input_param)
        assert(rc != None)

    @pytest.mark.parametrize("mock_response, expected", [
        ([True, 0x00], 0),
        ([False, 0x00], 'N/A'),
        ([None, None], None)
    ])
    def test_get_rx_disable_channel(self, mock_response, expected):
        self.api.get_rx_disable_support = MagicMock()
        self.api.get_rx_disable_support.return_value = mock_response[0]
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.read.return_value = mock_response[1]
        result = self.api.get_rx_disable_channel()
        assert result == expected

    @pytest.mark.parametrize("mock_response, input_param", [
        (0, (0xff, True)),
        (0, (0, True)),
        (0, (0, False)),
        (0, (1, False)),
        (0, (1, True)),
        (None, (0, False))
    ])
    def test_rx_disable_channel(self, mock_response, input_param):
        self.api.get_rx_disable_channel = MagicMock()
        self.api.get_rx_disable_channel.return_value = mock_response
        self.api.xcvr_eeprom.write = MagicMock()
        self.api.xcvr_eeprom.write.return_value = mock_response
        rc = self.api.rx_disable_channel(*input_param)
        assert(rc != None)

    @pytest.mark.parametrize("mock_response, expected", [
        (1, ['TuningComplete']),
        (62, ['TargetOutputPowerOOR', 'FineTuningOutOfRange', 'TuningNotAccepted',
              'InvalidChannel', 'WavelengthUnlocked']),
    ])
    def test_get_laser_tuning_summary(self, mock_response, expected):
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.read.return_value = mock_response
        result = self.api.get_laser_tuning_summary()
        assert result == expected

    def test_get_power_override(self):
        self.api.get_power_override()

    def test_set_power_override(self):
        self.api.set_power_override(None, None)
    @pytest.mark.parametrize("mock_response, expected", [
        (False, True)
    ])
    def test_get_transceiver_thresholds_support(self, mock_response, expected):
        self.api.is_flat_memory = MagicMock()
        self.api.is_flat_memory.return_value = mock_response
        result = self.api.get_transceiver_thresholds_support()
        assert result == expected

    @pytest.mark.parametrize("mock_response, expected", [
        (None, False),
        ('Power Class 1', False),
        ('Power Class 8', True),
    ])
    def test_get_lpmode_support(self, mock_response, expected):
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.read.return_value = mock_response
        result = self.api.get_lpmode_support()
        assert result == expected

    def test_get_power_override_support(self, ):
        result = self.api.get_power_override_support()
        assert result == False

    @pytest.mark.parametrize("mock_response, expected", [
        ("sm_media_interface", "sm_media_interface")
    ])
    def test_get_module_media_type(self, mock_response, expected):
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.read.return_value = mock_response
        result = self.api.get_module_media_type()
        assert result == expected

    @pytest.mark.parametrize("mock_response, expected", [
        ("400GAUI-8 C2M (Annex 120E)", "400GAUI-8 C2M (Annex 120E)")
    ])
    def test_get_host_electrical_interface(self, mock_response, expected):
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.read.return_value = mock_response
        result = self.api.get_host_electrical_interface()
        assert result == expected

    @pytest.mark.parametrize("mock_response1, mock_response2, expected", [
            ("sm_media_interface", "400ZR", "400ZR"),
            ("nm_850_media_interface", "100GE BiDi", "100GE BiDi"),
            ("passive_copper_media_interface", "Copper cable", "Copper cable"),
            ("active_cable_media_interface", "Active Loopback module", "Active Loopback module"),
            ("base_t_media_interface", "1000BASE-T (Clause 40)", "1000BASE-T (Clause 40)"),
            ("ABCD", "ABCD", "Unknown media interface")
    ])
    def test_get_module_media_interface(self, mock_response1, mock_response2, expected):
        self.api.get_module_media_type = MagicMock()
        self.api.get_module_media_type.return_value = mock_response1
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.read.return_value = mock_response2
        result = self.api.get_module_media_interface()
        assert result == expected

    @pytest.mark.parametrize("mock_response, expected", [
        ('Copper cable', False),
        ('400ZR', True),
        # FOIC-named media interfaces (e.g. 800G-ZR+ FOIC, no 'ZR' substring)
        # are coherent too; only reachable when CoherentPagesSupported is
        # unavailable (mocked read() below defaults to None).
        ('FOIC1.4-DO (G.709.3/Y.1331.3)', True),
    ])
    def test_is_coherent_module(self, mock_response, expected):
        self.clear_cache('is_coherent_module')
        # CoherentPagesSupported unavailable: force the string-matching
        # fallback path regardless of what earlier tests left behind on the
        # shared self.api.xcvr_eeprom mock.
        self.api.xcvr_eeprom.read = MagicMock(return_value=None)
        self.api.get_module_media_interface = MagicMock()
        self.api.get_module_media_interface.return_value = mock_response
        result = self.api.is_coherent_module()
        assert result == expected

    @pytest.mark.parametrize("mock_response, expected", [
        (1, True),
        (0, False),
    ])
    def test_is_coherent_module_coherent_pages_bit(self, mock_response, expected):
        # On CMIS 5.3+, CoherentPagesSupported is advertised and takes
        # precedence over the media interface name (which is deliberately
        # left un-mocked / not matching 'ZR' or 'FOIC', to prove the bit
        # alone decides this).
        self.clear_cache('is_coherent_module')
        self.api.get_module_media_interface = MagicMock(return_value='Copper cable')
        def mock_read(field):
            if field == consts.CMIS_MAJOR_REVISION:
                return 5
            if field == consts.CMIS_MINOR_REVISION:
                return 3
            if field == consts.COHERENT_PAGES_SUPPORTED:
                return mock_response
            return None
        self.api.xcvr_eeprom.read = MagicMock(side_effect=mock_read)
        result = self.api.is_coherent_module()
        assert result == expected

    @pytest.mark.parametrize("cmis_minor, mintf, expected", [
        (2, '400ZR', True),
        (2, 'Copper cable', False),
    ])
    def test_is_coherent_module_ignores_reserved_bit_pre_5_3(self, cmis_minor, mintf, expected):
        # Byte 142 bit 4 is Reserved prior to CMIS 5.3 (OIF-CMIS-05.2 Table
        # 8-41). A pre-5.3 module may report this bit as 0 (the spec's
        # convention for reserved bits) or 1 (not spec-guaranteed, but not
        # excluded either) while still being a real coherent module - the
        # bit must never override the media interface name check for
        # modules that predate the bit's definition.
        self.clear_cache('is_coherent_module')
        self.api.get_module_media_interface = MagicMock(return_value=mintf)
        def mock_read(field):
            if field == consts.CMIS_MAJOR_REVISION:
                return 5
            if field == consts.CMIS_MINOR_REVISION:
                return cmis_minor
            if field == consts.COHERENT_PAGES_SUPPORTED:
                return 0
            return None
        self.api.xcvr_eeprom.read = MagicMock(side_effect=mock_read)
        result = self.api.is_coherent_module()
        assert result == expected

    def test_is_coherent_module_unknown_cmis_revision_falls_back(self):
        # CmisMajorRevision/CmisMinorRevision reads failing (None) must not
        # crash the (major, minor) >= (5, 3) comparison; behave as if the
        # bit is untrustworthy and use the string-matching fallback.
        self.clear_cache('is_coherent_module')
        self.api.get_module_media_interface = MagicMock(return_value='400ZR')
        self.api.xcvr_eeprom.read = MagicMock(return_value=None)
        result = self.api.is_coherent_module()
        assert result is True

    @pytest.mark.parametrize("mintf", [
        '400ZR',
        'FOIC1.4-DO (G.709.3/Y.1331.3)',
    ])
    def test_is_coherent_module_name_match_overrides_cleared_bit(self, mintf):
        # A CMIS 5.3+ coherent module that mis-advertises
        # CoherentPagesSupported as 0 while still naming a coherent media
        # interface must stay coherent: the bit can only add detection, it
        # must never drop a module the name match already covers. This
        # guarantees no regression vs. the pre-bit ('ZR'/'FOIC') behavior.
        self.clear_cache('is_coherent_module')
        self.api.get_module_media_interface = MagicMock(return_value=mintf)
        def mock_read(field):
            if field == consts.CMIS_MAJOR_REVISION:
                return 5
            if field == consts.CMIS_MINOR_REVISION:
                return 3
            if field == consts.COHERENT_PAGES_SUPPORTED:
                return 0
            return None
        self.api.xcvr_eeprom.read = MagicMock(side_effect=mock_read)
        assert self.api.is_coherent_module() is True

    def test_is_coherent_module_media_interface_none_uses_bit(self):
        # get_module_media_interface() returns None when the media interface
        # EEPROM read fails. The name check must not crash on None (it is not
        # iterable) - is_coherent_module() has to fall through to the
        # CoherentPagesSupported bit on CMIS 5.3+.
        self.clear_cache('is_coherent_module')
        self.api.get_module_media_interface = MagicMock(return_value=None)
        def mock_read(field):
            if field == consts.CMIS_MAJOR_REVISION:
                return 5
            if field == consts.CMIS_MINOR_REVISION:
                return 3
            if field == consts.COHERENT_PAGES_SUPPORTED:
                return 1
            return None
        self.api.xcvr_eeprom.read = MagicMock(side_effect=mock_read)
        assert self.api.is_coherent_module() is True

    def test_page_support_advt_bitdecode_exposes_coherent_bit(self):
        # PAGE_SUPPORT_ADVT_FIELD uses bitdecode, so it decodes each advertised
        # bit individually instead of collapsing byte 142 into one shifted
        # integer. With only bit 4 set the coherent bit is True and the
        # neighbouring VDM / diagnostic bits stay False.
        data = bytearray([0x10])  # only byte-142 bit 4 set
        decoded = self.mem_map.get_field(consts.PAGE_SUPPORT_ADVT_FIELD).decode(data)
        assert decoded[consts.COHERENT_PAGES_SUPPORTED] is True
        assert decoded[consts.VDM_SUPPORTED] is False
        assert decoded[consts.DIAG_PAGE_SUPPORT_ADVT_FIELD] is False
        # still individually addressable, as is_coherent_module() reads it
        coherent = self.mem_map.get_field(consts.COHERENT_PAGES_SUPPORTED)
        assert bool(coherent.decode(data)) is True

    @pytest.mark.parametrize("mock_response1, mock_response2, expected", [
        (True, '1', 0 ),
        (False, None, 0),
        (False, '500', 5000.0),
        (False, '1000', 10000.0),
        (False, '5000', 5000.0),
        (False, '60000', 60000.0),
    ])
    def test_get_datapath_init_duration(self, mock_response1, mock_response2, expected):
        self.api.is_flat_memory = MagicMock()
        self.api.is_flat_memory.return_value = mock_response1
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.read.return_value = mock_response2
        result = self.api.get_datapath_init_duration()
        assert result == expected

    @pytest.mark.parametrize("mock_response1, mock_response2, expected", [
        (True, '10', 0 ),
        (False, None, 0),
        (False, '50', 50.0),
        (False, '6000000', 6000000.0),
    ])
    def test_get_datapath_deinit_duration(self, mock_response1, mock_response2, expected):
        self.api.is_flat_memory = MagicMock()
        self.api.is_flat_memory.return_value = mock_response1
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.read.return_value = mock_response2
        result = self.api.get_datapath_deinit_duration()
        assert result == expected

    @pytest.mark.parametrize("mock_response1, mock_response2, expected", [
        (True, '10', 0 ),
        (False, None, 0),
        (False, '8', 8.0),
        (False, '5000000', 5000000.0),
    ])
    def test_get_datapath_tx_turnon_duration(self, mock_response1, mock_response2, expected):
        self.api.is_flat_memory = MagicMock()
        self.api.is_flat_memory.return_value = mock_response1
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.read.return_value = mock_response2
        result = self.api.get_datapath_tx_turnon_duration()
        assert result == expected

    @pytest.mark.parametrize("mock_response1, mock_response2, expected", [
        (True, '1', 0 ),
        (False, None, 0),
        (False, '6', 6.0),
        (False, '80000', 80000.0),
    ])
    def test_get_datapath_tx_turnoff_duration(self, mock_response1, mock_response2, expected):
        self.api.is_flat_memory = MagicMock()
        self.api.is_flat_memory.return_value = mock_response1
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.read.return_value = mock_response2
        result = self.api.get_datapath_tx_turnoff_duration()
        assert result == expected

    @pytest.mark.parametrize("mock_response1, mock_response2, expected", [
        (True, '10', 0 ),
        (False, None, 0),
        (False, '8', 8.0),
        (False, '5000000', 5000000.0),
    ])
    def test_get_module_pwr_up_duration(self, mock_response1, mock_response2, expected):
        self.api.is_flat_memory = MagicMock()
        self.api.is_flat_memory.return_value = mock_response1
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.read.return_value = mock_response2
        result = self.api.get_module_pwr_up_duration()
        assert result == expected

    @pytest.mark.parametrize("mock_response1, mock_response2, expected", [
        (True, '1', 0 ),
        (False, None, 3000.0),
        (False, '6', 3000.0),
        (False, '50', 3000.0),
        (False, '500', 3000.0),
        (False, '3000', 3000.0),
        (False, '5000', 5000.0),
        (False, '80000', 80000.0),
    ])
    def test_get_module_pwr_down_duration(self, mock_response1, mock_response2, expected):
        self.api.is_flat_memory = MagicMock()
        self.api.is_flat_memory.return_value = mock_response1
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.read.return_value = mock_response2
        result = self.api.get_module_pwr_down_duration()
        assert result == expected

    @pytest.mark.parametrize("mock_response, expected", [
        (8, 8)
    ])
    def test_get_host_lane_count(self, mock_response, expected):
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.read.return_value = mock_response
        result = self.api.get_host_lane_count()
        assert result == expected

    @pytest.mark.parametrize("appl, expected", [
        (0, 0),
        (1, 4),
        (2, 1),
        (3, 0)
    ])
    @patch('sonic_platform_base.sonic_xcvr.api.public.cmis.CmisApi.get_application_advertisement', MagicMock(return_value =
        {
            1: {
                'host_electrical_interface_id': '400GAUI-8 C2M (Annex 120E)',
                'module_media_interface_id': '400GBASE-DR4 (Cl 124)',
                'media_lane_count': 4,
                'host_lane_count': 8,
                'host_lane_assignment_options': 1,
                'media_lane_assignment_options': 1
            },
            2: {
                'host_electrical_interface_id': '100GAUI-2 C2M (Annex 135G)',
                'module_media_interface_id': '100G-LR/100GBASE-LR1 (Cl 140)',
                'media_lane_count': 1,
                'host_lane_count': 2,
                'host_lane_assignment_options': 85,
                'media_lane_assignment_options': 15
            }
        }
    ))
    def test_get_media_lane_count(self, appl, expected):
        result = self.api.get_media_lane_count(appl)
        assert result == expected

    @pytest.mark.parametrize("appl, appl_advt, expected", [
        # Sparse advertisement: only a high-index App is present (lower ones
        # were skipped as undecodable SFF-8024 codes), so the App must be
        # looked up by key - appl_advt[9] exists and returns its count.
        (9, {9: {'media_lane_count': 4}}, 4),
        # appl genuinely absent from the advertisement still returns 0.
        (5, {1: {'media_lane_count': 1}}, 0),
    ])
    def test_get_media_lane_count_sparse_appl_advt(self, appl, appl_advt, expected):
        self.api.is_flat_memory = MagicMock(return_value=False)
        with patch.object(self.api, 'get_application_advertisement', return_value=appl_advt):
            assert self.api.get_media_lane_count(appl) == expected

    @pytest.mark.parametrize("mock_response, expected", [
        ('C-band tunable laser', 'C-band tunable laser')
    ])
    def test_get_media_interface_technology(self, mock_response, expected):
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.read.return_value = mock_response
        result = self.api.get_media_interface_technology()
        assert result == expected

    @pytest.mark.parametrize("appl, expected", [
        (0, 0),
        (1, 1),
        (2, 17),
        (3, 0)
    ])
    @patch('sonic_platform_base.sonic_xcvr.api.public.cmis.CmisApi.get_application_advertisement', MagicMock(return_value =
        {
            1: {
                'host_electrical_interface_id': '400GAUI-8 C2M (Annex 120E)',
                'module_media_interface_id': '400GBASE-DR4 (Cl 124)',
                'media_lane_count': 4,
                'host_lane_count': 8,
                'host_lane_assignment_options': 1
            },
            2: {
                'host_electrical_interface_id': 'CAUI-4 C2M (Annex 83E)',
                'module_media_interface_id': 'Active Cable assembly with BER < 5x10^-5',
                'media_lane_count': 4,
                'host_lane_count': 4,
                'host_lane_assignment_options': 17
            }
        }
    ))
    def test_get_host_lane_assignment_option(self, appl, expected):
        result = self.api.get_host_lane_assignment_option(appl)
        assert result == expected

    @pytest.mark.parametrize("appl, expected", [
        (0, 0),
        (1, 1),
        (2, 15),
        (3, 0)
    ])
    @patch('sonic_platform_base.sonic_xcvr.api.public.cmis.CmisApi.get_application_advertisement', MagicMock(return_value =
        {
            1: {
                'host_electrical_interface_id': '400GAUI-8 C2M (Annex 120E)',
                'module_media_interface_id': '400GBASE-DR4 (Cl 124)',
                'media_lane_count': 4,
                'host_lane_count': 8,
                'host_lane_assignment_options': 1,
                'media_lane_assignment_options': 1
            },
            2: {
                'host_electrical_interface_id': '100GAUI-2 C2M (Annex 135G)',
                'module_media_interface_id': '100G-LR/100GBASE-LR1 (Cl 140)',
                'media_lane_count': 1,
                'host_lane_count': 2,
                'host_lane_assignment_options': 85,
                'media_lane_assignment_options': 15
            }
        }
    ))
    def test_get_media_lane_assignment_option(self, appl, expected):
        result = self.api.get_media_lane_assignment_option(appl)
        assert result == expected

    @pytest.mark.parametrize("appl, appl_advt, expected", [
        # Sparse advertisement: only a high-index App is present (lower ones
        # were skipped as undecodable SFF-8024 codes), so the App must be
        # looked up by key - appl_advt[9] exists and returns its value.
        (9, {9: {'media_lane_assignment_options': 1}}, 1),
        # appl genuinely absent from the advertisement still returns 0.
        (5, {1: {'media_lane_assignment_options': 1}}, 0),
    ])
    def test_get_media_lane_assignment_option_sparse_appl_advt(self, appl, appl_advt, expected):
        self.api.is_flat_memory = MagicMock(return_value=False)
        with patch.object(self.api, 'get_application_advertisement', return_value=appl_advt):
            assert self.api.get_media_lane_assignment_option(appl) == expected

    @pytest.mark.parametrize("mock_response, expected", [
        ({'ActiveAppSelLane1': 1},
         {'ActiveAppSelLane1': 1})
    ])
    def test_get_active_apsel_hostlane(self, mock_response, expected):
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.read.return_value = mock_response
        result = self.api.get_active_apsel_hostlane()
        assert result == expected


    @pytest.mark.parametrize(
        "appl, is_flat_memory, appl_advt, expected",
        [
            # Default (appl=None): reads from lower page.
            (None, False, {}, 8),
            # appl=2 on a non-flat module with 2 apps: returns host_lane_count.
            (2, False,
             {1: {'host_lane_count': 1}, 2: {'host_lane_count': 4}},
             4),
            # appl=1 returns that app's count.
            (1, False,
             {1: {'host_lane_count': 1}, 2: {'host_lane_count': 4}},
             1),
            # Flat memory with explicit appl returns 0.
            (1, True, {}, 0),
            # appl=0 returns 0.
            (0, False, {1: {'host_lane_count': 1}}, 0),
            # appl not in advertisement returns 0.
            (5, False, {1: {'host_lane_count': 1}}, 0),
            # Sparse advertisement: only a high-index App is present (lower
            # ones were skipped as undecodable SFF-8024 codes), so the App
            # must be looked up by key - appl_advt[9] returns its count.
            (9, False, {9: {'host_lane_count': 8}}, 8),
        ]
    )
    def test_get_host_lane_count(self, appl, is_flat_memory, appl_advt, expected):
        self.api.xcvr_eeprom.read = MagicMock(return_value=8)
        with patch.object(self.api, 'is_flat_memory', return_value=is_flat_memory), \
             patch.object(self.api, 'get_application_advertisement', return_value=appl_advt):
            assert self.api.get_host_lane_count(appl) == expected

    @pytest.mark.parametrize("mock_response, expected", [
        (-10, -10)
    ])
    def test_get_tx_config_power(self, mock_response, expected):
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.read.return_value = mock_response
        result = self.api.get_tx_config_power()
        assert result == expected

    @pytest.mark.parametrize("mock_response, expected", [
        (1, True),
        (None, None),
    ])
    def test_get_media_output_loopback(self, mock_response, expected):
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.read.return_value = mock_response
        result = self.api.get_media_output_loopback()
        assert result == expected

    @pytest.mark.parametrize("mock_response, expected", [
        (1, True),
        (None, None),
    ])
    def test_get_media_input_loopback(self, mock_response, expected):
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.read.return_value = mock_response
        result = self.api.get_media_input_loopback()
        assert result == expected

    @pytest.mark.parametrize("mock_response, expected", [
        (0x00, [False, False, False, False, False, False, False, False]),
        (None, None),
    ])
    def test_get_host_output_loopback(self, mock_response, expected):
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.read.return_value = mock_response
        result = self.api.get_host_output_loopback()
        assert result == expected

    @pytest.mark.parametrize("mock_response, expected", [
        (0x00, [False, False, False, False, False, False, False, False]),
        (None, None),
    ])
    def test_get_host_input_loopback(self, mock_response, expected):
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.read.return_value = mock_response
        result = self.api.get_host_input_loopback()
        assert result == expected

    @pytest.mark.parametrize("mock_response, expected", [
        (0xc2, (0,1,0)),
        (None, None)
    ])
    def test_get_aux_mon_type(self, mock_response, expected):
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.read.return_value = mock_response
        result = self.api.get_aux_mon_type()
        assert result == expected

    @pytest.mark.parametrize("mock_response1, mock_response2, expected", [
        (
            [0,1,0],
            [11520, 20480, -2560, 19200, 0],
            {'monitor value': 45, 'high alarm': 80, 'low alarm': -10, 'high warn': 75, 'low warn': 0}
        ),
        (
            [0,0,0],
            [11520, 20480, -2560, 19200, 0],
            {'monitor value': 45, 'high alarm': 80, 'low alarm': -10, 'high warn': 75, 'low warn': 0}
        ),
        (
            [0,1,1],
            [11520, 20480, -2560, 19200, 0],
            {'monitor value': 'N/A', 'high alarm': 'N/A', 'low alarm': 'N/A', 'high warn': 'N/A', 'low warn': 'N/A'}
        ),
    ])
    def test_get_laser_temperature(self, mock_response1, mock_response2, expected):
        self.api.is_flat_memory = MagicMock()
        self.api.is_flat_memory.return_value = False
        self.api.get_aux_mon_type = MagicMock()
        self.api.get_aux_mon_type.return_value = mock_response1
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.read.side_effect = mock_response2
        result = self.api.get_laser_temperature()
        assert result == expected

    @pytest.mark.parametrize("mock_response1, mock_response2, expected", [
        (
            [0,1,0],
            [32767, 65534, 0, 49150.5, 0],
            {'monitor value': 1, 'high alarm': 2, 'low alarm': 0, 'high warn': 1.5, 'low warn': 0}
        ),
        (
            [1,0,0],
            [32767, 65534, 0, 49150.5, 0],
            {'monitor value': 1, 'high alarm': 2, 'low alarm': 0, 'high warn': 1.5, 'low warn': 0}
        ),
        (
            [0,0,0],
            [32767, 65534, 0, 49150.5, 0],
            None
        ),
    ])
    def test_get_laser_TEC_current(self, mock_response1, mock_response2, expected):
        self.api.get_aux_mon_type = MagicMock()
        self.api.get_aux_mon_type.return_value = mock_response1
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.read.side_effect = mock_response2
        result = self.api.get_laser_TEC_current()
        assert result == expected

    @pytest.mark.parametrize("mock_response, expected", [
        ({'ConfigStatusLane1': 'ConfigSuccess'},
         {'ConfigStatusLane1': 'ConfigSuccess'})
    ])
    def test_get_config_datapath_hostlane_status(self, mock_response, expected):
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.read.return_value = mock_response
        result = self.api.get_config_datapath_hostlane_status()
        assert result == expected

    @pytest.mark.parametrize("mock_response, expected", [
        ({'DP1State': 'DataPathActivated'},
         {'DP1State': 'DataPathActivated'})
    ])
    def test_get_datapath_state(self, mock_response, expected):
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.read.return_value = mock_response
        result = self.api.get_datapath_state()
        assert result == expected

    @pytest.mark.parametrize("mock_response, expected", [
        ({'DPInitPending1': 0}, {'DPInitPending1': False}),
        (None, None)
    ])
    def test_get_dpinit_pending(self, mock_response, expected):
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.read.return_value = mock_response
        result = self.api.get_dpinit_pending()
        assert result == expected

    @pytest.mark.parametrize("mock_response, expected", [
        ([-20, 0], (-20,0))
    ])
    def test_get_supported_power_config(self, mock_response, expected):
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.read.side_effect = mock_response
        result = self.api.get_supported_power_config()
        assert result == expected

    def test_reset_module(self):
        self.api.reset_module(True)

    def test_reset(self):
        self.api.xcvr_eeprom.write = MagicMock()
        self.api.get_module_state = MagicMock()
        self.api.get_module_state.return_value = 'ModuleReady'
        result = self.api.reset()
        assert result
        assert self.api.xcvr_eeprom.write.call_count == 1
        kall = self.api.xcvr_eeprom.write.call_args
        assert kall is not None
        assert kall[0] == (consts.MODULE_LEVEL_CONTROL, 0x8)

    @pytest.mark.parametrize("lpmode", [
        True, False
    ])
    def test_set_low_power(self, lpmode):
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.read.return_value = True
        self.api.xcvr_eeprom.write = MagicMock()
        self.api.xcvr_eeprom.write.return_value = True
        self.api.is_flat_memory = MagicMock()
        self.api.is_flat_memory.return_value = False
        self.api.get_lpmode_support = MagicMock()
        self.api.get_lpmode_support.return_value = True
        self.api.get_module_state = MagicMock()
        self.api.get_lpmode = MagicMock()
        self.api.get_lpmode.return_value = True
        self.api.get_module_state.return_value = "ModuleReady"
        self.api.set_lpmode(lpmode)
        self.api.set_lpmode(lpmode, wait_state_change = False)

    @pytest.mark.parametrize("mock_response, expected", [
        (False, False),
        (True, True),
        # A failed (None) read returns None so the @read_only_cached_api_return
        # cache re-reads instead of freezing a False.
        (None, None)
    ])
    def test_get_diag_page_support(self, mock_response, expected):
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.read.return_value = mock_response
        result = self.api.get_diag_page_support()
        assert result == expected

    @pytest.mark.parametrize("mock_response, expected", [
        (
            [False, 127, True],
            {
                'simultaneous_host_media_loopback_supported': True,
                'per_lane_media_loopback_supported': True,
                'per_lane_host_loopback_supported': True,
                'host_side_input_loopback_supported': True,
                'host_side_output_loopback_supported': True,
                'media_side_input_loopback_supported': True,
                'media_side_output_loopback_supported': True
            }
        ),
        ([False, 127, False], None),
        ([True, 0, True], None),
        ([False, None, True], None)
    ])
    def test_get_loopback_capability(self, mock_response, expected):
        self.api.is_flat_memory = MagicMock()
        self.api.is_flat_memory.return_value = mock_response[0]
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.read.return_value = mock_response[1]
        self.api.get_diag_page_support = MagicMock()
        self.api.get_diag_page_support.return_value = mock_response[2]
        result = self.api.get_loopback_capability()
        assert result == expected

    @pytest.mark.parametrize("input_param, mock_response, host_lane_count, expected",[
        ([0xf, True], None, 8, False),
        ([0xf, True], {
            'host_side_input_loopback_supported': False,
            'simultaneous_host_media_loopback_supported': True,
            'per_lane_host_loopback_supported': True,
        }, 8, False),
        ([0xf, True], {
            'host_side_input_loopback_supported': True,
            'simultaneous_host_media_loopback_supported': True,
            'per_lane_host_loopback_supported': False,
        }, 8, False),
        ([0xf, True], {
            'host_side_input_loopback_supported': True,
            'simultaneous_host_media_loopback_supported': False,
            'per_lane_host_loopback_supported': True,
        }, 8, False),
        ([0xf, True], {
            'host_side_input_loopback_supported': True,
            'simultaneous_host_media_loopback_supported': True,
            'per_lane_host_loopback_supported': True,
        }, 8, True),
        ([0xf, False], {
            'host_side_input_loopback_supported': True,
            'simultaneous_host_media_loopback_supported': True,
            'per_lane_host_loopback_supported': True,
        }, 8, True),
        # 4-lane module: 0x0f is the all-lanes mask, so per_lane=False must succeed.
        ([0x0f, True], {
            'host_side_input_loopback_supported': True,
            'simultaneous_host_media_loopback_supported': True,
            'per_lane_host_loopback_supported': False,
        }, 4, True),
    ])
    def test_set_host_input_loopback(self, input_param, mock_response, host_lane_count, expected):
        self.api.get_loopback_capability = MagicMock()
        self.api.get_loopback_capability.return_value = mock_response
        self.api.get_active_apsel_hostlane = MagicMock(return_value={"ActiveAppSelLane1": 1})
        self.api.get_host_lane_count = MagicMock(return_value=host_lane_count)
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.read.side_effect = [0x0f,0x0f]
        self.api.xcvr_eeprom.write = MagicMock()
        self.api.xcvr_eeprom.write.return_value = True
        result = self.api.set_host_input_loopback(input_param[0], input_param[1])
        assert result == expected

    @pytest.mark.parametrize("input_param, mock_response, host_lane_count, expected",[
        ([0xf, True], None, 8, False),
        ([0xf, True], {
            'host_side_output_loopback_supported': False,
            'simultaneous_host_media_loopback_supported': True,
            'per_lane_host_loopback_supported': True,
        }, 8, False),
        ([0xf, True], {
            'host_side_output_loopback_supported': True,
            'simultaneous_host_media_loopback_supported': True,
            'per_lane_host_loopback_supported': False,
        }, 8, False),
        ([0xf, True], {
            'host_side_output_loopback_supported': True,
            'simultaneous_host_media_loopback_supported': False,
            'per_lane_host_loopback_supported': True,
        }, 8, False),
        ([0xf, True], {
            'host_side_output_loopback_supported': True,
            'simultaneous_host_media_loopback_supported': True,
            'per_lane_host_loopback_supported': True,
        }, 8, True),
        ([0xf, False], {
            'host_side_output_loopback_supported': True,
            'simultaneous_host_media_loopback_supported': True,
            'per_lane_host_loopback_supported': True,
        }, 8, True),
        # 4-lane module: 0x0f is the all-lanes mask, so per_lane=False must succeed.
        ([0x0f, True], {
            'host_side_output_loopback_supported': True,
            'simultaneous_host_media_loopback_supported': True,
            'per_lane_host_loopback_supported': False,
        }, 4, True),
    ])
    def test_set_host_output_loopback(self, input_param, mock_response, host_lane_count, expected):
        self.api.get_loopback_capability = MagicMock()
        self.api.get_loopback_capability.return_value = mock_response
        self.api.get_active_apsel_hostlane = MagicMock(return_value={"ActiveAppSelLane1": 1})
        self.api.get_host_lane_count = MagicMock(return_value=host_lane_count)
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.read.side_effect = [0x0f,0x0f]
        self.api.xcvr_eeprom.write = MagicMock()
        self.api.xcvr_eeprom.write.return_value = True
        result = self.api.set_host_output_loopback(input_param[0], input_param[1])
        assert result == expected

    @pytest.mark.parametrize("input_param, mock_response, media_lane_count, expected",[
        ([0xf, True], None, 8, False),
        ([0xf, True], {
            'media_side_input_loopback_supported': False,
            'simultaneous_host_media_loopback_supported': True,
            'per_lane_media_loopback_supported': True,
        }, 8, False),
        ([0xf, True], {
            'media_side_input_loopback_supported': True,
            'simultaneous_host_media_loopback_supported': True,
            'per_lane_media_loopback_supported': False,
        }, 8, False),
        ([0xf, True], {
            'media_side_input_loopback_supported': True,
            'simultaneous_host_media_loopback_supported': False,
            'per_lane_media_loopback_supported': True,
        }, 8, False),
        ([0xf, True], {
            'media_side_input_loopback_supported': True,
            'simultaneous_host_media_loopback_supported': True,
            'per_lane_media_loopback_supported': True,
        }, 8, True),
        ([0xf, False], {
            'media_side_input_loopback_supported': True,
            'simultaneous_host_media_loopback_supported': True,
            'per_lane_media_loopback_supported': True,
        }, 8, True),
        # 4-lane module: 0x0f is the all-lanes mask, so per_lane=False must succeed.
        ([0x0f, True], {
            'media_side_input_loopback_supported': True,
            'simultaneous_host_media_loopback_supported': True,
            'per_lane_media_loopback_supported': False,
        }, 4, True),
    ])
    def test_set_media_input_loopback(self, input_param, mock_response, media_lane_count, expected):
        self.api.get_loopback_capability = MagicMock()
        self.api.get_loopback_capability.return_value = mock_response
        self.api.get_active_apsel_hostlane = MagicMock(return_value={"ActiveAppSelLane1": 1})
        self.api.get_media_lane_count = MagicMock(return_value=media_lane_count)
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.read.side_effect = [0x0f,0x0f]
        self.api.xcvr_eeprom.write = MagicMock()
        self.api.xcvr_eeprom.write.return_value = True
        result = self.api.set_media_input_loopback(input_param[0], input_param[1])
        assert result == expected

    @pytest.mark.parametrize("input_param, mock_response, media_lane_count, expected",[
        ([0xf, True], None, 8, False),
        ([0xf, True], {
            'media_side_output_loopback_supported': False,
            'simultaneous_host_media_loopback_supported': True,
            'per_lane_media_loopback_supported': True,
        }, 8, False),
        ([0xf, True], {
            'media_side_output_loopback_supported': True,
            'simultaneous_host_media_loopback_supported': True,
            'per_lane_media_loopback_supported': False,
        }, 8, False),
        ([0xf, True], {
            'media_side_output_loopback_supported': True,
            'simultaneous_host_media_loopback_supported': False,
            'per_lane_media_loopback_supported': True,
        }, 8, False),
        ([0xf, True], {
            'media_side_output_loopback_supported': True,
            'simultaneous_host_media_loopback_supported': True,
            'per_lane_media_loopback_supported': True,
        }, 8, True),
        ([0xf, False], {
            'media_side_output_loopback_supported': True,
            'simultaneous_host_media_loopback_supported': True,
            'per_lane_media_loopback_supported': True,
        }, 8, True),
        # 4-lane module: 0x0f is the all-lanes mask, so per_lane=False must succeed.
        ([0x0f, True], {
            'media_side_output_loopback_supported': True,
            'simultaneous_host_media_loopback_supported': True,
            'per_lane_media_loopback_supported': False,
        }, 4, True),
    ])
    def test_set_media_output_loopback(self, input_param, mock_response, media_lane_count, expected):
        self.api.get_loopback_capability = MagicMock()
        self.api.get_loopback_capability.return_value = mock_response
        self.api.get_active_apsel_hostlane = MagicMock(return_value={"ActiveAppSelLane1": 1})
        self.api.get_media_lane_count = MagicMock(return_value=media_lane_count)
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.read.side_effect = [0x0f,0x0f]
        self.api.xcvr_eeprom.write = MagicMock()
        self.api.xcvr_eeprom.write.return_value = True
        result = self.api.set_media_output_loopback(input_param[0], input_param[1])
        assert result == expected

    @pytest.mark.parametrize("input_param, mock_response, expected",[
        (['none', 0], True, True),
        (['host-side-input', 0x0F, True], True, True),
        (['host-side-output', 0x0F, True], True, True),
        (['media-side-input', 0x0F, True], True, True),
        (['media-side-output', 0x0F, True], True, True),
        (['host-side-input', 0xF0, False], True, True),
        (['host-side-output', 0xF0, False], True, True),
        (['media-side-input', 0xF0, False], True, True),
        (['media-side-output', 0xF0, False], True, True),
        (['', 0xF0, False], True, False),
        # 4-lane module case: 0x0f is the all-lanes mask for 4 lanes.
        (['host-side-input', 0x0F, True, 4], True, True),
    ])
    def test_set_loopback_mode(self, input_param, mock_response, expected):
        lane_count = input_param[3] if len(input_param) > 3 else 8
        self.api.set_host_input_loopback = MagicMock()
        self.api.set_host_input_loopback.return_value = mock_response
        self.api.set_host_output_loopback = MagicMock()
        self.api.set_host_output_loopback.return_value = mock_response
        self.api.set_media_input_loopback = MagicMock()
        self.api.set_media_input_loopback.return_value = mock_response
        self.api.set_media_output_loopback = MagicMock()
        self.api.set_media_output_loopback.return_value = mock_response
        self.api.get_active_apsel_hostlane = MagicMock(return_value={"ActiveAppSelLane1": 1})
        self.api.get_host_lane_count = MagicMock(return_value=lane_count)
        self.api.get_media_lane_count = MagicMock(return_value=lane_count)
        result = self.api.set_loopback_mode(input_param[0], input_param[1])
        assert result == expected

    @pytest.mark.parametrize("host_lane_count, media_lane_count, expected_host_mask, expected_media_mask", [
        (8, 8, 0xff, 0xff),
        (4, 4, 0x0f, 0x0f),
        (4, 1, 0x0f, 0x01),
    ])
    def test_set_loopback_mode_none_uses_active_lane_mask(self, host_lane_count, media_lane_count,
                                                          expected_host_mask, expected_media_mask):
        self.api.set_host_input_loopback = MagicMock(return_value=True)
        self.api.set_host_output_loopback = MagicMock(return_value=True)
        self.api.set_media_input_loopback = MagicMock(return_value=True)
        self.api.set_media_output_loopback = MagicMock(return_value=True)
        self.api.get_active_apsel_hostlane = MagicMock(return_value={"ActiveAppSelLane1": 1})
        self.api.get_host_lane_count = MagicMock(return_value=host_lane_count)
        self.api.get_media_lane_count = MagicMock(return_value=media_lane_count)
        assert self.api.set_loopback_mode('none') == True
        self.api.set_host_input_loopback.assert_called_once_with(expected_host_mask, False)
        self.api.set_host_output_loopback.assert_called_once_with(expected_host_mask, False)
        self.api.set_media_input_loopback.assert_called_once_with(expected_media_mask, False)
        self.api.set_media_output_loopback.assert_called_once_with(expected_media_mask, False)

    def test_set_loopback_mode_none_returns_false_when_lane_count_unknown(self):
        self.api.get_active_apsel_hostlane = MagicMock(return_value={"ActiveAppSelLane1": 0})
        self.api.get_host_lane_count = MagicMock(return_value=0)
        self.api.get_media_lane_count = MagicMock(return_value=0)
        assert self.api.set_loopback_mode('none') == False

    def test_is_transceiver_vdm_supported_no_vdm(self):
        self.api.vdm = None
        assert self.api.is_transceiver_vdm_supported() == False

    def test_is_transceiver_vdm_supported_true(self):
        self.api.vdm = MagicMock()
        self.api.xcvr_eeprom.read = MagicMock(return_value=1)
        assert self.api.is_transceiver_vdm_supported() == True

    def test_is_transceiver_vdm_supported_false(self):
        self.api.vdm = MagicMock()
        self.api.xcvr_eeprom.read = MagicMock(return_value=0)
        assert self.api.is_transceiver_vdm_supported() == False

    @pytest.mark.parametrize("mock_response, expected",[
        (
            [
                True,
                {'Pre-FEC BER Average Media Input': {1: [0.001, 0.0125, 0, 0.01, 0, False, False, False, False]}},
            ],
            {'Pre-FEC BER Average Media Input': {1: [0.001, 0.0125, 0, 0.01, 0, False, False, False, False]}}
        ),
        (
            [False, {}], {}
        )
    ])
    def test_get_vdm(self, mock_response, expected):
        self.api.get_vdm_support = MagicMock()
        self.api.get_vdm_support.return_value = mock_response[0]
        self.api.vdm = MagicMock()
        self.api.vdm.get_vdm_allpage = MagicMock()
        self.api.vdm.get_vdm_allpage.return_value = mock_response[1]
        result = self.api.get_vdm()
        assert result == expected

    @pytest.mark.parametrize("mock_response, expected", [
        (1, (False, False, True))
    ])
    def test_get_module_firmware_fault_state_changed(self, mock_response, expected):
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.read.return_value = mock_response
        result = self.api.get_module_firmware_fault_state_changed()
        assert result == expected

    @pytest.mark.parametrize("mock_response, expected", [
        ([0, 0, 0],
        {
            'voltage_flags': {
                'voltage_high_alarm_flag': False,
                'voltage_low_alarm_flag': False,
                'voltage_high_warn_flag': False,
                'voltage_low_warn_flag': False
            },
            'case_temp_flags': {
                'case_temp_high_alarm_flag': False,
                'case_temp_low_alarm_flag': False,
                'case_temp_high_warn_flag': False,
                'case_temp_low_warn_flag': False
            },
            'aux1_flags': {
                'aux1_high_alarm_flag': False,
                'aux1_low_alarm_flag': False,
                'aux1_high_warn_flag': False,
                'aux1_low_warn_flag': False
            },
            'aux2_flags': {
                'aux2_high_alarm_flag': False,
                'aux2_low_alarm_flag': False,
                'aux2_high_warn_flag': False,
                'aux2_low_warn_flag': False
            },
            'aux3_flags': {
                'aux3_high_alarm_flag': False,
                'aux3_low_alarm_flag': False,
                'aux3_high_warn_flag': False,
                'aux3_low_warn_flag': False
            },
            'custom_mon_flags': {
                'custom_mon_high_alarm_flag': False,
                'custom_mon_low_alarm_flag': False,
                'custom_mon_high_warn_flag': False,
                'custom_mon_low_warn_flag': False
            }
        }),
        ([None, None, None], None)
    ])
    def test_get_module_level_flag(self, mock_response, expected):
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.read.side_effect = mock_response
        result = self.api.get_module_level_flag()
        assert result == expected

    @patch('sonic_platform_base.sonic_xcvr.cdb.cdb_fw.CdbFwHandler.initFwHandler', MagicMock(return_value=True))
    @patch('sonic_platform_base.sonic_xcvr.api.public.cmis.CmisApi.is_cdb_supported')
    def test_create_cdb_fw_handler(self, mock_cdb_support):
        mock_cdb_support.return_value = False
        assert self.api._create_cdb_fw_handler() is None
        assert self.api._init_cdb_fw_handler is False
        mock_cdb_support.return_value = True
        assert self.api._create_cdb_fw_handler()
        
        with patch.object(self.api, '_init_cdb_fw_handler', new=False):
            assert self.api.cdb_fw_hdlr is None
        with patch.object(self.api, '_init_cdb_fw_handler', new=True):
            assert self.api.cdb_fw_hdlr is not None

    @patch('sonic_platform_base.sonic_xcvr.api.public.cmis.CmisApi.is_cdb_supported', MagicMock(return_value=True))
    @patch('sonic_platform_base.sonic_xcvr.api.public.cdb_fw.CdbFw', side_effect=AssertionError("test assertion"))
    def test_create_cdb_fw_handler_assertion_error(self, mock_cdb_fw):
        result = self.api._create_cdb_fw_handler()
        assert result is None
        assert self.api._init_cdb_fw_handler is False

    @patch('sonic_platform_base.sonic_xcvr.api.public.cmis.CmisApi.is_cdb_supported', MagicMock(return_value=True))
    @patch('sonic_platform_base.sonic_xcvr.api.public.cdb_fw.CdbFw', side_effect=Exception("unexpected error"))
    def test_create_cdb_fw_handler_general_exception(self, mock_cdb_fw):
        result = self.api._create_cdb_fw_handler()
        assert result is None
        assert self.api._init_cdb_fw_handler is False

    @patch('sonic_platform_base.sonic_xcvr.cdb.cdb_fw.CdbFwHandler.initFwHandler', MagicMock(return_value=True))
    @patch('sonic_platform_base.sonic_xcvr.api.public.cmis.CmisApi.is_cdb_supported', MagicMock(return_value=True))
    @patch('sonic_platform_base.sonic_xcvr.api.public.cmis.CmisApi._create_cdb_fw_handler')  
    def test_lazy_create_cdb_fw_handler(self, mock_create_handler):
        mock_create_handler.return_value = MagicMock()
        self.api._cdb_fw_hdlr = None
        with patch.object(self.api, '_init_cdb_fw_handler', new=True):
            first_handle = self.api.cdb_fw_hdlr
            second_handle =self.api.cdb_fw_hdlr
            assert first_handle is second_handle
            assert mock_create_handler.call_count == 1

    def test_is_cdb_supported_flat_memory(self):
        self.api.is_flat_memory = MagicMock(return_value=True)
        assert self.api.is_cdb_supported() == False

    @pytest.mark.parametrize("cdb_inst, expected", [
        # A failed (None) read returns None so the cache re-reads.
        (None, None),
        (0, False),
        (1, True),
        (2, True),
        (3, False),
    ])
    def test_is_cdb_supported_values(self, cdb_inst, expected):
        self.api.is_flat_memory = MagicMock(return_value=False)
        self.api.xcvr_eeprom.read = MagicMock(return_value=cdb_inst)
        assert self.api.is_cdb_supported() == expected

    @pytest.mark.parametrize("status_dict, expected", [
        (None, 0),
        ({cdb_consts.CDB1_IS_BUSY: False, cdb_consts.CDB1_HAS_FAILED: False, cdb_consts.CDB1_STATUS: 0x01}, 0x01),
        ({cdb_consts.CDB1_IS_BUSY: True, cdb_consts.CDB1_HAS_FAILED: False, cdb_consts.CDB1_STATUS: 0x02}, 0x82),
        ({cdb_consts.CDB1_IS_BUSY: False, cdb_consts.CDB1_HAS_FAILED: True, cdb_consts.CDB1_STATUS: 0x05}, 0x45),
    ])
    def test_get_status_code(self, status_dict, expected):
        mock_fw_hdlr = MagicMock()
        mock_fw_hdlr.get_cmd_status_code.return_value = status_dict
        self.api._cdb_fw_hdlr = mock_fw_hdlr
        self.api._init_cdb_fw_handler = True
        assert self.api.get_status_code() == expected

    def test_cdb_fw_handler_is_off_by_default(self):
        # Callers that rely on the default, such as xcvrd through a platform
        # API built with CmisApi(eeprom), send no CDB firmware command.
        api = CmisApi(MagicMock())
        assert api._init_cdb_fw_handler is False
        assert api.cdb_fw_hdlr is None
        api.enable_cdb_fw_handler()
        assert api._init_cdb_fw_handler is True

    def _setup_cdb_fw_hdlr(self):
        mock_fw_hdlr = MagicMock()
        self.api._cdb_fw_hdlr = mock_fw_hdlr
        self.api._init_cdb_fw_handler = True
        return mock_fw_hdlr

    @pytest.mark.parametrize("method, handler_method, args", [
        ('cdb_run_firmware', 'run_fw_image', [0x01]),
        ('cdb_commit_firmware', 'commit_fw_image', []),
        ('cdb_firmware_download_complete', 'complete_fw_download', []),
        ('cdb_start_firmware_download', 'start_fw_download', ['/tmp/fw.bin']),
        ('cdb_lpl_block_write', 'write_lpl_block', [0x1000, b'\x01\x02']),
        ('cdb_enter_host_password', 'enter_password', [0x00001011]),
    ])
    def test_cdb_commands_success(self, method, handler_method, args):
        mock_fw_hdlr = self._setup_cdb_fw_hdlr()
        getattr(mock_fw_hdlr, handler_method).return_value = True
        result = getattr(self.api, method)(*args)
        assert result == 1

    @pytest.mark.parametrize("method, handler_method, args", [
        ('cdb_run_firmware', 'run_fw_image', [0x01]),
        ('cdb_commit_firmware', 'commit_fw_image', []),
        ('cdb_firmware_download_complete', 'complete_fw_download', []),
        ('cdb_start_firmware_download', 'start_fw_download', ['/tmp/fw.bin']),
        ('cdb_lpl_block_write', 'write_lpl_block', [0x1000, b'\x01\x02']),
        ('cdb_enter_host_password', 'enter_password', [0x00001011]),
    ])
    def test_cdb_commands_failure(self, method, handler_method, args):
        mock_fw_hdlr = self._setup_cdb_fw_hdlr()
        getattr(mock_fw_hdlr, handler_method).return_value = False
        mock_fw_hdlr.get_cmd_status_code.return_value = {
            cdb_consts.CDB1_IS_BUSY: False,
            cdb_consts.CDB1_HAS_FAILED: True,
            cdb_consts.CDB1_STATUS: 0x04,
        }
        result = getattr(self.api, method)(*args)
        assert result == 0x44

    @pytest.mark.parametrize("method, args", [
        ('cdb_run_firmware', [0x01]),
        ('cdb_commit_firmware', []),
        ('cdb_firmware_download_complete', []),
        ('cdb_start_firmware_download', ['/tmp/fw.bin']),
        ('cdb_lpl_block_write', [0x1000, b'\x01\x02']),
        ('cdb_epl_block_write', [0x1000, b'\x01\x02']),
        ('cdb_enter_host_password', [0x00001011]),
    ])
    def test_cdb_commands_no_handler(self, method, args):
        self.api._cdb_fw_hdlr = None
        self.api._init_cdb_fw_handler = False
        result = getattr(self.api, method)(*args)
        assert result == 0

    def test_cdb_epl_block_write_success(self):
        mock_fw_hdlr = self._setup_cdb_fw_hdlr()
        mock_fw_hdlr.write_epl_block.return_value = True
        result = self.api.cdb_epl_block_write(0x1000, b'\xAA' * 128)
        assert result == 1
        mock_fw_hdlr.write_epl_pages.assert_called_once()

    def test_cdb_epl_block_write_failure(self):
        mock_fw_hdlr = self._setup_cdb_fw_hdlr()
        mock_fw_hdlr.write_epl_block.return_value = False
        mock_fw_hdlr.get_cmd_status_code.return_value = {
            cdb_consts.CDB1_IS_BUSY: False,
            cdb_consts.CDB1_HAS_FAILED: True,
            cdb_consts.CDB1_STATUS: 0x02,
        }
        result = self.api.cdb_epl_block_write(0x1000, b'\xAA' * 128)
        assert result == 0x42

    @pytest.mark.parametrize("mock_response, expected", [
        (
            {cdb_consts.CDB1_FIRMWARE_STATUS: {cdb_consts.CDB1_BANKA_OPER_STATUS: True, cdb_consts.CDB1_BANKA_ADMIN_STATUS: True, cdb_consts.CDB1_BANKA_VALID_STATUS: False,
                                  cdb_consts.CDB1_BANKB_OPER_STATUS: False, cdb_consts.CDB1_BANKB_ADMIN_STATUS: False, cdb_consts.CDB1_BANKB_VALID_STATUS: False},
            cdb_consts.CDB1_IMAGE_INFO: 7, cdb_consts.CDB1_BANKA_MAJOR_VERSION: 1, cdb_consts.CDB1_BANKA_MINOR_VERSION: 2, cdb_consts.CDB1_BANKA_BUILD_VERSION: 3,
            cdb_consts.CDB1_BANKB_MAJOR_VERSION: 4, cdb_consts.CDB1_BANKB_MINOR_VERSION: 5, cdb_consts.CDB1_BANKB_BUILD_VERSION: 6,
            cdb_consts.CDB1_FACTORY_MAJOR_VERSION: 0, cdb_consts.CDB1_FACTORY_MINOR_VERSION: 0, cdb_consts.CDB1_FACTORY_BUILD_VERSION: 0},
            {'status': True, 'result': ('1.2.3', 1, 1, 0, '4.5.6', 0, 0, 0, '1.2.3', '4.5.6')}
        ),
        (
            {cdb_consts.CDB1_FIRMWARE_STATUS: {cdb_consts.CDB1_BANKA_OPER_STATUS: True, cdb_consts.CDB1_BANKA_ADMIN_STATUS: True, cdb_consts.CDB1_BANKA_VALID_STATUS: False,
                                  cdb_consts.CDB1_BANKB_OPER_STATUS: False, cdb_consts.CDB1_BANKB_ADMIN_STATUS: False, cdb_consts.CDB1_BANKB_VALID_STATUS: True},
            cdb_consts.CDB1_IMAGE_INFO: 7, cdb_consts.CDB1_BANKA_MAJOR_VERSION: 2, cdb_consts.CDB1_BANKA_MINOR_VERSION: 5, cdb_consts.CDB1_BANKA_BUILD_VERSION: 3,
            cdb_consts.CDB1_BANKB_MAJOR_VERSION: 0, cdb_consts.CDB1_BANKB_MINOR_VERSION: 0, cdb_consts.CDB1_BANKB_BUILD_VERSION: 0,
            cdb_consts.CDB1_FACTORY_MAJOR_VERSION: 1, cdb_consts.CDB1_FACTORY_MINOR_VERSION: 6, cdb_consts.CDB1_FACTORY_BUILD_VERSION: 0},
            {'status': True, 'result': ('2.5.3', 1, 1, 0, 'N/A', 0, 0, 1, '2.5.3', 'N/A')}
        ),
        (
            {cdb_consts.CDB1_FIRMWARE_STATUS: {cdb_consts.CDB1_BANKA_OPER_STATUS: False, cdb_consts.CDB1_BANKA_ADMIN_STATUS: False, cdb_consts.CDB1_BANKA_VALID_STATUS: True,
                                  cdb_consts.CDB1_BANKB_OPER_STATUS: False, cdb_consts.CDB1_BANKB_ADMIN_STATUS: False, cdb_consts.CDB1_BANKB_VALID_STATUS: True},
            cdb_consts.CDB1_IMAGE_INFO: 7, cdb_consts.CDB1_BANKA_MAJOR_VERSION: 0, cdb_consts.CDB1_BANKA_MINOR_VERSION: 0, cdb_consts.CDB1_BANKA_BUILD_VERSION: 0,
            cdb_consts.CDB1_BANKB_MAJOR_VERSION: 0, cdb_consts.CDB1_BANKB_MINOR_VERSION: 0, cdb_consts.CDB1_BANKB_BUILD_VERSION: 0,
            cdb_consts.CDB1_FACTORY_MAJOR_VERSION: 0, cdb_consts.CDB1_FACTORY_MINOR_VERSION: 0, cdb_consts.CDB1_FACTORY_BUILD_VERSION: 0},
            {'status': True, 'result': ('N/A', 0, 0, 1, 'N/A', 0, 0, 1, 'N/A', 'N/A')}
        ),
        (
            {cdb_consts.CDB1_FIRMWARE_STATUS: {cdb_consts.CDB1_BANKA_OPER_STATUS: False, cdb_consts.CDB1_BANKA_ADMIN_STATUS: False, cdb_consts.CDB1_BANKA_VALID_STATUS: False,
                                  cdb_consts.CDB1_BANKB_OPER_STATUS: True, cdb_consts.CDB1_BANKB_ADMIN_STATUS: True, cdb_consts.CDB1_BANKB_VALID_STATUS: False},
            cdb_consts.CDB1_IMAGE_INFO: 7, cdb_consts.CDB1_BANKA_MAJOR_VERSION: 1, cdb_consts.CDB1_BANKA_MINOR_VERSION: 0, cdb_consts.CDB1_BANKA_BUILD_VERSION: 0,
            cdb_consts.CDB1_BANKB_MAJOR_VERSION: 2, cdb_consts.CDB1_BANKB_MINOR_VERSION: 0, cdb_consts.CDB1_BANKB_BUILD_VERSION: 0,
            cdb_consts.CDB1_FACTORY_MAJOR_VERSION: 0, cdb_consts.CDB1_FACTORY_MINOR_VERSION: 0, cdb_consts.CDB1_FACTORY_BUILD_VERSION: 0},
            {'status': True, 'result': ('1.0.0', 0, 0, 0, '2.0.0', 1, 1, 0, '2.0.0', '1.0.0')}
        ),
        (None, {'status': False, 'result': 0}),
        (False, {'status': False, 'result': 0}),
    ])
    @patch('sonic_platform_base.sonic_xcvr.api.public.cmis.CmisApi.is_cdb_supported', MagicMock(return_value=True))
    def test_get_module_fw_info(self, mock_response, expected):
        mock_fw_hdlr = MagicMock()
        mock_fw_hdlr.get_firmware_info.return_value = mock_response
        self.api._cdb_fw_hdlr = mock_fw_hdlr
        self.api._init_cdb_fw_handler = True
        result = self.api.get_module_fw_info()
        assert result['status'] == expected['status']
        assert result['result'] == expected['result']

    @pytest.mark.parametrize("mock_fw_features, mock_eeprom_reads, expected", [
        (None, [True, 1], {'status': False, 'feature': None}),
        ((0, 8, False, True), [True, 1], {'status': True, 'feature': (0, 8, False, True, 16)}),
        ((112, 2048, True, False), [False, 1], {'status': True, 'feature': (112, 2048, True, False, 16)}),
    ])
    def test_get_module_fw_mgmt_feature(self, mock_fw_features, mock_eeprom_reads, expected):
        mock_fw_hdlr = MagicMock()
        mock_fw_hdlr.get_fw_mgmt_features.return_value = mock_fw_features
        self.api._cdb_fw_hdlr = mock_fw_hdlr
        self.api._init_cdb_fw_handler = True
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.read.side_effect = mock_eeprom_reads
        result = self.api.get_module_fw_mgmt_feature()
        assert result['feature'] == expected['feature']

    def test_get_module_fw_mgmt_feature_writelength_none(self):
        mock_fw_hdlr = MagicMock()
        mock_fw_hdlr.get_fw_mgmt_features.return_value = (112, 2048, True)
        self.api._cdb_fw_hdlr = mock_fw_hdlr
        self.api._init_cdb_fw_handler = True
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.read.side_effect = [True, None]
        result = self.api.get_module_fw_mgmt_feature()
        assert result['status'] is False
        assert result['feature'] is None

    @patch('sonic_platform_base.sonic_xcvr.api.public.cmis.CmisApi.is_cdb_supported', MagicMock(return_value=True))
    def test_get_module_fw_info_password_retry(self):
        mock_fw_hdlr = self._setup_cdb_fw_hdlr()
        mock_fw_hdlr.get_firmware_info.side_effect = [
            False,
            {cdb_consts.CDB1_FIRMWARE_STATUS: {
                cdb_consts.CDB1_BANKA_OPER_STATUS: True, cdb_consts.CDB1_BANKA_ADMIN_STATUS: True, cdb_consts.CDB1_BANKA_VALID_STATUS: False,
                cdb_consts.CDB1_BANKB_OPER_STATUS: False, cdb_consts.CDB1_BANKB_ADMIN_STATUS: False, cdb_consts.CDB1_BANKB_VALID_STATUS: False},
            cdb_consts.CDB1_IMAGE_INFO: 7,
            cdb_consts.CDB1_BANKA_MAJOR_VERSION: 1, cdb_consts.CDB1_BANKA_MINOR_VERSION: 0, cdb_consts.CDB1_BANKA_BUILD_VERSION: 0,
            cdb_consts.CDB1_BANKB_MAJOR_VERSION: 2, cdb_consts.CDB1_BANKB_MINOR_VERSION: 0, cdb_consts.CDB1_BANKB_BUILD_VERSION: 0,
            cdb_consts.CDB1_FACTORY_MAJOR_VERSION: 0, cdb_consts.CDB1_FACTORY_MINOR_VERSION: 0, cdb_consts.CDB1_FACTORY_BUILD_VERSION: 0}
        ]
        mock_fw_hdlr.get_cmd_status_code.return_value = {
            cdb_consts.CDB1_IS_BUSY: False,
            cdb_consts.CDB1_HAS_FAILED: True,
            cdb_consts.CDB1_STATUS: 0x06,
        }
        result = self.api.get_module_fw_info()
        assert result['status'] is True
        mock_fw_hdlr.enter_password.assert_called_once()

    @patch('sonic_platform_base.sonic_xcvr.api.public.cmis.CmisApi.is_cdb_supported', MagicMock(return_value=True))
    def test_get_module_fw_info_eeprom_password_fallback(self):
        """CDB command 0001h does not unlock the module, the EEPROM password entry does"""
        mock_fw_hdlr = self._setup_cdb_fw_hdlr()
        mock_fw_hdlr.get_firmware_info.side_effect = [
            False,
            False,
            {cdb_consts.CDB1_FIRMWARE_STATUS: {
                cdb_consts.CDB1_BANKA_OPER_STATUS: True, cdb_consts.CDB1_BANKA_ADMIN_STATUS: True, cdb_consts.CDB1_BANKA_VALID_STATUS: False,
                cdb_consts.CDB1_BANKB_OPER_STATUS: False, cdb_consts.CDB1_BANKB_ADMIN_STATUS: False, cdb_consts.CDB1_BANKB_VALID_STATUS: False},
            cdb_consts.CDB1_IMAGE_INFO: 7,
            cdb_consts.CDB1_BANKA_MAJOR_VERSION: 1, cdb_consts.CDB1_BANKA_MINOR_VERSION: 0, cdb_consts.CDB1_BANKA_BUILD_VERSION: 0,
            cdb_consts.CDB1_BANKB_MAJOR_VERSION: 2, cdb_consts.CDB1_BANKB_MINOR_VERSION: 0, cdb_consts.CDB1_BANKB_BUILD_VERSION: 0,
            cdb_consts.CDB1_FACTORY_MAJOR_VERSION: 0, cdb_consts.CDB1_FACTORY_MINOR_VERSION: 0, cdb_consts.CDB1_FACTORY_BUILD_VERSION: 0}
        ]
        mock_fw_hdlr.get_cmd_status_code.return_value = {
            cdb_consts.CDB1_IS_BUSY: False,
            cdb_consts.CDB1_HAS_FAILED: True,
            cdb_consts.CDB1_STATUS: 0x06,
        }
        self.api.enter_password_via_memory = MagicMock(return_value=True)
        result = self.api.get_module_fw_info()
        assert result['status'] is True
        mock_fw_hdlr.enter_password.assert_called_once()
        self.api.enter_password_via_memory.assert_called_once_with(cdb_consts.CDB_DEFAULT_PASSWORD)
        del self.api.enter_password_via_memory

    @patch('sonic_platform_base.sonic_xcvr.api.public.cmis.CmisApi.is_cdb_supported', MagicMock(return_value=True))
    # CDB fails here, so the lower memory fallback runs; keep it off the shared eeprom mock
    @patch('sonic_platform_base.sonic_xcvr.api.public.cmis.CmisApi.get_module_active_firmware', MagicMock(return_value='N/A'))
    @patch('sonic_platform_base.sonic_xcvr.api.public.cmis.CmisApi.get_module_inactive_firmware', MagicMock(return_value='N/A'))
    def test_get_module_fw_info_eeprom_password_fallback_fails(self):
        """Neither password entry method unlocks the module"""
        mock_fw_hdlr = self._setup_cdb_fw_hdlr()
        mock_fw_hdlr.get_firmware_info.return_value = False
        mock_fw_hdlr.get_cmd_status_code.return_value = {
            cdb_consts.CDB1_IS_BUSY: False,
            cdb_consts.CDB1_HAS_FAILED: True,
            cdb_consts.CDB1_STATUS: 0x06,
        }
        self.api.enter_password_via_memory = MagicMock(return_value=False)
        result = self.api.get_module_fw_info()
        assert result['status'] is False
        assert result['result'] == 0
        # EEPROM fallback failed -> no third CDB read is attempted
        assert mock_fw_hdlr.get_firmware_info.call_count == 2
        self.api.enter_password_via_memory.assert_called_once_with(cdb_consts.CDB_DEFAULT_PASSWORD)
        del self.api.enter_password_via_memory

    @patch('sonic_platform_base.sonic_xcvr.api.public.cmis.CmisApi.is_cdb_supported', MagicMock(return_value=True))
    # CDB fails here, so the lower memory fallback runs; keep it off the shared eeprom mock
    @patch('sonic_platform_base.sonic_xcvr.api.public.cmis.CmisApi.get_module_active_firmware', MagicMock(return_value='N/A'))
    @patch('sonic_platform_base.sonic_xcvr.api.public.cmis.CmisApi.get_module_inactive_firmware', MagicMock(return_value='N/A'))
    def test_get_module_fw_info_no_password_fallback_on_other_error(self):
        """A non-password CDB failure must not trigger either password path"""
        mock_fw_hdlr = self._setup_cdb_fw_hdlr()
        mock_fw_hdlr.get_firmware_info.return_value = False
        mock_fw_hdlr.get_cmd_status_code.return_value = {
            cdb_consts.CDB1_IS_BUSY: False,
            cdb_consts.CDB1_HAS_FAILED: True,
            cdb_consts.CDB1_STATUS: 0x04,
        }
        self.api.enter_password_via_memory = MagicMock(return_value=True)
        result = self.api.get_module_fw_info()
        assert result['status'] is False
        mock_fw_hdlr.enter_password.assert_not_called()
        self.api.enter_password_via_memory.assert_not_called()
        del self.api.enter_password_via_memory

    @pytest.mark.parametrize("input_param, run_result, expected", [
        (1, True,  (True, 'Module FW run: Success\n')),
        (1, False, (False, 'Module FW run: Fail\nFW_run_status 64\n')),
    ])
    def test_module_fw_run(self, input_param, run_result, expected):
        mock_fw_hdlr = self._setup_cdb_fw_hdlr()
        mock_fw_hdlr.run_fw_image.return_value = run_result
        if not run_result:
            mock_fw_hdlr.get_cmd_status_code.return_value = {
                cdb_consts.CDB1_IS_BUSY: False,
                cdb_consts.CDB1_HAS_FAILED: True,
                cdb_consts.CDB1_STATUS: 0x00,
            }
        result = self.api.module_fw_run(input_param)
        assert result == expected

    def test_module_fw_run_no_handler(self):
        self.api._cdb_fw_hdlr = None
        self.api._init_cdb_fw_handler = False
        result = self.api.module_fw_run(1)
        assert result == (False, "CDB NOT supported on this module")

    def test_module_fw_run_password_retry_success(self):
        mock_fw_hdlr = self._setup_cdb_fw_hdlr()
        mock_fw_hdlr.run_fw_image.side_effect = [False, True]
        mock_fw_hdlr.get_cmd_status_code.return_value = {
            cdb_consts.CDB1_IS_BUSY: False,
            cdb_consts.CDB1_HAS_FAILED: True,
            cdb_consts.CDB1_STATUS: 0x06,
        }
        result = self.api.module_fw_run(1)
        assert result == (True, 'Module FW run: Success after password retry\n')
        mock_fw_hdlr.enter_password.assert_called_once()

    def test_module_fw_run_password_retry_fail(self):
        mock_fw_hdlr = self._setup_cdb_fw_hdlr()
        mock_fw_hdlr.run_fw_image.side_effect = [False, False]
        mock_fw_hdlr.get_cmd_status_code.return_value = {
            cdb_consts.CDB1_IS_BUSY: False,
            cdb_consts.CDB1_HAS_FAILED: True,
            cdb_consts.CDB1_STATUS: 0x06,
        }
        status, txt = self.api.module_fw_run(1)
        assert status is False
        assert 'Fail after password retry' in txt

    @pytest.mark.parametrize("commit_result, expected", [
        (True, (True, 'Module FW commit: Success\n')),
        (False, (False, 'Module FW commit: Fail\nFW_commit_status 64\n')),
    ])
    def test_module_fw_commit(self, commit_result, expected):
        mock_fw_hdlr = self._setup_cdb_fw_hdlr()
        mock_fw_hdlr.commit_fw_image.return_value = commit_result
        if not commit_result:
            mock_fw_hdlr.get_cmd_status_code.return_value = {
                cdb_consts.CDB1_IS_BUSY: False,
                cdb_consts.CDB1_HAS_FAILED: True,
                cdb_consts.CDB1_STATUS: 0x00,
            }
        result = self.api.module_fw_commit()
        assert result == expected

    def test_module_fw_commit_no_handler(self):
        self.api._cdb_fw_hdlr = None
        self.api._init_cdb_fw_handler = False
        result = self.api.module_fw_commit()
        assert result == (False, "CDB NOT supported on this module")

    def test_module_fw_commit_password_retry_success(self):
        mock_fw_hdlr = self._setup_cdb_fw_hdlr()
        mock_fw_hdlr.commit_fw_image.side_effect = [False, True]
        mock_fw_hdlr.get_cmd_status_code.return_value = {
            cdb_consts.CDB1_IS_BUSY: False,
            cdb_consts.CDB1_HAS_FAILED: True,
            cdb_consts.CDB1_STATUS: 0x06,
        }
        result = self.api.module_fw_commit()
        assert result == (True, 'Module FW commit: Success after password retry\n')
        mock_fw_hdlr.enter_password.assert_called_once()

    def test_module_fw_commit_password_retry_fail(self):
        mock_fw_hdlr = self._setup_cdb_fw_hdlr()
        mock_fw_hdlr.commit_fw_image.side_effect = [False, False]
        mock_fw_hdlr.get_cmd_status_code.return_value = {
            cdb_consts.CDB1_IS_BUSY: False,
            cdb_consts.CDB1_HAS_FAILED: True,
            cdb_consts.CDB1_STATUS: 0x06,
        }
        status, txt = self.api.module_fw_commit()
        assert status is False
        assert 'Fail after password retry' in txt

    @pytest.mark.parametrize("input_param, mock_response, expected", [
        (
            'abc',
            [{'status': True, 'info': '', 'result': ('a', 1, 1, 0, 'b', 0, 0, 0, 'a', 'b')},
             {'status': True, 'info': '', 'feature': (112, 2048, True, True, 2048)},
             (True, ''), (True, ''), (True, '')],
            (True, '')
        ),
        (
            'abc',
            [{'status': False, 'info': '', 'result': None},
             {'status': True, 'info': '', 'feature': (112, 2048, True, True, 2048)},
             (True, ''), (True, ''), (True, '')],
            (False, '')
        ),
        (
            'abc',
            [{'status': True, 'info': '', 'result': ('a', 1, 1, 0, 'b', 0, 0, 0, 'a', 'b')},
             {'status': False, 'info': '', 'feature': None},
             (True, ''), (True, ''), (True, '')],
            (False, '')
        ),
        (
            'abc',
            [{'status': True, 'info': '', 'result': ('a', 1, 1, 0, 'b', 0, 0, 0, 'a', 'b')},
             {'status': True, 'info': '', 'feature': (112, 2048, True, True, 2048)},
             (False, ''), (True, ''), (True, '')],
            (False, '')
        ),
        (
            'abc',
            [{'status': True, 'info': '', 'result': ('a', 1, 1, 0, 'b', 0, 0, 0, 'a', 'b')},
             {'status': True, 'info': '', 'feature': (112, 2048, True, True, 2048)},
             (True, ''), (False, 'run error'), (True, '')],
            (False, 'Module FW run failed\nrun error')
        ),
        (
            'abc',
            [{'status': True, 'info': '', 'result': ('a', 1, 1, 0, 'b', 0, 0, 0, 'a', 'b')},
             {'status': True, 'info': '', 'feature': (112, 2048, True, True, 2048)},
             (True, ''), (True, ''), (False, 'commit error')],
            (False, 'Module FW commit failed\ncommit error')
        ),
    ])
    @patch('sonic_platform_base.sonic_xcvr.api.public.cdb_fw.time.sleep')
    def test_module_fw_upgrade(self, mock_sleep, input_param, mock_response, expected):
        with patch.object(self.api, 'get_module_fw_info', return_value=mock_response[0]), \
             patch.object(self.api, 'get_module_fw_mgmt_feature', return_value=mock_response[1]), \
             patch.object(self.api, 'module_fw_download', return_value=mock_response[2]), \
             patch.object(self.api, 'module_fw_run', return_value=mock_response[3]), \
             patch.object(self.api, 'module_fw_commit', return_value=mock_response[4]):
            result = self.api.module_fw_upgrade(input_param)
            assert result == expected

    @patch('sonic_platform_base.sonic_xcvr.api.public.cdb_fw.time.sleep')
    def test_module_fw_download_no_handler(self, mock_sleep):
        self.api._cdb_fw_hdlr = None
        self.api._init_cdb_fw_handler = False
        result = self.api.module_fw_download(112, 2048, True, True, 2048, '/tmp/fw.bin')
        assert result == (False, "CDB NOT supported on this module")

    @patch('sonic_platform_base.sonic_xcvr.api.public.cdb_fw.time.sleep')
    def test_module_fw_download_file_not_found(self, mock_sleep):
        mock_fw_hdlr = self._setup_cdb_fw_hdlr()
        mock_fw_hdlr.start_fw_download.side_effect = FileNotFoundError()
        result = self.api.module_fw_download(112, 2048, True, True, 2048, '/nonexistent/fw.bin')
        assert result[0] is False
        assert 'incorrect' in result[1]

    @patch('sonic_platform_base.sonic_xcvr.api.public.cdb_fw.time.sleep')
    @patch('builtins.open', new_callable=lambda: lambda *a, **k: MagicMock)
    def test_module_fw_download_start_fail(self, mock_open_cls, mock_sleep):
        mock_fw_hdlr = self._setup_cdb_fw_hdlr()
        mock_fw_hdlr.start_fw_download.return_value = False
        mock_fw_hdlr.get_cmd_status_code.return_value = {
            cdb_consts.CDB1_IS_BUSY: False,
            cdb_consts.CDB1_HAS_FAILED: True,
            cdb_consts.CDB1_STATUS: 0x04,
        }
        result = self.api.module_fw_download(112, 2048, True, True, 2048, '/tmp/fw.bin')
        assert result[0] is False
        assert 'Fail' in result[1]
        mock_fw_hdlr.abort_fw_download.assert_called_once()

    @patch('sonic_platform_base.sonic_xcvr.api.public.cdb_fw.time.sleep')
    def test_module_fw_download_start_password_retry_success(self, mock_sleep):
        mock_fw_hdlr = self._setup_cdb_fw_hdlr()
        mock_fw_hdlr.start_fw_download.side_effect = [False, True]
        mock_fw_hdlr.get_cmd_status_code.return_value = {
            cdb_consts.CDB1_IS_BUSY: False,
            cdb_consts.CDB1_HAS_FAILED: True,
            cdb_consts.CDB1_STATUS: 0x06,
        }
        mock_fw_hdlr.write_lpl_block.return_value = True
        mock_fw_hdlr.complete_fw_download.return_value = True
        from unittest.mock import mock_open
        m = mock_open(read_data=b'\x00' * 256)
        m.return_value.seek = MagicMock()
        m.return_value.tell = MagicMock(return_value=256)
        with patch('builtins.open', m):
            result = self.api.module_fw_download(112, 2048, True, True, 2048, '/tmp/fw.bin')
        assert result[0] is True
        mock_fw_hdlr.enter_password.assert_called_once()

    @patch('sonic_platform_base.sonic_xcvr.api.public.cdb_fw.time.sleep')
    def test_module_fw_download_lpl_success(self, mock_sleep):
        mock_fw_hdlr = self._setup_cdb_fw_hdlr()
        mock_fw_hdlr.start_fw_download.return_value = True
        mock_fw_hdlr.write_lpl_block.return_value = True
        mock_fw_hdlr.complete_fw_download.return_value = True
        from unittest.mock import mock_open
        m = mock_open(read_data=b'\x00' * 256)
        m.return_value.seek = MagicMock()
        m.return_value.tell = MagicMock(return_value=256)
        with patch('builtins.open', m):
            result = self.api.module_fw_download(112, 2048, True, True, 2048, '/tmp/fw.bin')
        assert result[0] is True
        assert 'Success' in result[1]

    @patch('sonic_platform_base.sonic_xcvr.api.public.cdb_fw.time.sleep')
    def test_module_fw_download_epl_success(self, mock_sleep):
        mock_fw_hdlr = self._setup_cdb_fw_hdlr()
        mock_fw_hdlr.start_fw_download.return_value = True
        mock_fw_hdlr.write_epl_block.return_value = True
        mock_fw_hdlr.complete_fw_download.return_value = True
        from unittest.mock import mock_open
        m = mock_open(read_data=b'\x00' * 256)
        m.return_value.seek = MagicMock()
        m.return_value.tell = MagicMock(return_value=256)
        with patch('builtins.open', m):
            result = self.api.module_fw_download(112, 2048, False, True, 2048, '/tmp/fw.bin')
        assert result[0] is True
        assert 'Success' in result[1]
        mock_fw_hdlr.write_epl_pages.assert_called()

    @patch('sonic_platform_base.sonic_xcvr.api.public.cdb_fw.time.sleep')
    def test_module_fw_download_block_write_fail(self, mock_sleep):
        mock_fw_hdlr = self._setup_cdb_fw_hdlr()
        mock_fw_hdlr.start_fw_download.return_value = True
        mock_fw_hdlr.write_lpl_block.return_value = False
        mock_fw_hdlr.get_cmd_status_code.return_value = {
            cdb_consts.CDB1_IS_BUSY: False,
            cdb_consts.CDB1_HAS_FAILED: True,
            cdb_consts.CDB1_STATUS: 0x04,
        }
        from unittest.mock import mock_open
        m = mock_open(read_data=b'\x00' * 256)
        m.return_value.seek = MagicMock()
        m.return_value.tell = MagicMock(return_value=256)
        with patch('builtins.open', m):
            result = self.api.module_fw_download(112, 2048, True, True, 2048, '/tmp/fw.bin')
        assert result[0] is False
        assert 'CDB download failed' in result[1]
        mock_fw_hdlr.abort_fw_download.assert_called_once()

    @patch('sonic_platform_base.sonic_xcvr.api.public.cdb_fw.time.sleep')
    def test_module_fw_download_epl_page_write_fail(self, mock_sleep):
        mock_fw_hdlr = self._setup_cdb_fw_hdlr()
        mock_fw_hdlr.start_fw_download.return_value = True
        mock_fw_hdlr.write_epl_pages.side_effect = AssertionError('Failed to write EPL page 0xa0 of the module')
        from unittest.mock import mock_open
        m = mock_open(read_data=b'\x00' * 256)
        m.return_value.seek = MagicMock()
        m.return_value.tell = MagicMock(return_value=256)
        with patch('builtins.open', m):
            result = self.api.module_fw_download(112, 2048, False, True, 2048, '/tmp/fw.bin')
        assert result[0] is False
        assert 'CDB download failed at block address 0x0: Failed to write EPL page 0xa0 of the module' in result[1]
        mock_fw_hdlr.write_epl_block.assert_not_called()

    @pytest.mark.parametrize("lplonly_flag, write_method", [(True, 'write_lpl_block'), (False, 'write_epl_block')])
    def test_module_fw_write_blocks_iter_yields_each_block(self, lplonly_flag, write_method):
        mock_fw_hdlr = self._setup_cdb_fw_hdlr()
        getattr(mock_fw_hdlr, write_method).return_value = True
        from unittest.mock import mock_open
        m = mock_open(read_data=b'\x00' * 256)
        m.return_value.seek = MagicMock()
        m.return_value.tell = MagicMock(return_value=400)
        with patch('builtins.open', m):
            blocks = list(self.api.module_fw_write_blocks_iter('/tmp/fw.bin', 112, 128, lplonly_flag))
        block_size = cdb_consts.LPL_MAX_PAYLOAD_SIZE if lplonly_flag else 128
        expected = []
        remaining = 400 - 112
        while remaining > 0:
            expected.append(min(remaining, block_size))
            remaining -= expected[-1]
        assert blocks == expected
        assert getattr(mock_fw_hdlr, write_method).call_count == len(expected)
        mock_fw_hdlr.abort_fw_download.assert_not_called()

    def test_module_fw_write_blocks_iter_aborts_on_failure(self):
        mock_fw_hdlr = self._setup_cdb_fw_hdlr()
        mock_fw_hdlr.write_lpl_block.side_effect = [True, False]
        mock_fw_hdlr.get_cmd_status_code.return_value = {
            cdb_consts.CDB1_IS_BUSY: False,
            cdb_consts.CDB1_HAS_FAILED: True,
            cdb_consts.CDB1_STATUS: 0x05,
        }
        from unittest.mock import mock_open
        m = mock_open(read_data=b'\x00' * 256)
        m.return_value.seek = MagicMock()
        m.return_value.tell = MagicMock(return_value=112 + 3 * cdb_consts.LPL_MAX_PAYLOAD_SIZE)
        written = []
        with patch('builtins.open', m):
            with pytest.raises(RuntimeError, match='CDB download failed. CDB Status: 69'):
                for count in self.api.module_fw_write_blocks_iter('/tmp/fw.bin', 112, 2048, True):
                    written.append(count)
        assert written == [cdb_consts.LPL_MAX_PAYLOAD_SIZE]
        mock_fw_hdlr.abort_fw_download.assert_called_once()

    def _fail_second_lpl_block(self, mock_fw_hdlr):
        mock_fw_hdlr.write_lpl_block.side_effect = [True, False]
        failed = {
            cdb_consts.CDB1_IS_BUSY: False,
            cdb_consts.CDB1_HAS_FAILED: True,
            cdb_consts.CDB1_STATUS: 0x05,
        }
        aborted = {
            cdb_consts.CDB1_IS_BUSY: False,
            cdb_consts.CDB1_HAS_FAILED: False,
            cdb_consts.CDB1_STATUS: 0x01,
        }
        # The Abort overwrites the status of the failed block write.
        mock_fw_hdlr.get_cmd_status_code.side_effect = \
            lambda: aborted if mock_fw_hdlr.abort_fw_download.called else failed
        from unittest.mock import mock_open
        m = mock_open(read_data=b'\x00' * 256)
        m.return_value.seek = MagicMock()
        m.return_value.tell = MagicMock(return_value=112 + 3 * cdb_consts.LPL_MAX_PAYLOAD_SIZE)
        with patch('builtins.open', m):
            with pytest.raises(RuntimeError) as excinfo:
                list(self.api.module_fw_write_blocks_iter('/tmp/fw.bin', 112, 2048, True))
        return str(excinfo.value)

    def test_module_fw_write_blocks_iter_reports_the_failed_block_status(self):
        mock_fw_hdlr = self._setup_cdb_fw_hdlr()
        mock_fw_hdlr.is_abort_supported = True
        mock_fw_hdlr.wait_for_cdb_status.return_value = [True, {}]
        mock_fw_hdlr.abort_fw_download.return_value = True

        assert self._fail_second_lpl_block(mock_fw_hdlr) == 'CDB download failed. CDB Status: 69'
        mock_fw_hdlr.abort_fw_download.assert_called_once_with()

    def test_module_fw_write_blocks_iter_no_abort_when_not_supported(self):
        mock_fw_hdlr = self._setup_cdb_fw_hdlr()
        mock_fw_hdlr.is_abort_supported = False

        assert 'CDB Status: 69' in self._fail_second_lpl_block(mock_fw_hdlr)
        mock_fw_hdlr.wait_for_cdb_status.assert_not_called()
        mock_fw_hdlr.abort_fw_download.assert_not_called()

    def test_module_fw_write_blocks_iter_no_abort_when_cdb_busy(self):
        mock_fw_hdlr = self._setup_cdb_fw_hdlr()
        mock_fw_hdlr.is_abort_supported = True
        mock_fw_hdlr.wait_for_cdb_status.return_value = [False, None]

        assert 'CDB Status: 69' in self._fail_second_lpl_block(mock_fw_hdlr)
        mock_fw_hdlr.abort_fw_download.assert_not_called()

    def test_module_fw_start_download_no_abort_when_not_supported(self):
        mock_fw_hdlr = self._setup_cdb_fw_hdlr()
        mock_fw_hdlr.is_abort_supported = False
        mock_fw_hdlr.start_fw_download.return_value = False
        mock_fw_hdlr.get_cmd_status_code.return_value = {
            cdb_consts.CDB1_IS_BUSY: False,
            cdb_consts.CDB1_HAS_FAILED: True,
            cdb_consts.CDB1_STATUS: 0x04,
        }

        success, txt = self.api.module_fw_start_download('/tmp/fw.bin')

        assert success is False
        assert 'FW_start_status 68' in txt
        mock_fw_hdlr.abort_fw_download.assert_not_called()

    @patch('sonic_platform_base.sonic_xcvr.api.public.cdb_fw.time.sleep')
    def test_module_fw_download_complete_fail(self, mock_sleep):
        mock_fw_hdlr = self._setup_cdb_fw_hdlr()
        mock_fw_hdlr.start_fw_download.return_value = True
        mock_fw_hdlr.write_lpl_block.return_value = True
        mock_fw_hdlr.complete_fw_download.return_value = False
        mock_fw_hdlr.get_cmd_status_code.return_value = {
            cdb_consts.CDB1_IS_BUSY: False,
            cdb_consts.CDB1_HAS_FAILED: True,
            cdb_consts.CDB1_STATUS: 0x04,
        }
        from unittest.mock import mock_open
        m = mock_open(read_data=b'\x00' * 256)
        m.return_value.seek = MagicMock()
        m.return_value.tell = MagicMock(return_value=256)
        with patch('builtins.open', m):
            result = self.api.module_fw_download(112, 2048, True, True, 2048, '/tmp/fw.bin')
        assert result[0] is False
        assert 'FW_complete_status' in result[1]


    @pytest.mark.parametrize("mock_response, expected", [
        ([0, 0, 0],
        {
            'type': 'QSFP-DD Double Density 8X Pluggable Transceiver',
            'type_abbrv_name': 'QSFP-DD',
            'model': 'ABCD',
            'encoding': 'N/A',
            'ext_identifier': 'Power Class 8 (20.0W Max)',
            'ext_rateselect_compliance': 'N/A',
            'cable_type': 'Length Cable Assembly(m)',
            'cable_length': 0.0,
            'nominal_bit_rate': 'N/A',
            'specification_compliance': 'sm_media_interface',
            'application_advertisement': 'N/A',
            'media_lane_count': 1,
            'vendor_rev': '0.0',
            'host_electrical_interface': '400GAUI-8 C2M (Annex 120E)',
            'vendor_oui': 'xx-xx-xx',
            'manufacturer': 'VENDOR_NAME',
            'media_interface_technology': '1550 nm DFB',
            'media_interface_code': '400ZR, DWDM, amplified',
            'serial': '00000000',
            'host_lane_count': 8,
            'active_apsel_hostlane1': 1,
            'active_apsel_hostlane2': 1,
            'active_apsel_hostlane3': 1,
            'active_apsel_hostlane4': 1,
            'active_apsel_hostlane5': 1,
            'active_apsel_hostlane6': 1,
            'active_apsel_hostlane7': 1,
            'active_apsel_hostlane8': 1,
            'hardware_rev': '0.0',
            'cmis_rev': '5.0',
            'media_lane_assignment_option': 1,
            'connector': 'LC',
            'host_lane_assignment_option': 1,
            'vendor_date': '21010100',
            'vdm_supported': True,
        })
    ])
    def test_get_transceiver_info(self, mock_response, expected):
        self.api.xcvr_eeprom.read = MagicMock()
        def mock_read(field):
            if field == consts.APPLS_ADVT_FIELD:
                return {
                    1: {
                        'host_electrical_interface_id': '400GAUI-8 C2M (Annex 120E)',
                        'module_media_interface_id': '400GBASE-DR4 (Cl 124)',
                        'media_lane_count': 1,
                        'host_lane_count': 8,
                        'host_lane_assignment_options': 1,
                        'media_lane_assignment_options': 1
                    }
                }
            elif field == consts.MEDIA_TYPE_FIELD:
                return 'sm_media_interface'
            elif field == consts.EXT_IDENTIFIER_FIELD:
                return {'Power Class': 'Power Class 8', 'MaxPower': 20.0}
            elif field == consts.IDENTIFIER_FIELD:
                return 'QSFP-DD Double Density 8X Pluggable Transceiver'
            elif field == consts.IDENTIFIER_ABBRV_FIELD:
                return 'QSFP-DD'
            elif field == consts.VENDOR_SN_FIELD:
                return '00000000'
            elif field == consts.VENDOR_NAME_FIELD:
                return 'VENDOR_NAME'
            elif field == consts.VENDOR_PN_FIELD:
                return 'ABCD'
            elif field == consts.CONNECTOR_FIELD:
                return 'LC'
            elif field == consts.CABLE_LENGTH_FIELD:
                return 0.0
            elif field == consts.VENDOR_DATE_FIELD:
                return '21010100'
            elif field == consts.VENDOR_OUI_FIELD:
                return 'xx-xx-xx'
            return None
        self.api.xcvr_eeprom.read.side_effect = mock_read

    @pytest.mark.parametrize("mock_response, expected",[
        (
            [
                50,
                3.3,
                [70, 70, 70, 70, 70, 70, 70, 70],
                [0.1, 0.1, 0.1, 0.1, 0.1, 0.1, 0.1, 0.1],
                [0.1, 0.1, 0.1, 0.1, 0.1, 0.1, 0.1, 0.1],
                True, True, True, True, True, True,
                {'monitor value': 40}
            ],
            {
                'temperature': 50,
                'voltage': 3.3,
                'tx1power': -10.0, 'tx2power': -10.0, 'tx3power': -10.0, 'tx4power': -10.0,
                'tx5power': -10.0, 'tx6power': -10.0, 'tx7power': -10.0, 'tx8power': -10.0,
                'rx1power': -10.0, 'rx2power': -10.0, 'rx3power': -10.0, 'rx4power': -10.0,
                'rx5power': -10.0, 'rx6power': -10.0, 'rx7power': -10.0, 'rx8power': -10.0,
                'tx1bias': 70, 'tx2bias': 70, 'tx3bias': 70, 'tx4bias': 70,
                'tx5bias': 70, 'tx6bias': 70, 'tx7bias': 70, 'tx8bias': 70,
                'laser_temperature': 40
            }
        ),
        (
            [
                50, 3.3,
                ['N/A', 'N/A', 'N/A', 'N/A', 'N/A', 'N/A', 'N/A', 'N/A'],
                None,
                None,
                False, False, False, False, False, False,
                {'monitor value': 40},
                None,
            ],
            None
        ),
        (
            [
                50, 3.3,
                ['N/A', 'N/A', 'N/A', 'N/A', 'N/A', 'N/A', 'N/A', 'N/A'],
                ['N/A', 'N/A', 'N/A', 'N/A', 'N/A', 'N/A', 'N/A', 'N/A'],
                ['N/A', 'N/A', 'N/A', 'N/A', 'N/A', 'N/A', 'N/A', 'N/A'],
                False, False, False, False, True, True,
                {'monitor value': 40},
                None,
            ],
            {
                'temperature': 50,
                'voltage': 3.3,
                'tx1power': 'N/A', 'tx2power': 'N/A', 'tx3power': 'N/A', 'tx4power': 'N/A',
                'tx5power': 'N/A', 'tx6power': 'N/A', 'tx7power': 'N/A', 'tx8power': 'N/A',
                'rx1power': 'N/A', 'rx2power': 'N/A', 'rx3power': 'N/A', 'rx4power': 'N/A',
                'rx5power': 'N/A', 'rx6power': 'N/A', 'rx7power': 'N/A', 'rx8power': 'N/A',
                'tx1bias': 'N/A', 'tx2bias': 'N/A', 'tx3bias': 'N/A', 'tx4bias': 'N/A',
                'tx5bias': 'N/A', 'tx6bias': 'N/A', 'tx7bias': 'N/A', 'tx8bias': 'N/A',
                'laser_temperature': 40
            }
        )
    ])
    def test_get_transceiver_dom_real_value(self, mock_response, expected):
        self.api.get_module_temperature = MagicMock()
        self.api.get_module_temperature.return_value = mock_response[0]
        self.api.get_voltage = MagicMock()
        self.api.get_voltage.return_value = mock_response[1]
        self.api.get_tx_bias = MagicMock()
        self.api.get_tx_bias.return_value = mock_response[2]
        self.api.get_rx_power = MagicMock()
        self.api.get_rx_power.return_value = mock_response[3]
        self.api.get_tx_power = MagicMock()
        self.api.get_tx_power.return_value = mock_response[4]
        self.api.get_rx_los_support = MagicMock()
        self.api.get_rx_los_support.return_value = mock_response[5]
        self.api.get_tx_fault_support = MagicMock()
        self.api.get_tx_fault_support.return_value = mock_response[6]
        self.api.get_tx_disable_support = MagicMock()
        self.api.get_tx_disable_support.return_value = mock_response[7]
        self.api.get_tx_bias_support = MagicMock()
        self.api.get_tx_bias_support.return_value = mock_response[8]
        self.api.get_tx_power_support = MagicMock()
        self.api.get_tx_power_support.return_value = mock_response[9]
        self.api.get_rx_power_support = MagicMock()
        self.api.get_rx_power_support.return_value = mock_response[10]
        self.api.get_laser_temperature = MagicMock()
        self.api.get_laser_temperature.return_value = mock_response[11]
        result = self.api.get_transceiver_dom_real_value()
        assert result == expected

    @pytest.mark.parametrize(
        "module_flag, tx_power_flag_dict, rx_power_flag_dict, tx_bias_flag_dict, aux_mon_types, expected_result",
        [
            # Test case 1: All flags present
            (
                {
                    'case_temp_flags': {
                        'case_temp_high_alarm_flag': True,
                        'case_temp_low_alarm_flag': False,
                        'case_temp_high_warn_flag': True,
                        'case_temp_low_warn_flag': False
                    },
                    'voltage_flags': {
                        'voltage_high_alarm_flag': True,
                        'voltage_low_alarm_flag': False,
                        'voltage_high_warn_flag': True,
                        'voltage_low_warn_flag': False
                    },
                    'aux2_flags': {
                        'aux2_high_alarm_flag': True,
                        'aux2_low_alarm_flag': False,
                        'aux2_high_warn_flag': True,
                        'aux2_low_warn_flag': False
                    },
                    'aux3_flags': {
                        'aux3_high_alarm_flag': True,
                        'aux3_low_alarm_flag': False,
                        'aux3_high_warn_flag': True,
                        'aux3_low_warn_flag': False
                    }
                },
                {
                    'tx_power_high_alarm': {f'TxPowerHighAlarmFlag{i}': i % 2 == 1 for i in range(1, 9)},
                    'tx_power_low_alarm': {f'TxPowerLowAlarmFlag{i}': i % 2 == 0 for i in range(1, 9)},
                    'tx_power_high_warn': {f'TxPowerHighWarnFlag{i}': i % 2 == 1 for i in range(1, 9)},
                    'tx_power_low_warn': {f'TxPowerLowWarnFlag{i}': i % 2 == 0 for i in range(1, 9)}
                },
                {
                    'rx_power_high_alarm': {f'RxPowerHighAlarmFlag{i}': i % 2 == 1 for i in range(1, 9)},
                    'rx_power_low_alarm': {f'RxPowerLowAlarmFlag{i}': i % 2 == 0 for i in range(1, 9)},
                    'rx_power_high_warn': {f'RxPowerHighWarnFlag{i}': i % 2 == 1 for i in range(1, 9)},
                    'rx_power_low_warn': {f'RxPowerLowWarnFlag{i}': i % 2 == 0 for i in range(1, 9)}
                },
                {
                    'tx_bias_high_alarm': {f'TxBiasHighAlarmFlag{i}': i % 2 == 1 for i in range(1, 9)},
                    'tx_bias_low_alarm': {f'TxBiasLowAlarmFlag{i}': i % 2 == 0 for i in range(1, 9)},
                    'tx_bias_high_warn': {f'TxBiasHighWarnFlag{i}': i % 2 == 1 for i in range(1, 9)},
                    'tx_bias_low_warn': {f'TxBiasLowWarnFlag{i}': i % 2 == 0 for i in range(1, 9)}
                },
                (0, 1, 0),
                {
                    'tempHAlarm': True,
                    'tempLAlarm': False,
                    'tempHWarn': True,
                    'tempLWarn': False,
                    'vccHAlarm': True,
                    'vccLAlarm': False,
                    'vccHWarn': True,
                    'vccLWarn': False,
                    'tx1powerHAlarm': True,
                    'tx1powerLAlarm': False,
                    'tx1powerHWarn': True,
                    'tx1powerLWarn': False,
                    'tx2powerHAlarm': False,
                    'tx2powerLAlarm': True,
                    'tx2powerHWarn': False,
                    'tx2powerLWarn': True,
                    'tx3powerHAlarm': True,
                    'tx3powerLAlarm': False,
                    'tx3powerHWarn': True,
                    'tx3powerLWarn': False,
                    'tx4powerHAlarm': False,
                    'tx4powerLAlarm': True,
                    'tx4powerHWarn': False,
                    'tx4powerLWarn': True,
                    'tx5powerHAlarm': True,
                    'tx5powerLAlarm': False,
                    'tx5powerHWarn': True,
                    'tx5powerLWarn': False,
                    'tx6powerHAlarm': False,
                    'tx6powerLAlarm': True,
                    'tx6powerHWarn': False,
                    'tx6powerLWarn': True,
                    'tx7powerHAlarm': True,
                    'tx7powerLAlarm': False,
                    'tx7powerHWarn': True,
                    'tx7powerLWarn': False,
                    'tx8powerHAlarm': False,
                    'tx8powerLAlarm': True,
                    'tx8powerHWarn': False,
                    'tx8powerLWarn': True,
                    'rx1powerHAlarm': True,
                    'rx1powerLAlarm': False,
                    'rx1powerHWarn': True,
                    'rx1powerLWarn': False,
                    'rx2powerHAlarm': False,
                    'rx2powerLAlarm': True,
                    'rx2powerHWarn': False,
                    'rx2powerLWarn': True,
                    'rx3powerHAlarm': True,
                    'rx3powerLAlarm': False,
                    'rx3powerHWarn': True,
                    'rx3powerLWarn': False,
                    'rx4powerHAlarm': False,
                    'rx4powerLAlarm': True,
                    'rx4powerHWarn': False,
                    'rx4powerLWarn': True,
                    'rx5powerHAlarm': True,
                    'rx5powerLAlarm': False,
                    'rx5powerHWarn': True,
                    'rx5powerLWarn': False,
                    'rx6powerHAlarm': False,
                    'rx6powerLAlarm': True,
                    'rx6powerHWarn': False,
                    'rx6powerLWarn': True,
                    'rx7powerHAlarm': True,
                    'rx7powerLAlarm': False,
                    'rx7powerHWarn': True,
                    'rx7powerLWarn': False,
                    'rx8powerHAlarm': False,
                    'rx8powerLAlarm': True,
                    'rx8powerHWarn': False,
                    'rx8powerLWarn': True,
                    'tx1biasHAlarm': True,
                    'tx1biasLAlarm': False,
                    'tx1biasHWarn': True,
                    'tx1biasLWarn': False,
                    'tx2biasHAlarm': False,
                    'tx2biasLAlarm': True,
                    'tx2biasHWarn': False,
                    'tx2biasLWarn': True,
                    'tx3biasHAlarm': True,
                    'tx3biasLAlarm': False,
                    'tx3biasHWarn': True,
                    'tx3biasLWarn': False,
                    'tx4biasHAlarm': False,
                    'tx4biasLAlarm': True,
                    'tx4biasHWarn': False,
                    'tx4biasLWarn': True,
                    'tx5biasHAlarm': True,
                    'tx5biasLAlarm': False,
                    'tx5biasHWarn': True,
                    'tx5biasLWarn': False,
                    'tx6biasHAlarm': False,
                    'tx6biasLAlarm': True,
                    'tx6biasHWarn': False,
                    'tx6biasLWarn': True,
                    'tx7biasHAlarm': True,
                    'tx7biasLAlarm': False,
                    'tx7biasHWarn': True,
                    'tx7biasLWarn': False,
                    'tx8biasHAlarm': False,
                    'tx8biasLAlarm': True,
                    'tx8biasHWarn': False,
                    'tx8biasLWarn': True,
                    'lasertempHAlarm': True,
                    'lasertempLAlarm': False,
                    'lasertempHWarn': True,
                    'lasertempLWarn': False
                }
            ),
        ]
    )
    def test_get_transceiver_dom_flags(self, module_flag, tx_power_flag_dict, rx_power_flag_dict, tx_bias_flag_dict, aux_mon_types, expected_result):
        self.api.get_module_level_flag = MagicMock(return_value=module_flag)
        self.api.get_tx_power_flag = MagicMock(return_value=tx_power_flag_dict)
        self.api.get_rx_power_flag = MagicMock(return_value=rx_power_flag_dict)
        self.api.get_tx_bias_flag = MagicMock(return_value=tx_bias_flag_dict)
        self.api.get_aux_mon_type = MagicMock(return_value=aux_mon_types)
        self.api.is_flat_memory = MagicMock(return_value=False)

        result = self.api.get_transceiver_dom_flags()
        assert result == expected_result

    @pytest.mark.parametrize("mock_response, expected",[
        (
            [
                True,
                {
                    'TempHighAlarm': 80, 'TempLowAlarm': 0, 'TempHighWarning': 75, 'TempLowWarning': 10,
                    'VoltageHighAlarm': 3.5, 'VoltageLowAlarm': 3.1, 'VoltageHighWarning': 3.45, 'VoltageLowWarning': 3.15,
                    'RxPowerHighAlarm': 1.0, 'RxPowerLowAlarm': 0.01, 'RxPowerHighWarning': 1.0, 'RxPowerLowWarning': 0.01,
                    'TxPowerHighAlarm': 1.0, 'TxPowerLowAlarm': 0.01, 'TxPowerHighWarning': 1.0, 'TxPowerLowWarning': 0.01,
                    'TxHighAlarm': 90, 'TxLowAlarm': 10, 'TxHighWarning': 80, 'TxLowWarning': 20,
                },
                1,
                {'high alarm': 80, 'low alarm': 10, 'high warn': 75, 'low warn': 20},
            ],
            {
                'temphighalarm': 80, 'templowalarm': 0, 'temphighwarning': 75, 'templowwarning': 10,
                'vcchighalarm': 3.5, 'vcclowalarm': 3.1, 'vcchighwarning': 3.45, 'vcclowwarning': 3.15,
                'txpowerhighalarm': 0.0, 'txpowerlowalarm': -20.0, 'txpowerhighwarning': 0.0, 'txpowerlowwarning': -20.0,
                'rxpowerhighalarm': 0.0, 'rxpowerlowalarm': -20.0, 'rxpowerhighwarning': 0.0, 'rxpowerlowwarning': -20.0,
                'txbiashighalarm': 180, 'txbiaslowalarm': 20, 'txbiashighwarning': 160, 'txbiaslowwarning': 40,
                'lasertemphighalarm': 80, 'lasertemplowalarm': 10, 'lasertemphighwarning': 75, 'lasertemplowwarning': 20,
            }
        ),
        ([None, None, None, None, None], None),
        (
            [False, None, None, None, None],
            {
                'temphighalarm': 'N/A', 'templowalarm': 'N/A', 'temphighwarning': 'N/A', 'templowwarning': 'N/A',
                'vcchighalarm': 'N/A', 'vcclowalarm': 'N/A', 'vcchighwarning': 'N/A', 'vcclowwarning': 'N/A',
                'txpowerhighalarm': 'N/A', 'txpowerlowalarm': 'N/A', 'txpowerhighwarning': 'N/A', 'txpowerlowwarning': 'N/A',
                'rxpowerhighalarm': 'N/A', 'rxpowerlowalarm': 'N/A', 'rxpowerhighwarning': 'N/A', 'rxpowerlowwarning': 'N/A',
                'txbiashighalarm': 'N/A', 'txbiaslowalarm': 'N/A', 'txbiashighwarning': 'N/A', 'txbiaslowwarning': 'N/A',
            }
        ),
        ([True, None, None, None, None], None)
    ])
    def test_get_transceiver_threshold_info(self, mock_response, expected):
        self.api.get_transceiver_thresholds_support = MagicMock()
        self.api.get_transceiver_thresholds_support.return_value = mock_response[0]
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.read.side_effect = mock_response[1:3]
        self.api.get_laser_temperature = MagicMock()
        self.api.get_laser_temperature.return_value = mock_response[3]
        result = self.api.get_transceiver_threshold_info()
        assert result == expected

    @pytest.mark.parametrize("mock_response, expected",[
        (
            [
                'ModuleReady', 'No Fault detected',
                False,
                {'DP1State': 'DataPathActivated', 'DP2State': 'DataPathActivated',
                 'DP3State': 'DataPathActivated', 'DP4State': 'DataPathActivated',
                 'DP5State': 'DataPathActivated', 'DP6State': 'DataPathActivated',
                 'DP7State': 'DataPathActivated', 'DP8State': 'DataPathActivated'},
                {
                    'TxOutputStatus1': True, 'TxOutputStatus2': True,
                    'TxOutputStatus3': True, 'TxOutputStatus4': True,
                    'TxOutputStatus5': True, 'TxOutputStatus6': True,
                    'TxOutputStatus7': True, 'TxOutputStatus8': True
                },
                {
                    'RxOutputStatus1': True, 'RxOutputStatus2': True,
                    'RxOutputStatus3': True, 'RxOutputStatus4': True,
                    'RxOutputStatus5': True, 'RxOutputStatus6': True,
                    'RxOutputStatus7': True, 'RxOutputStatus8': True
                },
                {
                    'ConfigStatusLane1': 'ConfigSuccess', 'ConfigStatusLane2': 'ConfigSuccess',
                    'ConfigStatusLane3': 'ConfigSuccess', 'ConfigStatusLane4': 'ConfigSuccess',
                    'ConfigStatusLane5': 'ConfigSuccess', 'ConfigStatusLane6': 'ConfigSuccess',
                    'ConfigStatusLane7': 'ConfigSuccess', 'ConfigStatusLane8': 'ConfigSuccess'
                },
                {
                    'DPInitPending1': False, 'DPInitPending2': False,
                    'DPInitPending3': False, 'DPInitPending4': False,
                    'DPInitPending5': False, 'DPInitPending6': False,
                    'DPInitPending7': False, 'DPInitPending8': False
                },
                0, [False, False, False, False, False, False, False, False],
                [False, True, False, False, False, False, False, False],
            ],
            {
                'module_state': 'ModuleReady',
                'module_fault_cause': 'No Fault detected',
                'DP1State': 'DataPathActivated',
                'DP2State': 'DataPathActivated',
                'DP3State': 'DataPathActivated',
                'DP4State': 'DataPathActivated',
                'DP5State': 'DataPathActivated',
                'DP6State': 'DataPathActivated',
                'DP7State': 'DataPathActivated',
                'DP8State': 'DataPathActivated',
                'tx1OutputStatus': True,
                'tx2OutputStatus': True,
                'tx3OutputStatus': True,
                'tx4OutputStatus': True,
                'tx5OutputStatus': True,
                'tx6OutputStatus': True,
                'tx7OutputStatus': True,
                'tx8OutputStatus': True,
                'rx1OutputStatusHostlane': True,
                'rx2OutputStatusHostlane': True,
                'rx3OutputStatusHostlane': True,
                'rx4OutputStatusHostlane': True,
                'rx5OutputStatusHostlane': True,
                'rx6OutputStatusHostlane': True,
                'rx7OutputStatusHostlane': True,
                'rx8OutputStatusHostlane': True,
                "tx_disabled_channel": 0,
                "tx1disable": False,
                "tx2disable": False,
                "tx3disable": False,
                "tx4disable": False,
                "tx5disable": False,
                "tx6disable": False,
                "tx7disable": False,
                "tx8disable": False,
                'config_state_hostlane1': 'ConfigSuccess',
                'config_state_hostlane2': 'ConfigSuccess',
                'config_state_hostlane3': 'ConfigSuccess',
                'config_state_hostlane4': 'ConfigSuccess',
                'config_state_hostlane5': 'ConfigSuccess',
                'config_state_hostlane6': 'ConfigSuccess',
                'config_state_hostlane7': 'ConfigSuccess',
                'config_state_hostlane8': 'ConfigSuccess',
                'dpdeinit_hostlane1' : False,
                'dpdeinit_hostlane2' : True,
                'dpdeinit_hostlane3' : False,
                'dpdeinit_hostlane4' : False,
                'dpdeinit_hostlane5' : False,
                'dpdeinit_hostlane6' : False,
                'dpdeinit_hostlane7' : False,
                'dpdeinit_hostlane8' : False,
                'dpinit_pending_hostlane1': False,
                'dpinit_pending_hostlane2': False,
                'dpinit_pending_hostlane3': False,
                'dpinit_pending_hostlane4': False,
                'dpinit_pending_hostlane5': False,
                'dpinit_pending_hostlane6': False,
                'dpinit_pending_hostlane7': False,
                'dpinit_pending_hostlane8': False,
            }
        ),
        (
            [
                'ModuleReady', 'No Fault detected',
                True,
                {'DP1State': 'DataPathActivated', 'DP2State': 'DataPathActivated',
                 'DP3State': 'DataPathActivated', 'DP4State': 'DataPathActivated',
                 'DP5State': 'DataPathActivated', 'DP6State': 'DataPathActivated',
                 'DP7State': 'DataPathActivated', 'DP8State': 'DataPathActivated'},
                {'TxOutputStatus1': True},
                {
                    'RxOutputStatus1': True, 'RxOutputStatus2': True,
                    'RxOutputStatus3': True, 'RxOutputStatus4': True,
                    'RxOutputStatus5': True, 'RxOutputStatus6': True,
                    'RxOutputStatus7': True, 'RxOutputStatus8': True
                },
                {
                    'ConfigStatusLane1': 'ConfigSuccess', 'ConfigStatusLane2': 'ConfigSuccess',
                    'ConfigStatusLane3': 'ConfigSuccess', 'ConfigStatusLane4': 'ConfigSuccess',
                    'ConfigStatusLane5': 'ConfigSuccess', 'ConfigStatusLane6': 'ConfigSuccess',
                    'ConfigStatusLane7': 'ConfigSuccess', 'ConfigStatusLane8': 'ConfigSuccess'
                },
                {
                    'DPInitPending1': False, 'DPInitPending2': False,
                    'DPInitPending3': False, 'DPInitPending4': False,
                    'DPInitPending5': False, 'DPInitPending6': False,
                    'DPInitPending7': False, 'DPInitPending8': False
                },

                None, None, None
            ],
            {
                'module_state': 'ModuleReady',
                'module_fault_cause': 'No Fault detected',
            }
        )
    ])
    def test_get_transceiver_status(self, mock_response, expected):
        self.api.get_module_state = MagicMock()
        self.api.get_module_state.return_value = mock_response[0]
        self.api.get_module_fault_cause = MagicMock()
        self.api.get_module_fault_cause.return_value = mock_response[1]
        self.api.is_flat_memory = MagicMock()
        self.api.is_flat_memory.return_value = mock_response[2]
        self.api.get_datapath_state = MagicMock()
        self.api.get_datapath_state.return_value = mock_response[3]
        self.api.get_tx_output_status = MagicMock()
        self.api.get_tx_output_status.return_value = mock_response[4]
        self.api.get_rx_output_status = MagicMock()
        self.api.get_rx_output_status.return_value = mock_response[5]
        self.api.get_config_datapath_hostlane_status = MagicMock()
        self.api.get_config_datapath_hostlane_status.return_value = mock_response[6]
        self.api.get_dpinit_pending = MagicMock()
        self.api.get_dpinit_pending.return_value = mock_response[7]

        self.api.get_tx_disable_channel = MagicMock()
        self.api.get_tx_disable_channel.return_value = mock_response[8]
        self.api.get_tx_disable = MagicMock()
        self.api.get_tx_disable.return_value = mock_response[9]
        with patch.object(self.api, 'get_datapath_deinit', return_value=mock_response[10]):
            result = self.api.get_transceiver_status()
            assert result == expected

    @pytest.mark.parametrize(
        "module_faults, tx_fault, tx_los, tx_cdr_lol, tx_eq_fault, rx_los, rx_cdr_lol, expected_result",
        [
            # Test case 1: All flags present for lanes 1 to 8
            (
                (True, False, True),
                [True, False, True, False, True, False, True, False],
                [False, True, False, True, False, True, False, True],
                [True, False, True, False, True, False, True, False],
                [False, True, False, True, False, True, False, True],
                [True, False, True, False, True, False, True, False],
                [False, True, False, True, False, True, False, True],
                {
                    'datapath_firmware_fault': True,
                    'module_firmware_fault': False,
                    'module_state_changed': True,
                    'tx1fault': True,
                    'tx2fault': False,
                    'tx3fault': True,
                    'tx4fault': False,
                    'tx5fault': True,
                    'tx6fault': False,
                    'tx7fault': True,
                    'tx8fault': False,
                    'rx1los': True,
                    'rx2los': False,
                    'rx3los': True,
                    'rx4los': False,
                    'rx5los': True,
                    'rx6los': False,
                    'rx7los': True,
                    'rx8los': False,
                    'tx1los_hostlane': False,
                    'tx2los_hostlane': True,
                    'tx3los_hostlane': False,
                    'tx4los_hostlane': True,
                    'tx5los_hostlane': False,
                    'tx6los_hostlane': True,
                    'tx7los_hostlane': False,
                    'tx8los_hostlane': True,
                    'tx1cdrlol_hostlane': True,
                    'tx2cdrlol_hostlane': False,
                    'tx3cdrlol_hostlane': True,
                    'tx4cdrlol_hostlane': False,
                    'tx5cdrlol_hostlane': True,
                    'tx6cdrlol_hostlane': False,
                    'tx7cdrlol_hostlane': True,
                    'tx8cdrlol_hostlane': False,
                    'tx1_eq_fault': False,
                    'tx2_eq_fault': True,
                    'tx3_eq_fault': False,
                    'tx4_eq_fault': True,
                    'tx5_eq_fault': False,
                    'tx6_eq_fault': True,
                    'tx7_eq_fault': False,
                    'tx8_eq_fault': True,
                    'rx1cdrlol': False,
                    'rx2cdrlol': True,
                    'rx3cdrlol': False,
                    'rx4cdrlol': True,
                    'rx5cdrlol': False,
                    'rx6cdrlol': True,
                    'rx7cdrlol': False,
                    'rx8cdrlol': True
                }
            ),
        ]
    )
    def test_get_transceiver_status_flags(self, module_faults, tx_fault, tx_los, tx_cdr_lol, tx_eq_fault, rx_los, rx_cdr_lol, expected_result):
        self.api.get_module_firmware_fault_state_changed = MagicMock(return_value=module_faults)
        self.api.get_tx_fault = MagicMock(return_value=tx_fault)
        self.api.get_tx_los = MagicMock(return_value=tx_los)
        self.api.get_tx_cdr_lol = MagicMock(return_value=tx_cdr_lol)
        self.api.get_rx_los = MagicMock(return_value=rx_los)
        self.api.get_rx_cdr_lol = MagicMock(return_value=rx_cdr_lol)
        with patch.object(self.api, 'get_tx_adaptive_eq_fail_flag', return_value=tx_eq_fault), \
             patch.object(self.api, 'is_flat_memory', return_value=False):
            result = self.api.get_transceiver_status_flags()
            assert result == expected_result

    @pytest.mark.parametrize("mock_response, expected",[
        (
            [
                {
                    'simultaneous_host_media_loopback_supported': True,
                    'per_lane_media_loopback_supported': True,
                    'per_lane_host_loopback_supported': True,
                    'host_side_input_loopback_supported': True,
                    'host_side_output_loopback_supported': True,
                    'media_side_input_loopback_supported': True,
                    'media_side_output_loopback_supported': True
                },
                False,
                False,
                [False, False, False, False, False, False, False, False],
                [False, False, False, False, False, False, False, False]
            ],
            {
                'simultaneous_host_media_loopback_supported': True,
                'per_lane_media_loopback_supported': True,
                'per_lane_host_loopback_supported': True,
                'host_side_input_loopback_supported': True,
                'host_side_output_loopback_supported': True,
                'media_side_input_loopback_supported': True,
                'media_side_output_loopback_supported': True,
                'media_output_loopback': False,
                'media_input_loopback': False,
                'host_output_loopback_lane1': False,
                'host_output_loopback_lane2': False,
                'host_output_loopback_lane3': False,
                'host_output_loopback_lane4': False,
                'host_output_loopback_lane5': False,
                'host_output_loopback_lane6': False,
                'host_output_loopback_lane7': False,
                'host_output_loopback_lane8': False,
                'host_input_loopback_lane1': False,
                'host_input_loopback_lane2': False,
                'host_input_loopback_lane3': False,
                'host_input_loopback_lane4': False,
                'host_input_loopback_lane5': False,
                'host_input_loopback_lane6': False,
                'host_input_loopback_lane7': False,
                'host_input_loopback_lane8': False
            }
        ),
        (
            [None, None, None, None, None],
            {
                'simultaneous_host_media_loopback_supported': 'N/A',
                'per_lane_media_loopback_supported': 'N/A',
                'per_lane_host_loopback_supported': 'N/A',
                'host_side_input_loopback_supported': 'N/A',
                'host_side_output_loopback_supported': 'N/A',
                'media_side_input_loopback_supported': 'N/A',
                'media_side_output_loopback_supported': 'N/A',
                'media_output_loopback': 'N/A',
                'media_input_loopback': 'N/A',
                'host_output_loopback_lane1': 'N/A',
                'host_output_loopback_lane2': 'N/A',
                'host_output_loopback_lane3': 'N/A',
                'host_output_loopback_lane4': 'N/A',
                'host_output_loopback_lane5': 'N/A',
                'host_output_loopback_lane6': 'N/A',
                'host_output_loopback_lane7': 'N/A',
                'host_output_loopback_lane8': 'N/A',
                'host_input_loopback_lane1': 'N/A',
                'host_input_loopback_lane2': 'N/A',
                'host_input_loopback_lane3': 'N/A',
                'host_input_loopback_lane4': 'N/A',
                'host_input_loopback_lane5': 'N/A',
                'host_input_loopback_lane6': 'N/A',
                'host_input_loopback_lane7': 'N/A',
                'host_input_loopback_lane8': 'N/A'
            }
        ),
        (
            [
                {
                    'simultaneous_host_media_loopback_supported': False,
                    'per_lane_media_loopback_supported': False,
                    'per_lane_host_loopback_supported': False,
                    'host_side_input_loopback_supported': False,
                    'host_side_output_loopback_supported': False,
                    'media_side_input_loopback_supported': False,
                    'media_side_output_loopback_supported': False
                },
                False,
                False,
                [False, False, False, False, False, False, False, False],
                [False, False, False, False, False, False, False, False]
            ],
            {
                'simultaneous_host_media_loopback_supported': False,
                'per_lane_media_loopback_supported': False,
                'per_lane_host_loopback_supported': False,
                'host_side_input_loopback_supported': False,
                'host_side_output_loopback_supported': False,
                'media_side_input_loopback_supported': False,
                'media_side_output_loopback_supported': False,
                'media_output_loopback': 'N/A',
                'media_input_loopback': 'N/A',
                'host_output_loopback_lane1': 'N/A',
                'host_output_loopback_lane2': 'N/A',
                'host_output_loopback_lane3': 'N/A',
                'host_output_loopback_lane4': 'N/A',
                'host_output_loopback_lane5': 'N/A',
                'host_output_loopback_lane6': 'N/A',
                'host_output_loopback_lane7': 'N/A',
                'host_output_loopback_lane8': 'N/A',
                'host_input_loopback_lane1': 'N/A',
                'host_input_loopback_lane2': 'N/A',
                'host_input_loopback_lane3': 'N/A',
                'host_input_loopback_lane4': 'N/A',
                'host_input_loopback_lane5': 'N/A',
                'host_input_loopback_lane6': 'N/A',
                'host_input_loopback_lane7': 'N/A',
                'host_input_loopback_lane8': 'N/A'
            }
        )
    ])
    def test_get_transceiver_loopback(self, mock_response, expected):
        self.api.get_loopback_capability = MagicMock()
        self.api.get_loopback_capability.return_value = mock_response[0]
        self.api.get_media_output_loopback = MagicMock()
        self.api.get_media_output_loopback.return_value = mock_response[1]
        self.api.get_media_input_loopback = MagicMock()
        self.api.get_media_input_loopback.return_value = mock_response[2]
        self.api.get_host_output_loopback = MagicMock()
        self.api.get_host_output_loopback.return_value = mock_response[3]
        self.api.get_host_input_loopback = MagicMock()
        self.api.get_host_input_loopback.return_value = mock_response[4]
        result = self.api.get_transceiver_loopback()
        assert result == expected

    def generate_vdm_real_value_expected_dict(base_dict):
        default_dict = dict()
        for _, db_prefix_key_map in CMIS_VDM_KEY_TO_DB_PREFIX_KEY_MAP.items():
                default_dict.update({f'{db_prefix_key_map}{i}': 'N/A' for i in range(1, 9)})

        default_dict.update(base_dict)
        return default_dict
    @pytest.mark.parametrize(
        "vdm_raw_dict, expected_result",
        [
            # Test case 1: VDM descriptor partially advertised
            (
                {
                    'Laser Temperature [C]' : {
                        1: [10.0, None, None, None, None, None, None, None, None],
                        2: [20.0, None, None, None, None, None, None, None, None],
                        3: [30.0, None, None, None, None, None, None, None, None],
                        4: [40.0, None, None, None, None, None, None, None, None],
                        5: [50.0, None, None, None, None, None, None, None, None],
                        6: [60.0, None, None, None, None, None, None, None, None],
                        7: [70.0, None, None, None, None, None, None, None, None],
                        8: [80.0, None, None, None, None, None, None, None, None]},
                    'eSNR Media Input [dB]' : {1: [22.94921875, None, None, None, None, None, None, None, None]}
                },
                generate_vdm_real_value_expected_dict(
                    {
                        'laser_temperature_media1': 10.0,
                        'laser_temperature_media2': 20.0,
                        'laser_temperature_media3': 30.0,
                        'laser_temperature_media4': 40.0,
                        'laser_temperature_media5': 50.0,
                        'laser_temperature_media6': 60.0,
                        'laser_temperature_media7': 70.0,
                        'laser_temperature_media8': 80.0,
                        'esnr_media_input1' : 22.94921875,
                    }
                )
            ),
        ]
    )
    def test_get_transceiver_vdm_real_value(self, vdm_raw_dict, expected_result):
        self.api.vdm = MagicMock()
        self.api.vdm.VDM_REAL_VALUE = MagicMock()
        self.api.get_vdm = MagicMock(return_value=vdm_raw_dict)

        result = self.api.get_transceiver_vdm_real_value()
        assert result == expected_result

    @pytest.mark.parametrize(
        "vdm_raw_dict, expected_basic",
        [
            # Test case 1: Only basic observables (IDs 1-8, 15-16, 23-24)
            (
                {
                    'Laser Temperature [C]': {
                        1: [10.0, None, None, None, None, None, None, None, None],
                        2: [20.0, None, None, None, None, None, None, None, None]},
                    'Pre-FEC BER Current Value Media Input': {1: [0.001, None, None, None, None, None, None, None, None]},
                    'eSNR Media Input [dB]': {1: [22.5, None, None, None, None, None, None, None, None]},
                    'Pre-FEC BER Average Media Input': {1: [0.002, 0.0125, 0, 0.01, 0, False, False, False, False]}  # Statistic - should be filtered out
                },
                {
                    'laser_temperature_media1': 10.0,
                    'laser_temperature_media2': 20.0,
                    'prefec_ber_curr_media_input1': 0.001,
                    'esnr_media_input1': 22.5,
                    # Note: Pre-FEC BER Average should NOT be included (it's statistic)
                }
            ),
        ]
    )
    def test_get_transceiver_vdm_real_value_basic(self, vdm_raw_dict, expected_basic):
        self.api.vdm = MagicMock()
        self.api.get_vdm = MagicMock(return_value=vdm_raw_dict)

        result = self.api.get_transceiver_vdm_real_value_basic()
        # Check that all expected basic keys are present
        for key, value in expected_basic.items():
            assert key in result
            assert result[key] == value
        # Check that no statistic keys (like prefec_ber_avg, prefec_ber_min, prefec_ber_max) are present
        assert 'prefec_ber_avg_media_input1' not in result
        assert 'prefec_ber_min_media_input1' not in result
        assert 'prefec_ber_max_media_input1' not in result

    @pytest.mark.parametrize(
        "vdm_raw_dict, expected_statistic",
        [
            # Test case 1: Only statistic observables (IDs 9-14, 17-22)
            (
                {
                    'Laser Temperature [C]': {1: [10.0, None, None, None, None, None, None, None, None]},  # Basic - should be filtered out
                    'Pre-FEC BER Average Media Input': {1: [0.002, 0.015, 0.001, 0.01, 0.005, False, False, False, False]},
                    'Pre-FEC BER Minimum Media Input': {1: [0.001, 0.012, 0, 0.008, 0.003, False, False, False, False]},
                    'Pre-FEC BER Maximum Media Input': {1: [0.003, 0.018, 0.002, 0.012, 0.007, False, False, False, False]},
                },
                {
                    'prefec_ber_avg_media_input1': 0.002,
                    'prefec_ber_min_media_input1': 0.001,
                    'prefec_ber_max_media_input1': 0.003,
                    # Note: Laser Temperature should NOT be included (it's basic)
                }
            ),
        ]
    )
    def test_get_transceiver_vdm_real_value_statistic(self, vdm_raw_dict, expected_statistic):
        self.api.vdm = MagicMock()
        self.api.get_vdm = MagicMock(return_value=vdm_raw_dict)

        result = self.api.get_transceiver_vdm_real_value_statistic()
        # Check that all expected statistic keys are present
        for key, value in expected_statistic.items():
            assert key in result
            assert result[key] == value
        # Check that no basic keys (like laser_temperature) are present
        assert 'laser_temperature_media1' not in result
        assert 'esnr_media_input1' not in result

    @pytest.mark.parametrize("vdm_return, expected", [
        (True, True),
        (False, False),
    ])
    def test_is_vdm_statistic_supported(self, vdm_return, expected):
        self.api.vdm = MagicMock()
        self.api.vdm.is_vdm_statistic_supported = MagicMock(return_value=vdm_return)
        
        result = self.api.is_vdm_statistic_supported()
        assert result == expected

    def test_is_vdm_statistic_supported_vdm_none(self):
        self.api.vdm = None
        result = self.api.is_vdm_statistic_supported()
        assert result == False

    def generate_vdm_thrsholds_expected_dict(base_dict):
        default_dict = dict()
        for _, db_prefix_key_map in CMIS_VDM_KEY_TO_DB_PREFIX_KEY_MAP.items():
                for _, thrshold_type_str in THRESHOLD_TYPE_STR_MAP.items():
                    default_dict.update({f'{db_prefix_key_map}_{thrshold_type_str}{i}': 'N/A' for i in range(1, 9)})

        default_dict.update(base_dict)
        return default_dict

    @pytest.mark.parametrize(
        "vdm_raw_dict, expected_result",
        [
            # Test case 1: VDM descriptor partially advertised
            (
                    { #Laser temperature media 1 is halarm
                    'Laser Temperature [C]': {
                        1: [None, 90.0, -5.0, 85.0, 0.0, None, None, None, None],
                        2: [None, 90.0, -5.0, 85.0, 0.0, None, None, None, None],
                        3: [None, 90.0, -5.0, 85.0, 0.0, None, None, None, None],
                        4: [None, 90.0, -5.0, 85.0, 0.0, None, None, None, None],
                        5: [None, 90.0, -5.0, 85.0, 0.0, None, None, None, None],
                        6: [None, 90.0, -5.0, 85.0, 0.0, None, None, None, None],
                        7: [None, 90.0, -5.0, 85.0, 0.0, None, None, None, None],
                        8: [None, 90.0, -5.0, 85.0, 0.0, None, None, None, None],
                    },
                },
                generate_vdm_thrsholds_expected_dict(
                    {
                        **{f'laser_temperature_media_{alarm_type}{lane}': value for lane in range(1, 9) for alarm_type, value in zip(['halarm', 'hwarn', 'lwarn', 'lalarm'], [90.0, 85.0, 0.0, -5.0])}
                    }
                )
            ),
        ]
    )
    def test_get_transceiver_vdm_thresholds(self, vdm_raw_dict, expected_result):
        self.api.vdm = MagicMock()
        self.api.vdm.VDM_THRESHOLD = MagicMock()
        self.api.get_vdm = MagicMock(return_value=vdm_raw_dict)

        result = self.api.get_transceiver_vdm_thresholds()
        assert result == expected_result

    def generate_vdm_flags_expected_dict(base_dict):
        default_dict = dict()
        for _, db_prefix_key_map in CMIS_VDM_KEY_TO_DB_PREFIX_KEY_MAP.items():
                for _, flag_type_str in FLAG_TYPE_STR_MAP.items():
                    default_dict.update({f'{db_prefix_key_map}_{flag_type_str}{i}': 'N/A' for i in range(1, 9) for flag_type in ['halarm', 'hwarn', 'lwarn', 'lalarm']})

        default_dict.update(base_dict)
        return default_dict
    @pytest.mark.parametrize(
        "vdm_raw_dict, expected_result",
        [
            # Test case 1: VDM descriptor partially advertised
            (
                    { #Laser temperature media 1 is halarm
                    'Laser Temperature [C]': {
                        1: [None, None, None, None, None, True, False, False, False],
                        2: [None, None, None, None, None, False, False, False, False],
                        3: [None, None, None, None, None, False, False, False, False],
                        4: [None, None, None, None, None, False, False, False, False],
                        5: [None, None, None, None, None, False, False, False, False],
                        6: [None, None, None, None, None, False, False, False, False],
                        7: [None, None, None, None, None, False, False, False, False],
                        8: [None, None, None, None, None, False, False, False, False],
                    },
                },
                generate_vdm_flags_expected_dict(
                    {
                        **{f'laser_temperature_media_{alarm_type}{lane}': False for lane in range(1, 9) for alarm_type in ['halarm', 'hwarn', 'lwarn', 'lalarm']},
                        'laser_temperature_media_halarm1': True
                    }
                )
            ),
        ]
    )
    def test_get_transceiver_vdm_flags(self, vdm_raw_dict, expected_result):
        self.api.vdm = MagicMock()
        self.api.vdm.VDM_FLAG = MagicMock()
        self.api.get_vdm = MagicMock(return_value=vdm_raw_dict)

        result = self.api.get_transceiver_vdm_flags()
        assert result == expected_result

    def test_cable_len(self):
        cable_len_field = self.mem_map.get_field(consts.LENGTH_ASSEMBLY_FIELD)
        data = bytearray([0xFF])
        dep = {consts.LEN_MULT_FIELD: 0b11}
        decoded = cable_len_field.decode(data, **dep)
        assert decoded == 6300

    def test_set_datapath_init(self):
        self.api.xcvr_eeprom.write = MagicMock()
        self.api.xcvr_eeprom.read = MagicMock()

        self.api.xcvr_eeprom.read.side_effect = [0x3, 0x00]
        self.api.set_datapath_init(0xff)
        kall = self.api.xcvr_eeprom.write.call_args
        assert kall is not None
        assert kall[0] == (consts.DATAPATH_DEINIT_FIELD, 0xff)

        self.api.xcvr_eeprom.read.side_effect = [0x4, 0x00]
        self.api.set_datapath_init(0xff)
        kall = self.api.xcvr_eeprom.write.call_args
        assert kall is not None
        assert kall[0] == (consts.DATAPATH_DEINIT_FIELD, 0x00)

    def test_set_datapath_deinit(self):
        self.api.xcvr_eeprom.write = MagicMock()
        self.api.xcvr_eeprom.read = MagicMock()

        self.api.xcvr_eeprom.read.side_effect = [0x3, 0x00]
        self.api.set_datapath_deinit(0xff)
        kall = self.api.xcvr_eeprom.write.call_args
        assert kall is not None
        assert kall[0] == (consts.DATAPATH_DEINIT_FIELD, 0x00)

        self.api.xcvr_eeprom.read.side_effect = [0x4, 0x00]
        self.api.set_datapath_deinit(0xff)
        kall = self.api.xcvr_eeprom.write.call_args
        assert kall is not None
        assert kall[0] == (consts.DATAPATH_DEINIT_FIELD, 0xff)

    @pytest.mark.parametrize("mock_response, expected", [
        (None, None),
        (0x00, [False for _ in range(8)]),
        (0xff, [True for _ in range(8)]),
        (0x0f, [True, True, True, True, False, False, False, False]),
    ])
    def test_get_datapath_deinit(self, mock_response, expected):
        self.api.xcvr_eeprom = MagicMock()
        self.api.xcvr_eeprom.read.return_value = mock_response

        assert self.api.get_datapath_deinit() == expected

    def test_get_application_advertisement(self):
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.read.side_effect = [
            {
                consts.HOST_ELECTRICAL_INTERFACE + "_1": "400GAUI-8 C2M (Annex 120E)",
                consts.MODULE_MEDIA_INTERFACE_SM + "_1": "400GBASE-DR4 (Cl 124)",
                consts.MEDIA_LANE_COUNT + "_1": 4,
                consts.HOST_LANE_COUNT + "_1": 8,
                consts.HOST_LANE_ASSIGNMENT_OPTION + "_1": 0x01,
                consts.MEDIA_LANE_ASSIGNMENT_OPTION + "_1": 0x02
            },
            Sff8024.MODULE_MEDIA_TYPE[2]
        ]
        result = self.api.get_application_advertisement()

        assert len(result) == 1
        assert result[1]['host_electrical_interface_id'] == '400GAUI-8 C2M (Annex 120E)'
        assert result[1]['module_media_interface_id'] == '400GBASE-DR4 (Cl 124)'
        assert result[1]['host_lane_count'] == 8
        assert result[1]['media_lane_count'] == 4
        assert result[1]['host_lane_assignment_options'] == 0x01
        assert result[1]['media_lane_assignment_options'] == 0x02

    # 0x4f is a non-LPO host interface, so it exercises media-based classification.
    @pytest.mark.parametrize("host_interface", [0x22, 0x4f])
    def test_get_application_advertisement_400g_fr4_lpo(self, host_interface):
        eeprom = bytearray(3 * CMIS_EEPROM_PAGE_SIZE)
        eeprom[85] = 0x02  # Single-mode fiber
        eeprom[86:90] = bytes([host_interface, 0x93, 0x44, 0x11])
        eeprom[CmisPage.linear_offset(0x01, 0, 176)] = 0x11
        writer = MagicMock()
        api = CmisApi(XcvrEeprom(
            lambda offset, size: eeprom[offset:offset + size],
            writer,
            CmisMemMap(CmisCodes),
        ))

        assert api.get_application_advertisement() == {
            1: {
                'host_electrical_interface_id': Sff8024.HOST_ELECTRICAL_INTERFACE[host_interface],
                'module_media_interface_id': '400G-FR4-LPO',
                'media_lane_count': 4,
                'host_lane_count': 4,
                'host_lane_assignment_options': 0x11,
                'media_lane_assignment_options': 0x11,
            },
        }
        assert api.is_lpo()
        writer.assert_not_called()

    def test_get_application_advertisement_apps_with_missing_data(self):
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.read.side_effect = [
            {
                consts.HOST_ELECTRICAL_INTERFACE + "_1": "400GAUI-8 C2M (Annex 120E)",
                consts.HOST_ELECTRICAL_INTERFACE + "_2": None,
                consts.HOST_ELECTRICAL_INTERFACE + "_3": "200GAUI-8 C2M (Annex 120C)",
                consts.HOST_ELECTRICAL_INTERFACE + "_4": "40GBASE-CR4 (Clause 85)",
                consts.HOST_ELECTRICAL_INTERFACE + "_5": "50GBASE-CR (Clause 126)",
                consts.HOST_ELECTRICAL_INTERFACE + "_6": "200GBASE-CR4 (Clause 136)",
                consts.HOST_ELECTRICAL_INTERFACE + "_7": "200GAUI-2-S C2M (Annex 120G)",
                consts.HOST_ELECTRICAL_INTERFACE + "_8": "800G S C2M (placeholder)",

                consts.MODULE_MEDIA_INTERFACE_SM + "_1": "400GBASE-DR4 (Cl 124)",
                consts.MODULE_MEDIA_INTERFACE_SM + "_2": "25GBASE-LR (Cl 114)",
                consts.MODULE_MEDIA_INTERFACE_SM + "_3": "40GBASE-LR4 (Cl 87)",
                consts.MODULE_MEDIA_INTERFACE_SM + "_4": None,
                consts.MODULE_MEDIA_INTERFACE_SM + "_5": "10GBASE-LR (Cl 52)",
                consts.MODULE_MEDIA_INTERFACE_SM + "_6": "50GBASE-FR (Cl 139)",
                consts.MODULE_MEDIA_INTERFACE_SM + "_7": "100GBASE-DR (Cl 140)",
                consts.MODULE_MEDIA_INTERFACE_SM + "_8": "800GBASE-DR8 (placeholder)",

                consts.MEDIA_LANE_COUNT + "_1": 4,
                consts.MEDIA_LANE_COUNT + "_2": 4,
                consts.MEDIA_LANE_COUNT + "_3": 4,
                consts.MEDIA_LANE_COUNT + "_4": 4,
                consts.MEDIA_LANE_COUNT + "_5": None,
                consts.MEDIA_LANE_COUNT + "_6": 4,
                consts.MEDIA_LANE_COUNT + "_7": 4,
                consts.MEDIA_LANE_COUNT + "_8": 4,

                consts.HOST_LANE_COUNT + "_1": 8,
                consts.HOST_LANE_COUNT + "_2": 8,
                consts.HOST_LANE_COUNT + "_3": 8,
                consts.HOST_LANE_COUNT + "_4": 8,
                consts.HOST_LANE_COUNT + "_5": 8,
                consts.HOST_LANE_COUNT + "_6": 8,
                consts.HOST_LANE_COUNT + "_7": 8,
                consts.HOST_LANE_COUNT + "_8": None,

                consts.HOST_LANE_ASSIGNMENT_OPTION + "_1": 0x01,
                consts.HOST_LANE_ASSIGNMENT_OPTION + "_2": 0x01,
                consts.HOST_LANE_ASSIGNMENT_OPTION + "_3": 0x01,
                consts.HOST_LANE_ASSIGNMENT_OPTION + "_4": 0x01,
                consts.HOST_LANE_ASSIGNMENT_OPTION + "_5": 0x01,
                consts.HOST_LANE_ASSIGNMENT_OPTION + "_6": 0x01,
                consts.HOST_LANE_ASSIGNMENT_OPTION + "_7": None,
                consts.HOST_LANE_ASSIGNMENT_OPTION + "_8": 0x01,

                consts.MEDIA_LANE_ASSIGNMENT_OPTION + "_1": 0x02,
                consts.MEDIA_LANE_ASSIGNMENT_OPTION + "_2": 0x02,
                consts.MEDIA_LANE_ASSIGNMENT_OPTION + "_3": 0x02,
                consts.MEDIA_LANE_ASSIGNMENT_OPTION + "_4": 0x02,
                consts.MEDIA_LANE_ASSIGNMENT_OPTION + "_5": 0x02,
                consts.MEDIA_LANE_ASSIGNMENT_OPTION + "_6": 0x02,
                consts.MEDIA_LANE_ASSIGNMENT_OPTION + "_7": 0x02,
                consts.MEDIA_LANE_ASSIGNMENT_OPTION + "_8": 0x02
            },
            Sff8024.MODULE_MEDIA_TYPE[2],
            None,
            Sff8024.MODULE_MEDIA_TYPE[2],
            Sff8024.MODULE_MEDIA_TYPE[2],
            Sff8024.MODULE_MEDIA_TYPE[2],
            Sff8024.MODULE_MEDIA_TYPE[2],
            Sff8024.MODULE_MEDIA_TYPE[2],
            Sff8024.MODULE_MEDIA_TYPE[2]
        ]
        result = self.api.get_application_advertisement()

        assert len(result) == 3

        assert result[1]['host_electrical_interface_id'] == '400GAUI-8 C2M (Annex 120E)'
        assert result[1]['module_media_interface_id'] == '400GBASE-DR4 (Cl 124)'
        assert result[1]['host_lane_count'] == 8
        assert result[1]['media_lane_count'] == 4
        assert result[1]['host_lane_assignment_options'] == 0x01
        assert result[1]['media_lane_assignment_options'] == 0x02

        assert result[6]['host_electrical_interface_id'] == '200GBASE-CR4 (Clause 136)'
        assert result[6]['module_media_interface_id'] == '50GBASE-FR (Cl 139)'
        assert result[6]['host_lane_count'] == 8
        assert result[6]['media_lane_count'] == 4
        assert result[6]['host_lane_assignment_options'] == 0x01
        assert result[6]['media_lane_assignment_options'] == 0x02

    def test_get_application_advertisement_non_support(self):
        self.api.xcvr_eeprom.read = MagicMock(return_value = None)
        self.api.is_flat_memory = MagicMock(return_value = False)
        result = self.api.get_application_advertisement()
        assert result == {}

    def test_get_application(self):
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.read.return_value = 0x20

        self.api.is_flat_memory = MagicMock()
        self.api.is_flat_memory.return_value = False
        appl = self.api.get_application(0)
        assert appl == 2

        appl = self.api.get_application(2)
        assert appl == 2

        appl = self.api.get_application(self.api.NUM_CHANNELS)
        assert appl == 0

        self.api.is_flat_memory.return_value = True
        appl = self.api.get_application(0)
        assert appl == 0

        appl = self.api.get_application(2)
        assert appl == 0

        appl = self.api.get_application(self.api.NUM_CHANNELS)
        assert appl == 0

    def test_set_application(self):
        self.api.xcvr_eeprom.write = MagicMock()

        self.api.xcvr_eeprom.write.call_count = 0
        self.api.set_application(0x00, 1, 0)
        assert self.api.xcvr_eeprom.write.call_count == 0

        self.api.xcvr_eeprom.write.call_count = 0
        self.api.set_application(0x01, 1, 1)
        assert self.api.xcvr_eeprom.write.call_count == 1

        self.api.xcvr_eeprom.write.call_count = 0
        self.api.set_application(0x0f, 1, 1)
        assert self.api.xcvr_eeprom.write.call_count == 4

        self.api.xcvr_eeprom.write.call_count = 0
        self.api.set_application(0xff, 1, 1)
        assert self.api.xcvr_eeprom.write.call_count == 8

        self.api.xcvr_eeprom.write.call_count = 0
        self.api.set_application(0x7fffffff, 1, 1)
        assert self.api.xcvr_eeprom.write.call_count == self.api.NUM_CHANNELS

    @pytest.mark.parametrize("datapath_state,config_state", [
        ( {
            'DP1State': 'DataPathDeactivated',
            'DP2State': 'DataPathDeactivated',
            'DP3State': 'DataPathDeactivated',
            'DP4State': 'DataPathDeactivated',
            'DP5State': 'DataPathDeactivated',
            'DP6State': 'DataPathDeactivated',
            'DP7State': 'DataPathDeactivated',
            'DP8State': 'DataPathDeactivated',
          },
          {
            'ConfigStatusLane1': 'ConfigSuccess',
            'ConfigStatusLane2': 'ConfigSuccess',
            'ConfigStatusLane3': 'ConfigSuccess',
            'ConfigStatusLane4': 'ConfigSuccess',
            'ConfigStatusLane5': 'ConfigSuccess',
            'ConfigStatusLane6': 'ConfigSuccess',
            'ConfigStatusLane7': 'ConfigSuccess',
            'ConfigStatusLane8': 'ConfigSuccess' 
          } )
    ])
    def test_decommission_all_datapaths(self, datapath_state, config_state):
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.write = MagicMock()
        self.api.set_datapath_deinit = MagicMock(return_value = True)

        self.api.get_datapath_state = MagicMock()
        self.api.get_datapath_state.return_value = datapath_state
        self.api.get_config_datapath_hostlane_status = MagicMock()
        self.api.get_config_datapath_hostlane_status.return_value = config_state
        assert True == self.api.decommission_all_datapaths()

    def test_set_module_si_eq_pre_settings(self):
        optics_si_dict = { "OutputEqPreCursorTargetRx":{
                             "OutputEqPreCursorTargetRx1":2, "OutputEqPreCursorTargetRx2":2, "OutputEqPreCursorTargetRx3":2, "OutputEqPreCursorTargetRx4":2,
                             "OutputEqPreCursorTargetRx5":2, "OutputEqPreCursorTargetRx6":2, "OutputEqPreCursorTargetRx7":2, "OutputEqPreCursorTargetRx8":2 }
                         }
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.write = MagicMock()
        mock_resp = [0x1, 0x7]
        self.api.xcvr_eeprom.read.side_effect = mock_resp
        self.api.stage_custom_si_settings(0x01, optics_si_dict)
        assert self.api.xcvr_eeprom.write.call_count == 1

    def test_set_module_si_eq_en_settings(self):
        optics_si_dict = { "AdaptiveInputEqEnableTx":{
                             "AdaptiveInputEqEnableTx1": 2, "AdaptiveInputEqEnableTx2": 2, "AdaptiveInputEqEnableTx3": 2, "AdaptiveInputEqEnableTx4": 2,
                             "AdaptiveInputEqEnableTx5": 2, "AdaptiveInputEqEnableTx6": 2, "AdaptiveInputEqEnableTx7": 2, "AdaptiveInputEqEnableTx8": 2,}
                         }
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.write = MagicMock()
        mock_resp = [0x1, 0x3]
        self.api.xcvr_eeprom.read.side_effect = mock_resp
        self.api.stage_custom_si_settings(0xff, optics_si_dict)
        assert self.api.xcvr_eeprom.write.call_count == 8

    def test_set_module_si_eq_recall_settings(self):
        optics_si_dict = { "AdaptiveInputEqRecalledTx":{
                             "AdaptiveInputEqRecalledTx1":1, "AdaptiveInputEqRecalledTx2":1, "AdaptiveInputEqRecalledTx3":1, "AdaptiveInputEqRecalledTx4":1,
                             "AdaptiveInputEqRecalledTx5":1, "AdaptiveInputEqRecalledTx6":1, "AdaptiveInputEqRecalledTx7":1, "AdaptiveInputEqRecalledTx8":1 }
                         }
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.write = MagicMock()
        mock_resp = [0x1]
        self.api.xcvr_eeprom.read.side_effect = mock_resp
        self.api.stage_custom_si_settings(0x0f, optics_si_dict)
        assert self.api.xcvr_eeprom.write.call_count == 4

    def test_set_module_si_eq_post_settings(self):
        optics_si_dict = { "OutputEqPostCursorTargetRx":{
                             "OutputEqPostCursorTargetRx1":2, "OutputEqPostCursorTargetRx2":2, "OutputEqPostCursorTargetRx3":2, "OutputEqPostCursorTargetRx4":2,
                             "OutputEqPostCursorTargetRx5":2, "OutputEqPostCursorTargetRx6":2, "OutputEqPostCursorTargetRx7":2, "OutputEqPostCursorTargetRx8":2 }
                         }
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.write = MagicMock()
        mock_resp = [0x1, 0x7]
        self.api.xcvr_eeprom.read.side_effect = mock_resp
        self.api.stage_custom_si_settings(0x01, optics_si_dict)
        assert self.api.xcvr_eeprom.write.call_count == 1

    def test_set_module_si_fixed_en_settings(self):
        optics_si_dict = { "FixedInputEqTargetTx":{
                             "FixedInputEqTargetTx1":1, "FixedInputEqTargetTx2":1, "FixedInputEqTargetTx3":1, "FixedInputEqTargetTx4":1,
                             "FixedInputEqTargetTx5":1, "FixedInputEqTargetTx6":1, "FixedInputEqTargetTx7":1, "FixedInputEqTargetTx8":1 }
                         }
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.write = MagicMock()
        mock_resp = [0x1, 0x1]
        self.api.xcvr_eeprom.read.side_effect = mock_resp
        self.api.stage_custom_si_settings(0xff, optics_si_dict)
        assert self.api.xcvr_eeprom.write.call_count == 8

    def test_set_module_cdr_enable_tx_settings(self):
        optics_si_dict = { "CDREnableTx":{
                              "CDREnableTx1":1, "CDREnableTx2":1, "CDREnableTx3":1, "CDREnableTx4":1,
                              "CDREnableTx5":0, "CDREnableTx6":0, "CDREnableTx7":0, "CDREnableTx8":0 }
                        }
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.write = MagicMock()
        mock_resp = [0x1]
        self.api.xcvr_eeprom.read.side_effect = mock_resp
        self.api.stage_custom_si_settings(0x0f, optics_si_dict)
        assert self.api.xcvr_eeprom.write.call_count == 4

    def test_set_module_cdr_enable_rx_settings(self):
        optics_si_dict = { "CDREnableRx":{
                              "CDREnableRx1":1, "CDREnableRx2":1, "CDREnableRx3":1, "CDREnableRx4":1,
                              "CDREnableRx5":0, "CDREnableRx6":0, "CDREnableRx7":0, "CDREnableRx8":0 }
                        }
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.write = MagicMock()
        mock_resp = [0x1]
        self.api.xcvr_eeprom.read.side_effect = mock_resp
        self.api.stage_custom_si_settings(0xff, optics_si_dict)
        assert self.api.xcvr_eeprom.write.call_count == 8

    def test_set_module_OutputAmplitudeTargetRx_settings(self):
        optics_si_dict = { "OutputAmplitudeTargetRx":{
                             "OutputAmplitudeTargetRx1":1, "OutputAmplitudeTargetRx2":1, "OutputAmplitudeTargetRx3":1, "OutputAmplitudeTargetRx4":1,
                             "OutputAmplitudeTargetRx5":1, "OutputAmplitudeTargetRx6":1, "OutputAmplitudeTargetRx7":1, "OutputAmplitudeTargetRx8":1 }
                         }
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.write = MagicMock()
        mock_resp = [0x1, 0x7]
        self.api.xcvr_eeprom.read.side_effect = mock_resp
        self.api.stage_custom_si_settings(0x0f, optics_si_dict)
        assert self.api.xcvr_eeprom.write.call_count == 4

    def test_get_error_description(self):
        with patch.object(self.api, 'is_flat_memory') as mock_method:
            mock_method.return_value = False
            self.api.get_module_state = MagicMock()
            self.api.get_module_state.return_value = 'ModuleReady'
            self.api.get_datapath_state = MagicMock()
            self.api.get_datapath_state.return_value = {
                'DP1State': 'DataPathActivated',
                'DP2State': 'DataPathActivated',
                'DP3State': 'DataPathActivated',
                'DP4State': 'DataPathActivated',
                'DP5State': 'DataPathActivated',
                'DP6State': 'DataPathActivated',
                'DP7State': 'DataPathActivated',
                'DP8State': 'DataPathActivated'
            }
            self.api.get_config_datapath_hostlane_status = MagicMock()
            self.api.get_config_datapath_hostlane_status.return_value = {
                'ConfigStatusLane1': 'ConfigSuccess',
                'ConfigStatusLane2': 'ConfigSuccess',
                'ConfigStatusLane3': 'ConfigSuccess',
                'ConfigStatusLane4': 'ConfigSuccess',
                'ConfigStatusLane5': 'ConfigSuccess',
                'ConfigStatusLane6': 'ConfigSuccess',
                'ConfigStatusLane7': 'ConfigSuccess',
                'ConfigStatusLane8': 'ConfigSuccess'
            }
            self.api.xcvr_eeprom.read = MagicMock()
            self.api.xcvr_eeprom.read.return_value = 0x10

            result = self.api.get_error_description()
            assert result is 'OK'
            
            self.api.get_config_datapath_hostlane_status.return_value = {
                'ConfigStatusLane1': 'ConfigRejected',
                'ConfigStatusLane2': 'ConfigRejected',
                'ConfigStatusLane3': 'ConfigRejected',
                'ConfigStatusLane4': 'ConfigRejected',
                'ConfigStatusLane5': 'ConfigRejected',
                'ConfigStatusLane6': 'ConfigRejected',
                'ConfigStatusLane7': 'ConfigRejected',
                'ConfigStatusLane8': 'ConfigRejected'
            }
            result = self.api.get_error_description()
            assert result is 'ConfigRejected'
            
            self.api.get_datapath_state.return_value = {
                'DP1State': 'DataPathDeactivated',
                'DP2State': 'DataPathActivated',
                'DP3State': 'DataPathActivated',
                'DP4State': 'DataPathActivated',
                'DP5State': 'DataPathActivated',
                'DP6State': 'DataPathActivated',
                'DP7State': 'DataPathActivated',
                'DP8State': 'DataPathActivated'
            }
            result = self.api.get_error_description()
            assert result is 'DataPathDeactivated'

    def test_random_read_fail(self):
        def mock_read_raw(offset, size):
            i = random.randint(0, 1)
            return None if i == 0 else b'0' * size

        self.api.xcvr_eeprom.read = self.old_read_func
        self.api.xcvr_eeprom.reader = mock_read_raw

        run_num = 5
        while run_num > 0:
            try:
                self.api.get_transceiver_dom_real_value()
                self.api.get_transceiver_info()
                self.api.get_transceiver_threshold_info()
                self.api.get_transceiver_status()
            except:
                assert 0, traceback.format_exc()
            run_num -= 1

    @staticmethod
    def _fresh_api():
        # A fresh api over a fresh eeprom: earlier tests leave instance-level
        # mocks and exhausted side_effect iterators behind on the shared
        # class fixture.
        return CmisApi(XcvrEeprom(MagicMock(return_value=None), MagicMock(),
                                  CmisMemMap(CmisCodes)))
    def test_get_transceiver_info_after_power_up_not_implemented_by_default(self):
        with patch.object(self.api.xcvr_eeprom, 'read') as mock_read:
            with pytest.raises(NotImplementedError):
                self.api.get_transceiver_info_after_power_up()
            mock_read.assert_not_called()

    def test_get_transceiver_info_firmware_versions(self):
        self.api.is_cdb_supported = MagicMock()
        self.api.is_cdb_supported.return_value = True
        self.api.get_module_fw_info = MagicMock()
        self.api.get_module_fw_info.return_value = None
        expected_result = {"active_firmware" : "N/A", "inactive_firmware" : "N/A"}
        result = self.api.get_transceiver_info_firmware_versions()
        assert result == expected_result

        self.api.get_module_fw_info = MagicMock()
        self.api.get_module_fw_info.side_effect = {'result': TypeError}
        result = self.api.get_transceiver_info_firmware_versions()
        assert result == expected_result

        expected_result = {"active_firmware" : "2.0.0", "inactive_firmware" : "1.0.0"}
        self.api.get_module_fw_info.side_effect = [{'result': ( '', '', '', '', '', '', '', '','2.0.0', '1.0.0')}]
        result = self.api.get_transceiver_info_firmware_versions()
        assert result == expected_result

        # Fall back to lower memory registers when CDB is not supported
        self.api.is_cdb_supported.return_value = False
        self.api.get_module_active_firmware = MagicMock()
        self.api.get_module_active_firmware.return_value = "2.0"
        self.api.get_module_inactive_firmware = MagicMock()
        self.api.get_module_inactive_firmware.return_value = "1.0"
        expected_result = {"active_firmware" : "2.0", "inactive_firmware" : "1.0"}
        result = self.api.get_transceiver_info_firmware_versions()
        assert result == expected_result

    def test_get_transceiver_info_firmware_versions(self):
        api = self._fresh_api()

        # CDB success: versions come from the result tuple.
        with patch.object(api, 'is_cdb_supported', return_value=True), \
             patch.object(CmisCdbFw, 'get_module_fw_info',
                          return_value={'status': True, 'info': '',
                                        'result': ('', '', '', '', '', '', '', '', '2.0.0', '1.0.0')}):
            assert api.get_transceiver_info_firmware_versions() == \
                {"active_firmware": "2.0.0", "inactive_firmware": "1.0.0"}

        # CDB not advertised: CDB is never issued, fall back to the lower memory registers.
        with patch.object(api, 'is_cdb_supported', return_value=False), \
             patch.object(CmisCdbFw, 'get_module_fw_info') as mock_cdb_fw_info, \
             patch.object(api, 'get_module_active_firmware', return_value='2.0'), \
             patch.object(api, 'get_module_inactive_firmware', return_value='1.0'):
            assert api.get_transceiver_info_firmware_versions() == \
                {"active_firmware": "2.0", "inactive_firmware": "1.0"}
            mock_cdb_fw_info.assert_not_called()

    def test_get_transceiver_info_firmware_versions_lower_memory_fallback(self):
        api = self._fresh_api()
        cdb_failed = {'status': False, 'info': 'Failed to get firmware info', 'result': 0}

        with patch.object(api, 'is_cdb_supported', return_value=True), \
             patch.object(CmisCdbFw, 'get_module_fw_info', return_value=dict(cdb_failed)):
            # CDB command failed: versions fall back to the lower memory registers
            with patch.object(api, 'get_module_active_firmware', return_value='2.2'), \
                 patch.object(api, 'get_module_inactive_firmware', return_value='2.1'):
                assert api.get_transceiver_info_firmware_versions() == \
                    {"active_firmware": "2.2", "inactive_firmware": "2.1"}

            # Whatever the module reports is rendered as-is; the api does not
            # impose a version grammar (all-zero or alphanumeric may be valid)
            with patch.object(api, 'get_module_active_firmware', return_value='0.0'), \
                 patch.object(api, 'get_module_inactive_firmware', return_value='1.0b'):
                assert api.get_transceiver_info_firmware_versions() == \
                    {"active_firmware": "0.0", "inactive_firmware": "1.0b"}

    # is_cdb_supported() returns None (not False) when the CDB_SUPPORT read
    # itself fails, so both falsy values must take the fallback path.
    @pytest.mark.parametrize("cdb_supported", [False, None])
    def test_get_module_fw_info_cdb_not_advertised(self, cdb_supported):
        api = self._fresh_api()

        with patch.object(api, 'is_cdb_supported', return_value=cdb_supported), \
             patch.object(CmisCdbFw, 'get_module_fw_info') as mock_cdb_fw_info, \
             patch.object(api, 'get_module_active_firmware', return_value='2.2'), \
             patch.object(api, 'get_module_inactive_firmware', return_value='N/A'):
            fw_info = api.get_module_fw_info()
            # The CDB command is never issued when CDB is not advertised.
            mock_cdb_fw_info.assert_not_called()
        # Same 'status'/'info'/'result' the CDB layer reports for an absent
        # handler, so callers that distinguish result None (unsupported) from
        # result 0 (command failure) are unaffected.
        assert fw_info['status'] is False
        assert fw_info['result'] is None
        assert fw_info['info'] == 'CDB Not supported'
        assert fw_info['active_firmware'] == '2.2'
        assert fw_info['inactive_firmware'] == 'N/A'

    def test_get_module_fw_info_attaches_lower_memory_versions_on_failure(self):
        api = self._fresh_api()

        # CDB advertised but the command failed: 'status'/'info'/'result'
        # semantics unchanged (firmware upgrade flows poll this method and read
        # them); the versions are purely additive.
        cdb_failed = {'status': False, 'info': 'Failed to get firmware info', 'result': 0}
        with patch.object(api, 'is_cdb_supported', return_value=True), \
             patch.object(CmisCdbFw, 'get_module_fw_info', return_value=dict(cdb_failed)), \
             patch.object(api, 'get_module_active_firmware', return_value='2.2'), \
             patch.object(api, 'get_module_inactive_firmware', return_value='N/A'):
            fw_info = api.get_module_fw_info()
        assert fw_info['status'] is False
        assert fw_info['result'] == 0
        assert fw_info['info'] == 'Failed to get firmware info'
        assert fw_info['active_firmware'] == '2.2'
        assert fw_info['inactive_firmware'] == 'N/A'

        # On CDB success nothing is attached and lower memory is not consulted
        cdb_ok = {'status': True, 'info': '',
                  'result': ('', '', '', '', '', '', '', '', '3.2.0', '3.1.0')}
        with patch.object(api, 'is_cdb_supported', return_value=True), \
             patch.object(CmisCdbFw, 'get_module_fw_info', return_value=dict(cdb_ok)), \
             patch.object(api, 'get_module_active_firmware') as mock_active_fw:
            fw_info = api.get_module_fw_info()
        assert 'active_firmware' not in fw_info
        mock_active_fw.assert_not_called()

    def test_get_transceiver_info_firmware_versions_uses_attached_fallback(self):
        # The enriched failure dict from get_module_fw_info is consumed as-is,
        # with no second lower memory read.
        api = self._fresh_api()
        enriched = {'status': False, 'info': 'CDB Not supported', 'result': None,
                    'active_firmware': '7.3', 'inactive_firmware': 'N/A'}
        with patch.object(api, 'get_module_fw_info', return_value=enriched), \
             patch.object(api, 'get_module_active_firmware') as mock_active_fw:
            assert api.get_transceiver_info_firmware_versions() == \
                {"active_firmware": "7.3", "inactive_firmware": "N/A"}
            mock_active_fw.assert_not_called()

    @pytest.mark.parametrize("mock_flat_memory, mock_response, expected", [
        (False, True, True),
        (False, False, False),
        (False, None, None),
        (True, True, False),
    ])
    def test_get_tx_adaptive_eq_fail_flag_supported(self, mock_flat_memory, mock_response, expected):
        with patch.object(self.api, 'is_flat_memory', return_value=mock_flat_memory):
            self.api.xcvr_eeprom.read = MagicMock(return_value=mock_response)
            result = self.api.get_tx_adaptive_eq_fail_flag_supported()
            assert result == expected

    @pytest.mark.parametrize("mock_response, expected", [
        ([True, {'TxAdaptiveEqFailFlag1': 1, 'TxAdaptiveEqFailFlag2': 0}], [True, False]),
        ([False, {'TxAdaptiveEqFailFlag1': 1, 'TxAdaptiveEqFailFlag2': 0}], ['N/A' for _ in range(8)]),
        ([None, None], None),
        ([True, None], None)
    ])
    def test_get_tx_adaptive_eq_fail_flag(self, mock_response, expected):
        self.api.get_tx_adaptive_eq_fail_flag_supported = MagicMock()
        self.api.get_tx_adaptive_eq_fail_flag_supported.return_value = mock_response[0]
        self.api.xcvr_eeprom.read = MagicMock()
        self.api.xcvr_eeprom.read.return_value = mock_response[1]
        result = self.api.get_tx_adaptive_eq_fail_flag()
        assert result == expected

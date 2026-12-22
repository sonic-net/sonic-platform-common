# test_cdb.py
import pytest
import struct
from unittest.mock import MagicMock, patch
from sonic_platform_base.sonic_xcvr.mem_maps.public.cmis.cdb import (
    CdbMemMap, CDBCommand, CdbStatusQuery, CdbGetFirmwareInfo,
    CdbGetFirmwareMgmtFeatures, CdbStartFirmwareDownload,
    CdbAbortFirmwareDownload, CdbCompleteFirmwareDownload,
    CdbRunFirmwareDownload, CdbCommitFirmwareDownload,
    CdbWriteLplBlock, CdbWriteEplBlock, CdbEnterPassword
)
from sonic_platform_base.sonic_xcvr.fields import cdb_consts
from sonic_platform_base.sonic_xcvr.cdb.cdb import CdbCmdHandler
from sonic_platform_base.sonic_xcvr.mem_maps.public.cmis.pages.page import CmisPage


class MockCodes:
    """Mock codes class for testing"""
    CDB_QUERY_STATUS = MagicMock()
    CDB_WRITE_METHOD = MagicMock()
    CDB_READ_METHOD = MagicMock()


class TestCdbMemMap:
    """Test cases for CdbMemMap class"""
    
    def setup_method(self):
        self.codes = MockCodes()
        self.mem_map = CdbMemMap(self.codes)
    
    def test_init(self):
        """Test CdbMemMap initialization"""
        assert self.mem_map.codes == self.codes
        # Field groups are registered via page classes under their const names
        # rather than as snake_case Python attributes, so look them up via get_field().
        assert self.mem_map.get_field(cdb_consts.CDB1_QUERY_STATUS) is not None
        assert self.mem_map.get_field(cdb_consts.CDB1_CMD_STATUS_FIELD) is not None
        assert self.mem_map.get_field(cdb_consts.CDB_ADVER_FIELD) is not None
        assert self.mem_map.get_field(cdb_consts.CDB_MAX_PAGES_EPL) is not None
        assert self.mem_map.get_field(cdb_consts.CDB1_FIRMWARE_INFO) is not None
        assert self.mem_map.get_field(cdb_consts.CDB_FIRMWARE_MGMT_FEATURES) is not None
        assert hasattr(self.mem_map, 'cdb1_query_status_cmd')
        assert hasattr(self.mem_map, 'cdb1_firmware_info_cmd')
        assert hasattr(self.mem_map, 'cdb1_firmware_mgmt_features_cmd')
        assert hasattr(self.mem_map, 'cdb1_start_fw_download_cmd')
        assert hasattr(self.mem_map, 'cdb1_abort_fw_download_cmd')
        assert hasattr(self.mem_map, 'cdb1_complete_fw_download_cmd')
        assert hasattr(self.mem_map, 'cdb1_run_fw_download_cmd')
        assert hasattr(self.mem_map, 'cdb1_commit_fw_download_cmd')
        assert hasattr(self.mem_map, 'cdb1_write_lpl_block_cmd')
        assert hasattr(self.mem_map, 'cdb1_write_epl_block_cmd')
    
    def test_linear_offset(self):
        """Test the addressing formula used by CDB fields (always bank 0)."""
        # Test default page size
        assert CmisPage.linear_offset(0, 0, 0) == 0
        assert CmisPage.linear_offset(1, 0, 128) == 256
        assert CmisPage.linear_offset(1, 0, 138) == 266
        assert CmisPage.linear_offset(2, 0, 148) == 404

        # Test custom page size
        assert CmisPage.linear_offset(1, 0, 138, page_size=256) == 394
        assert CmisPage.linear_offset(2, 0, 148, page_size=256) == 660

    def test_cdb_max_pages_epl_field(self):
        """Test CdbMaxPagesEPL field offset and bitmask decode on Page 01h:163[3:0]"""
        field = self.mem_map.get_field(cdb_consts.CDB_MAX_PAGES_EPL)
        assert field is not None
        assert field.get_offset() == CmisPage.linear_offset(1, 0, 163)
        assert field.decode(b"\x67") == 7
        assert field.decode(b"\x64") == 4
        assert field.decode(b"\x60") == 0

    def test_cdb_write_and_read_method_codes(self):
        """Test CMIS Table 9-9 WriteMechanism and ReadMechanism code mappings"""
        from sonic_platform_base.sonic_xcvr.codes.public.cdb import CdbCodes
        expected = {
            0x00: "None",
            0x01: "LPL",
            0x10: "EPL",
            0x11: "LPL and EPL",
        }
        assert CdbCodes.CDB_WRITE_METHOD == expected
        assert CdbCodes.CDB_READ_METHOD == expected
    
    def test_get_all_cdb_cmds(self):
        """Test _get_all_cdb_cmds method"""
        # First call should populate the cdb_cmds dict
        cmds = self.mem_map._get_all_cdb_cmds()
        assert isinstance(cmds, dict)
        assert len(cmds) > 0
        
        # Verify all CDB command objects are included
        expected_cmd_ids = [
            cdb_consts.CDB_QUERY_STATUS_CMD,
            cdb_consts.CDB_GET_FIRMWARE_INFO_CMD,
            cdb_consts.CDB_GET_FIRMWARE_MGMT_FEATURES_CMD,
            cdb_consts.CDB_START_FIRMWARE_DOWNLOAD_CMD,
            cdb_consts.CDB_ABORT_FIRMWARE_DOWNLOAD_CMD,
            cdb_consts.CDB_COMPLETE_FIRMWARE_DOWNLOAD_CMD,
            cdb_consts.CDB_RUN_FIRMWARE_IMAGE_CMD,
            cdb_consts.CDB_COMMIT_FIRMWARE_IMAGE_CMD,
            cdb_consts.CDB_WRITE_FIRMWARE_LPL_CMD,
            cdb_consts.CDB_WRITE_FIRMWARE_EPL_CMD
        ]
        
        for cmd_id in expected_cmd_ids:
            assert cmd_id in cmds
        
        # Second call should return the cached dict
        cmds2 = self.mem_map._get_all_cdb_cmds()
        assert cmds2 is cmds
    
    def test_get_cdb_cmd(self):
        """Test get_cdb_cmd method"""
        # Test getting existing command
        cmd = self.mem_map.get_cdb_cmd(cdb_consts.CDB_QUERY_STATUS_CMD)
        assert cmd is not None
        assert isinstance(cmd, CdbStatusQuery)
        
        # Test getting non-existent command
        cmd = self.mem_map.get_cdb_cmd(0xFFFF)
        assert cmd is None


class TestCDBCommand:
    """Test cases for CDBCommand base class"""
    
    def test_init_default(self):
        """Test CDBCommand initialization with default values"""
        cmd = CDBCommand()
        assert cmd.cmd_id == 0
        assert cmd.epl == 0
        assert cmd.lpl == 0
        assert cmd.rpl == struct.pack(">H", 0)
        assert cmd.page == cdb_consts.LPL_PAGE
        assert cmd.offset == cdb_consts.CDB_LPL_CMD_START_OFFSET
        assert cmd.rpl_field is None
    
    def test_init_custom(self):
        """Test CDBCommand initialization with custom values"""
        cmd = CDBCommand(cmd_id=0x1234, epl=100, lpl=50, rpl_field="test_field")
        assert cmd.cmd_id == 0x1234
        assert cmd.epl == 100
        assert cmd.lpl == 50
        assert cmd.rpl_field == "test_field"
    
    def test_init_invalid_epl(self):
        """Test CDBCommand initialization with invalid epl"""
        with pytest.raises(AssertionError):
            CDBCommand(epl=2048)
        
        with pytest.raises(AssertionError):
            CDBCommand(epl=-1)
    
    def test_init_invalid_lpl(self):
        """Test CDBCommand initialization with invalid lpl"""
        with pytest.raises(AssertionError):
            CDBCommand(lpl=256)
        
        with pytest.raises(AssertionError):
            CDBCommand(lpl=-1)
    
    def test_get_reply_field(self):
        """Test get_reply_field method"""
        cmd = CDBCommand(rpl_field="test_reply")
        assert cmd.get_reply_field() == "test_reply"
    
    def test_checksum(self):
        """Test checksum calculation"""
        cmd = CDBCommand()
        
        # Test empty data
        result = cmd.checksum(b'')
        assert result == b'\xff'
        
        # Test single byte
        result = cmd.checksum(b'\x01')
        assert result == b'\xfe'
        
        # Test multiple bytes
        result = cmd.checksum(b'\x01\x02\x03')
        assert result == b'\xf9'
        
        # Test overflow handling
        result = cmd.checksum(b'\xff\xff')
        assert result == b'\x01'
    
    def test_getaddr(self):
        """Test getaddr method"""
        cmd = CDBCommand()
        cmd.page = 1
        cmd.offset = 10
        assert cmd.getaddr() == 138
    
    def test_get_size(self):
        """Test get_size method"""
        cmd = CDBCommand()
        assert cmd.get_size() == 6
    
    def test_encode_no_payload(self):
        """Test encode method without payload"""
        cmd = CDBCommand(cmd_id=0x1234, epl=0, lpl=0)
        encoded = cmd.encode()
        
        # Verify structure: id(2) + epl(2) + lpl(1) + checksum(1) + rpl(2)
        assert len(encoded) == 8
        assert encoded[:2] == b'\x12\x34'  # cmd_id
        assert encoded[2:4] == b'\x00\x00'  # epl
        assert encoded[4] == 0  # lpl
        # Checksum calculation for header: 0x12 + 0x34 + 0x00 + 0x00 + 0x00 = 0x46
        # Checksum = 0xff - 0x46 = 0xb9
        assert encoded[5] == 0xb9  # checksum
        assert encoded[6:8] == b'\x00\x00'  # rpl
    
    def test_encode_with_payload(self):
        """Test encode method with payload"""
        cmd = CDBCommand(cmd_id=0x1234, epl=0, lpl=0)
        payload = b'\x01\x02\x03'
        encoded = cmd.encode(payload)
        
        # Verify structure: id(2) + epl(2) + lpl(1) + checksum(1) + rpl(2) + payload(3)
        assert len(encoded) == 11
        assert encoded[:2] == b'\x12\x34'  # cmd_id
        assert encoded[2:4] == b'\x00\x00'  # epl
        assert encoded[4] == 3  # lpl (payload length)
        # Checksum calculation for header + payload: 0x12 + 0x34 + 0x00 + 0x00 + 0x03 + 0x01 + 0x02 + 0x03 = 0x4f
        # Checksum = 0xff - 0x4f = 0xb0
        assert encoded[5] == 0xb0  # checksum
        assert encoded[6:8] == b'\x00\x00'  # rpl
        assert encoded[8:] == payload  # payload
    
    def test_decode(self):
        """Test decode method"""
        cmd = CDBCommand()
        raw_data = b'\x12\x34\x00\x10\x02\xb9\x00\x01\x00\x20'
        
        decoded = cmd.decode(raw_data)
        assert decoded["cmd_id"] == 0x1234
        assert decoded["epl"] == 0x0010
        assert decoded["lpl"] == 0x02
        assert decoded["checksum"] == 0xb9
        assert decoded["rpl"] == 0x0001
        assert decoded["delay"] == 0x2000  # Note: decoded as big-endian


class TestCdbStatusQuery:
    """Test cases for CdbStatusQuery class"""
    
    def test_init(self):
        """Test CdbStatusQuery initialization"""
        cmd = CdbStatusQuery()
        assert cmd.cmd_id == cdb_consts.CDB_QUERY_STATUS_CMD
        assert cmd.epl == 0
        assert cmd.lpl == 2
        assert cmd.rpl_field == cdb_consts.CDB1_QUERY_STATUS
    
    def test_encode_default_delay(self):
        """Test encode with default delay"""
        cmd = CdbStatusQuery()
        encoded = cmd.encode()
        
        # Extract payload from encoded data
        payload = encoded[8:]  # Skip header (8 bytes)
        assert len(payload) == 2
        assert struct.unpack(">H", payload)[0] == 0x0010
    
    def test_encode_custom_delay(self):
        """Test encode with custom delay"""
        cmd = CdbStatusQuery()
        encoded = cmd.encode(delay=0x1234)
        
        # Extract payload from encoded data
        payload = encoded[8:]  # Skip header (8 bytes)
        assert len(payload) == 2
        assert struct.unpack(">H", payload)[0] == 0x1234


class TestCdbGetFirmwareInfo:
    """Test cases for CdbGetFirmwareInfo class"""
    
    def test_init(self):
        """Test CdbGetFirmwareInfo initialization"""
        cmd = CdbGetFirmwareInfo()
        assert cmd.cmd_id == cdb_consts.CDB_GET_FIRMWARE_INFO_CMD
        assert cmd.epl == 0
        assert cmd.lpl == 0
        assert cmd.rpl_field == cdb_consts.CDB1_FIRMWARE_INFO


class TestCdbGetFirmwareMgmtFeatures:
    """Test cases for CdbGetFirmwareMgmtFeatures class"""
    
    def test_init(self):
        """Test CdbGetFirmwareMgmtFeatures initialization"""
        cmd = CdbGetFirmwareMgmtFeatures()
        assert cmd.cmd_id == cdb_consts.CDB_GET_FIRMWARE_MGMT_FEATURES_CMD
        assert cmd.epl == 0
        assert cmd.lpl == 0
        assert cmd.rpl_field == cdb_consts.CDB_FIRMWARE_MGMT_FEATURES


class TestCdbStartFirmwareDownload:
    """Test cases for CdbStartFirmwareDownload class"""
    
    def test_init(self):
        """Test CdbStartFirmwareDownload initialization"""
        cmd = CdbStartFirmwareDownload()
        assert cmd.cmd_id == cdb_consts.CDB_START_FIRMWARE_DOWNLOAD_CMD
        assert cmd.epl == 0
        assert cmd.lpl == 0
    
    def test_encode(self):
        """Test encode method"""
        cmd = CdbStartFirmwareDownload()
        payload = {
            "imgsize": 0x12345678,
            "imghdr": b'\xAA\xBB\xCC\xDD'
        }
        encoded = cmd.encode(payload)
        
        # Extract LPL data from encoded command
        lpl_data = encoded[8:]  # Skip header (8 bytes)
        
        # Verify image size (first 4 bytes)
        assert struct.unpack(">I", lpl_data[:4])[0] == 0x12345678
        
        # Verify reserved field (next 4 bytes should be 0)
        assert struct.unpack(">I", lpl_data[4:8])[0] == 0
        
        # Verify image header
        assert lpl_data[8:] == b'\xAA\xBB\xCC\xDD'


class TestCdbAbortFirmwareDownload:
    """Test cases for CdbAbortFirmwareDownload class"""
    
    def test_init(self):
        """Test CdbAbortFirmwareDownload initialization"""
        cmd = CdbAbortFirmwareDownload()
        assert cmd.cmd_id == cdb_consts.CDB_ABORT_FIRMWARE_DOWNLOAD_CMD
        assert cmd.epl == 0
        assert cmd.lpl == 0


class TestCdbCompleteFirmwareDownload:
    """Test cases for CdbCompleteFirmwareDownload class"""
    
    def test_init(self):
        """Test CdbCompleteFirmwareDownload initialization"""
        cmd = CdbCompleteFirmwareDownload()
        assert cmd.cmd_id == cdb_consts.CDB_COMPLETE_FIRMWARE_DOWNLOAD_CMD
        assert cmd.epl == 0
        assert cmd.lpl == 0


class TestCdbRunFirmwareDownload:
    """Test cases for CdbRunFirmwareDownload class"""
    
    def test_init(self):
        """Test CdbRunFirmwareDownload initialization"""
        cmd = CdbRunFirmwareDownload()
        assert cmd.cmd_id == cdb_consts.CDB_RUN_FIRMWARE_IMAGE_CMD
        assert cmd.epl == 0
        assert cmd.lpl == 4
    
    def test_encode(self):
        """Test encode method"""
        cmd = CdbRunFirmwareDownload()
        payload = {
            "runmode": 0x01,
            "delay": 0x1234
        }
        encoded = cmd.encode(payload)
        
        # Extract LPL data from encoded command
        lpl_data = encoded[8:]  # Skip header (8 bytes)
        
        # Verify reserved byte (first byte should be 0)
        assert lpl_data[0] == 0
        
        # Verify runmode
        assert lpl_data[1] == 0x01
        
        # Verify delay
        assert struct.unpack(">H", lpl_data[2:4])[0] == 0x1234


class TestCdbCommitFirmwareDownload:
    """Test cases for CdbCommitFirmwareDownload class"""
    
    def test_init(self):
        """Test CdbCommitFirmwareDownload initialization"""
        cmd = CdbCommitFirmwareDownload()
        assert cmd.cmd_id == cdb_consts.CDB_COMMIT_FIRMWARE_IMAGE_CMD
        assert cmd.epl == 0
        assert cmd.lpl == 0


class TestCdbWriteLplBlock:
    """Test cases for CdbWriteLplBlock class"""
    
    def test_init(self):
        """Test CdbWriteLplBlock initialization"""
        cmd = CdbWriteLplBlock()
        assert cmd.cmd_id == cdb_consts.CDB_WRITE_FIRMWARE_LPL_CMD
        assert cmd.epl == 0
        assert cmd.lpl == 0
    
    def test_encode_valid(self):
        """Test encode method with valid data"""
        cmd = CdbWriteLplBlock()
        payload = {
            "blkaddr": 0x12345678,
            "blkdata": b'\x01\x02\x03\x04'
        }
        encoded = cmd.encode(payload)
        
        # Extract LPL data from encoded command
        lpl_data = encoded[8:]  # Skip header (8 bytes)
        
        # Verify block address
        assert struct.unpack(">I", lpl_data[:4])[0] == 0x12345678
        
        # Verify block data
        assert lpl_data[4:] == b'\x01\x02\x03\x04'
    
    def test_encode_max_size(self):
        """Test encode with maximum allowed LPL size"""
        cmd = CdbWriteLplBlock()
        # Maximum LPL payload size minus 4 bytes for block address
        max_data_size = cdb_consts.LPL_MAX_PAYLOAD_SIZE - 4
        payload = {
            "blkaddr": 0x00000000,
            "blkdata": b'\x00' * max_data_size
        }
        
        # Should not raise an assertion error
        encoded = cmd.encode(payload)
        assert len(encoded[8:]) == cdb_consts.LPL_MAX_PAYLOAD_SIZE
    
class TestCdbWriteEplBlock:
    """Test cases for CdbWriteEplBlock class"""
    
    def test_init(self):
        """Test CdbWriteEplBlock initialization"""
        cmd = CdbWriteEplBlock()
        assert cmd.cmd_id == cdb_consts.CDB_WRITE_FIRMWARE_EPL_CMD
        assert cmd.epl == 0
        assert cmd.lpl == 4
    
    def test_encode_valid(self):
        """Test encode method with valid data"""
        cmd = CdbWriteEplBlock()
        payload = {
            "blkaddr": 0x87654321,
            "blkdata": b'\xAA' * 100
        }
        encoded = cmd.encode(payload)
        
        # Verify EPL was updated
        assert cmd.epl == 100
        
        # Extract LPL data from encoded command
        lpl_data = encoded[8:]  # Skip header (8 bytes)
        
        # Verify block address (only LPL contains the address)
        assert struct.unpack(">I", lpl_data)[0] == 0x87654321
        
        # Note: EPL block data is written separately, not included in this command
        assert len(lpl_data) == 4  # Only contains block address
    
    def test_encode_max_size(self):
        """Test encode with maximum allowed EPL size"""
        cmd = CdbWriteEplBlock()
        payload = {
            "blkaddr": 0x00000000,
            "blkdata": b'\x00' * cdb_consts.EPL_MAX_PAYLOAD_SIZE
        }
        
        # Should not raise an assertion error
        encoded = cmd.encode(payload)
        assert cmd.epl == cdb_consts.EPL_MAX_PAYLOAD_SIZE
    
    def test_encode_oversized(self):
        """Test encode with oversized data"""
        cmd = CdbWriteEplBlock()
        oversized_data = b'\x00' * (cdb_consts.EPL_MAX_PAYLOAD_SIZE + 1)
        payload = {
            "blkaddr": 0x00000000,
            "blkdata": oversized_data
        }
        
        # Should raise assertion error
        with pytest.raises(AssertionError):
            cmd.encode(payload)
    
    def test_encode_updates_epl(self):
        """Test that encode updates EPL based on block data size"""
        cmd = CdbWriteEplBlock()
        
        # First encode with small data
        payload1 = {
            "blkaddr": 0x00000000,
            "blkdata": b'\x00' * 50
        }
        cmd.encode(payload1)
        assert cmd.epl == 50
        
        # Second encode with larger data
        payload2 = {
            "blkaddr": 0x00000000,
            "blkdata": b'\x00' * 200
        }
        cmd.encode(payload2)
        assert cmd.epl == 200

# Integration tests
class TestIntegration:
    """Integration tests for the complete module"""
    
    def test_command_round_trip(self):
        """Test encoding and decoding of commands"""
        # Test with CdbStatusQuery
        cmd = CdbStatusQuery()
        encoded = cmd.encode(delay=0x5678)
        decoded = cmd.decode(encoded)
        
        assert decoded["cmd_id"] == cdb_consts.CDB_QUERY_STATUS_CMD
        assert decoded["lpl"] == 2
        
    def test_all_commands_in_memmap(self):
        """Verify all command classes are properly instantiated in CdbMemMap"""
        codes = MockCodes()
        mem_map = CdbMemMap(codes)

        # Get all commands
        cmds = mem_map._get_all_cdb_cmds()

        # Verify command types
        assert isinstance(cmds[cdb_consts.CDB_QUERY_STATUS_CMD], CdbStatusQuery)
        assert isinstance(cmds[cdb_consts.CDB_GET_FIRMWARE_INFO_CMD], CdbGetFirmwareInfo)
        assert isinstance(cmds[cdb_consts.CDB_GET_FIRMWARE_MGMT_FEATURES_CMD], CdbGetFirmwareMgmtFeatures)
        assert isinstance(cmds[cdb_consts.CDB_START_FIRMWARE_DOWNLOAD_CMD], CdbStartFirmwareDownload)
        assert isinstance(cmds[cdb_consts.CDB_ABORT_FIRMWARE_DOWNLOAD_CMD], CdbAbortFirmwareDownload)
        assert isinstance(cmds[cdb_consts.CDB_COMPLETE_FIRMWARE_DOWNLOAD_CMD], CdbCompleteFirmwareDownload)
        assert isinstance(cmds[cdb_consts.CDB_RUN_FIRMWARE_IMAGE_CMD], CdbRunFirmwareDownload)
        assert isinstance(cmds[cdb_consts.CDB_COMMIT_FIRMWARE_IMAGE_CMD], CdbCommitFirmwareDownload)
        assert isinstance(cmds[cdb_consts.CDB_WRITE_FIRMWARE_LPL_CMD], CdbWriteLplBlock)
        assert isinstance(cmds[cdb_consts.CDB_WRITE_FIRMWARE_EPL_CMD], CdbWriteEplBlock)
class TestCdbCmdHandler:
    """Test cases for CdbCmdHandler write_epl_page and send_cmd methods"""
    
    def setup_method(self):
        """Setup for each test method"""
        self.reader = MagicMock()
        self.writer = MagicMock()
        self.mem_map = MagicMock()
        self.handler = CdbCmdHandler(self.reader, self.writer, self.mem_map)
    
    # Tests for write_epl_page method
    def test_write_epl_page_success(self):
        """Test successful write_epl_page"""
        page = cdb_consts.EPL_PAGE
        data = b'A' * 100
        
        self.handler.write_raw = MagicMock(return_value=True)
        
        result = self.handler.write_epl_page(page, data)
        
        assert result == True
        expected_offset = (page * cdb_consts.PAGE_SIZE) + 128
        self.handler.write_raw.assert_called_once_with(expected_offset, len(data), data)
    
    def test_write_epl_page_full_page(self):
        """Test write_epl_page with full page size data"""
        page = cdb_consts.EPL_PAGE + 5
        data = b'B' * cdb_consts.PAGE_SIZE
        
        self.handler.write_raw = MagicMock(return_value=True)
        
        result = self.handler.write_epl_page(page, data)
        
        assert result == True
        expected_offset = (page * cdb_consts.PAGE_SIZE) + 128
        self.handler.write_raw.assert_called_once_with(expected_offset, cdb_consts.PAGE_SIZE, data)
    
    def test_write_epl_page_data_too_large(self):
        """Test write_epl_page with data exceeding page size"""
        page = cdb_consts.EPL_PAGE
        data = b'C' * (cdb_consts.PAGE_SIZE + 1)
        
        with pytest.raises(AssertionError, match="Data length exceeds page size"):
            self.handler.write_epl_page(page, data)
    
    def test_write_epl_page_invalid_page_number(self):
        """Test write_epl_page with invalid page number"""
        page = cdb_consts.EPL_PAGE - 1  # Page below EPL_PAGE
        data = b'D' * 50
        
        with pytest.raises(AssertionError, match="Page number must be greater than or equal to"):
            self.handler.write_epl_page(page, data)
    
    def test_write_epl_page_minimum_page(self):
        """Test write_epl_page with minimum valid page number"""
        page = cdb_consts.EPL_PAGE  # Minimum valid page
        data = b'E' * 64
        
        self.handler.write_raw = MagicMock(return_value=True)
        
        result = self.handler.write_epl_page(page, data)
        
        assert result == True
        expected_offset = (page * cdb_consts.PAGE_SIZE) + 128
        self.handler.write_raw.assert_called_once_with(expected_offset, len(data), data)
    
    def test_write_epl_page_empty_data(self):
        """Test write_epl_page with empty data"""
        page = cdb_consts.EPL_PAGE
        data = b''
        
        self.handler.write_raw = MagicMock(return_value=True)
        
        result = self.handler.write_epl_page(page, data)
        
        assert result == True
        expected_offset = (page * cdb_consts.PAGE_SIZE) + 128
        self.handler.write_raw.assert_called_once_with(expected_offset, 0, data)
    
    def test_write_epl_page_write_raw_failure(self):
        """Test write_epl_page when write_raw fails"""
        page = cdb_consts.EPL_PAGE
        data = b'F' * 100
        
        self.handler.write_raw = MagicMock(return_value=False)
        
        result = self.handler.write_epl_page(page, data)
        
        assert result == False

    @pytest.mark.parametrize("size, failed_page", [
        (cdb_consts.PAGE_SIZE * 2, cdb_consts.EPL_PAGE + 1),
        (cdb_consts.PAGE_SIZE + 10, cdb_consts.EPL_PAGE + 1),
    ])
    def test_write_epl_pages_write_failure_names_page(self, size, failed_page):
        """A failed EPL page write names the page that failed"""
        self.handler.write_raw = MagicMock(side_effect=[True, False])

        with pytest.raises(IOError, match='Failed to write EPL page {:#04x} of the module'.format(failed_page)):
            self.handler.write_epl_pages(b'\x00' * size)

    def test_write_epl_page_splits_at_max_write_length(self):
        """Test write_epl_page splits a 128B page into <= max_write_length chunks"""
        page = cdb_consts.EPL_PAGE
        data = bytes(range(cdb_consts.PAGE_SIZE))
        base_offset = (page * cdb_consts.PAGE_SIZE) + 128

        self.handler.write_raw = MagicMock(return_value=True)

        assert self.handler.write_epl_page(page, data, max_write_length=120) is True
        assert self.handler.write_raw.call_count == 2
        self.handler.write_raw.assert_any_call(base_offset, 120, data[:120])
        self.handler.write_raw.assert_any_call(base_offset + 120, 8, data[120:])

    def test_write_epl_page_split_failure_stops_early(self):
        """Test write_epl_page returns False immediately when a chunk write fails"""
        page = cdb_consts.EPL_PAGE
        data = b'G' * cdb_consts.PAGE_SIZE

        self.handler.write_raw = MagicMock(return_value=False)

        assert self.handler.write_epl_page(page, data, max_write_length=120) is False
        assert self.handler.write_raw.call_count == 1

    def test_write_epl_page_invalid_max_write_length(self):
        """Test write_epl_page rejects non-positive max_write_length"""
        with pytest.raises(ValueError, match="max_write_length must be positive"):
            self.handler.write_epl_page(cdb_consts.EPL_PAGE, b'A' * 16, max_write_length=0)

    def test_write_epl_pages_full_page_write_failure_raises_ioerror(self):
        """Test write_epl_pages raises IOError when a full page write fails"""
        self.handler.write_epl_page = MagicMock(return_value=False)
        with pytest.raises(IOError, match="Failed to write EPL page 0xa0 of the module"):
            self.handler.write_epl_pages(b'A' * cdb_consts.PAGE_SIZE)

    def test_write_epl_pages_partial_page_write_failure_raises_ioerror(self):
        """Test write_epl_pages raises IOError when a trailing partial page write fails"""
        self.handler.write_epl_page = MagicMock(side_effect=[True, False])
        with pytest.raises(IOError, match="Failed to write EPL page 0xa1 of the module"):
            self.handler.write_epl_pages(b'A' * (cdb_consts.PAGE_SIZE + 16))

    def test_write_epl_pages_exceeds_max_raises_valueerror(self):
        """Test write_epl_pages raises ValueError when payload exceeds 16 EPL pages"""
        with pytest.raises(ValueError, match="Data exceeds maximum number of EPL pages"):
            self.handler.write_epl_pages(b'A' * (cdb_consts.EPL_MAX_PAGES * cdb_consts.PAGE_SIZE + 1))
    
    # Tests for wait_for_cdb_status method
    @staticmethod
    def cdb_status(busy=False, failed=False, result=1):
        return {cdb_consts.CDB1_IS_BUSY: busy, cdb_consts.CDB1_HAS_FAILED: failed,
                cdb_consts.CDB1_STATUS: result}

    @pytest.mark.parametrize("statuses, expected", [
        # Reserved result 0 (status cleared by a reset) is polled until a real result.
        ([dict(result=0), dict(result=0), dict(result=1)], dict(result=1)),
        ([dict(result=0), dict(busy=True, result=3), dict(result=1)], dict(result=1)),
        ([dict(result=0), dict(failed=True, result=5)], dict(failed=True, result=5)),
        ([None, dict(result=1)], dict(result=1)),
        ([dict(busy=True, result=3), dict(failed=True, result=2)], dict(failed=True, result=2)),
    ])
    @patch('sonic_platform_base.sonic_xcvr.cdb.cdb.time.sleep')
    def test_wait_for_cdb_status_completes(self, mock_sleep, statuses, expected):
        self.handler.read = MagicMock(side_effect=[
            None if status is None else self.cdb_status(**status) for status in statuses])

        assert self.handler.wait_for_cdb_status(1000) == [True, self.cdb_status(**expected)]
        assert self.handler.read.call_count == len(statuses)
        self.handler.read.assert_called_with(cdb_consts.CDB1_CMD_STATUS)

    @pytest.mark.parametrize("status", [dict(result=0), dict(busy=True, result=3)])
    def test_wait_for_cdb_status_times_out(self, status):
        self.handler.read = MagicMock(return_value=self.cdb_status(**status))

        clock = [0.0]

        def fake_sleep(secs):
            clock[0] += secs

        with patch('sonic_platform_base.sonic_xcvr.cdb.cdb.time.monotonic', side_effect=lambda: clock[0]), \
             patch('sonic_platform_base.sonic_xcvr.cdb.cdb.time.sleep', side_effect=fake_sleep):
            ok, _ = self.handler.wait_for_cdb_status(1000)

        assert ok is False
        assert clock[0] == pytest.approx(1.0)
        assert self.handler.read.call_count == 16

    # Tests for send_cmd method
    def test_send_cmd_success(self):
        """Test successful send_cmd"""
        cmd_id = cdb_consts.CDB_GET_FIRMWARE_INFO_CMD
        payload = {"test": "data"}
        
        self.handler.write_cmd = MagicMock(return_value=True)
        self.handler.wait_for_cdb_status = MagicMock(return_value=[True, {
            cdb_consts.CDB1_IS_BUSY: False,
            cdb_consts.CDB1_HAS_FAILED: False,
            cdb_consts.CDB1_STATUS: 0x1
        }])
        
        result = self.handler.send_cmd(cmd_id, payload)
        
        assert result == True
        self.handler.write_cmd.assert_called_once_with(cmd_id, payload)
        self.handler.wait_for_cdb_status.assert_called_once_with(None)
    
    def test_send_cmd_no_payload(self):
        """Test send_cmd without payload"""
        cmd_id = cdb_consts.CDB_ABORT_FIRMWARE_DOWNLOAD_CMD
        
        self.handler.write_cmd = MagicMock(return_value=True)
        self.handler.wait_for_cdb_status = MagicMock(return_value=[True, {
            cdb_consts.CDB1_IS_BUSY: False,
            cdb_consts.CDB1_HAS_FAILED: False,
            cdb_consts.CDB1_STATUS: 0x1
        }])
        
        result = self.handler.send_cmd(cmd_id)
        
        assert result == True
        self.handler.write_cmd.assert_called_once_with(cmd_id, None)
    
    def test_send_cmd_with_timeout(self):
        """Test send_cmd with custom timeout"""
        cmd_id = cdb_consts.CDB_RUN_FIRMWARE_IMAGE_CMD
        timeout = 10000
        
        self.handler.write_cmd = MagicMock(return_value=True)
        self.handler.wait_for_cdb_status = MagicMock(return_value=[True, {
            cdb_consts.CDB1_IS_BUSY: False,
            cdb_consts.CDB1_HAS_FAILED: False,
            cdb_consts.CDB1_STATUS: 0x1
        }])
        
        result = self.handler.send_cmd(cmd_id, timeout=timeout)
        
        assert result == True
        self.handler.wait_for_cdb_status.assert_called_once_with(timeout)
    
    def test_send_cmd_write_failure(self):
        """Test send_cmd when write_cmd fails"""
        cmd_id = cdb_consts.CDB_START_FIRMWARE_DOWNLOAD_CMD
        
        self.handler.write_cmd = MagicMock(return_value=False)
        
        result = self.handler.send_cmd(cmd_id)
        
        assert result is None
        self.handler.write_cmd.assert_called_once_with(cmd_id, None)
    
    def test_send_cmd_wait_status_timeout(self):
        """Test send_cmd when wait_for_cdb_status times out"""
        cmd_id = cdb_consts.CDB_COMPLETE_FIRMWARE_DOWNLOAD_CMD
        
        self.handler.write_cmd = MagicMock(return_value=True)
        self.handler.wait_for_cdb_status = MagicMock(return_value=[False, None])
        
        result = self.handler.send_cmd(cmd_id)
        
        assert result is None
    
    def test_send_cmd_status_busy(self):
        """Test send_cmd when status is busy"""
        cmd_id = cdb_consts.CDB_QUERY_STATUS_CMD
        
        self.handler.write_cmd = MagicMock(return_value=True)
        self.handler.wait_for_cdb_status = MagicMock(return_value=[True, {
            cdb_consts.CDB1_IS_BUSY: True,
            cdb_consts.CDB1_HAS_FAILED: False,
            cdb_consts.CDB1_STATUS: 0x2
        }])
        
        result = self.handler.send_cmd(cmd_id)
        
        assert result == False
    
    def test_send_cmd_status_failed(self):
        """Test send_cmd when status indicates failure"""
        cmd_id = cdb_consts.CDB_WRITE_FIRMWARE_LPL_CMD
        
        self.handler.write_cmd = MagicMock(return_value=True)
        self.handler.wait_for_cdb_status = MagicMock(return_value=[True, {
            cdb_consts.CDB1_IS_BUSY: False,
            cdb_consts.CDB1_HAS_FAILED: True,
            cdb_consts.CDB1_STATUS: 0x3
        }])
        
        result = self.handler.send_cmd(cmd_id)
        
        assert result == False
    
    def test_send_cmd_status_not_success(self):
        """Test send_cmd when status is not 0x1 (success)"""
        cmd_id = cdb_consts.CDB_WRITE_FIRMWARE_EPL_CMD
        
        self.handler.write_cmd = MagicMock(return_value=True)
        self.handler.wait_for_cdb_status = MagicMock(return_value=[True, {
            cdb_consts.CDB1_IS_BUSY: False,
            cdb_consts.CDB1_HAS_FAILED: False,
            cdb_consts.CDB1_STATUS: 0x2  # Not 0x1
        }])
        
        result = self.handler.send_cmd(cmd_id)
        
        assert result == False
    
    def test_send_cmd_edge_case_busy_and_failed(self):
        """Test send_cmd edge case where both busy and failed are True"""
        cmd_id = cdb_consts.CDB_COMMIT_FIRMWARE_IMAGE_CMD
        
        self.handler.write_cmd = MagicMock(return_value=True)
        self.handler.wait_for_cdb_status = MagicMock(return_value=[True, {
            cdb_consts.CDB1_IS_BUSY: True,
            cdb_consts.CDB1_HAS_FAILED: True,
            cdb_consts.CDB1_STATUS: 0x4
        }])
        
        result = self.handler.send_cmd(cmd_id)
        
        # Should check is_busy first and return False
        assert result == False
    
    # Integration tests combining both methods
    def test_write_epl_integration(self):
        """Test integration of write_epl_page with send_cmd for EPL operations"""
        # Setup EPL write operation
        page = cdb_consts.EPL_PAGE + 2
        data = b'X' * 128
        
        self.handler.write_raw = MagicMock(return_value=True)
        
        # Write EPL page
        result = self.handler.write_epl_page(page, data)
        assert result == True
        
        # Then send EPL command
        self.handler.write_cmd = MagicMock(return_value=True)
        self.handler.wait_for_cdb_status = MagicMock(return_value=[True, {
            cdb_consts.CDB1_IS_BUSY: False,
            cdb_consts.CDB1_HAS_FAILED: False,
            cdb_consts.CDB1_STATUS: 0x1
        }])
        
        epl_payload = {"blkaddr": 0x1000, "blkdata": data}
        result = self.handler.send_cmd(cdb_consts.CDB_WRITE_FIRMWARE_EPL_CMD, epl_payload)
        assert result == True
    
    @patch('sonic_platform_base.sonic_xcvr.cdb.cdb.log')
    def test_send_cmd_log_messages(self, mock_log):
        """Test that send_cmd logs appropriate error messages"""
        # Test write failure message
        cmd_id = 0x1234
        self.handler.write_cmd = MagicMock(return_value=False)
        
        result = self.handler.send_cmd(cmd_id)
        
        mock_log.log_notice.assert_called()
        assert result is None
        
        # Test timeout message
        mock_log.reset_mock()
        self.handler.write_cmd = MagicMock(return_value=True)
        self.handler.wait_for_cdb_status = MagicMock(return_value=[False, None])
        
        result = self.handler.send_cmd(cmd_id)
        
        mock_log.log_notice.assert_called_with("CDB command: {} failed to complete or read status".format(cmd_id))
        assert result is None
        
        # Test busy message
        mock_log.reset_mock()
        status_value = 0x5
        self.handler.wait_for_cdb_status = MagicMock(return_value=[True, {
            cdb_consts.CDB1_IS_BUSY: True,
            cdb_consts.CDB1_HAS_FAILED: False,
            cdb_consts.CDB1_STATUS: status_value
        }])
        
        result = self.handler.send_cmd(cmd_id)
        
        mock_log.log_notice.assert_called_with("CDB command: {} is busy with status: {}".format(cmd_id, status_value))
        assert result == False
        
        # Test failed message
        mock_log.reset_mock()
        status_value = 0x6
        self.handler.wait_for_cdb_status = MagicMock(return_value=[True, {
            cdb_consts.CDB1_IS_BUSY: False,
            cdb_consts.CDB1_HAS_FAILED: True,
            cdb_consts.CDB1_STATUS: status_value
        }])
        
        result = self.handler.send_cmd(cmd_id)
        
        mock_log.log_notice.assert_called_with("CDB command: {} failed with status: {}".format(cmd_id, status_value))
        assert result == False
    
    # Boundary tests
    def test_write_epl_page_max_valid_page(self):
        """Test write_epl_page with maximum valid page number"""
        # Assuming max page is 0xFF
        page = 0xFF
        data = b'Z' * 64
        
        self.handler.write_raw = MagicMock(return_value=True)
        
        result = self.handler.write_epl_page(page, data)
        
        assert result == True
        expected_offset = (page * cdb_consts.PAGE_SIZE) + 128
        self.handler.write_raw.assert_called_once_with(expected_offset, len(data), data)
    
    def test_send_cmd_all_status_combinations(self):
        """Test send_cmd with all possible status combinations"""
        cmd_id = cdb_consts.CDB_GET_FIRMWARE_INFO_CMD
        
        test_cases = [
            # (is_busy, has_failed, status, expected_result)
            (False, False, 0x1, True),   # Success
            (False, False, 0x0, False),  # Not success status
            (False, True, 0x1, False),   # Failed
            (True, False, 0x1, False),   # Busy
            (True, True, 0x1, False),    # Both busy and failed
        ]
        
        for is_busy, has_failed, status, expected in test_cases:
            self.handler.write_cmd = MagicMock(return_value=True)
            self.handler.wait_for_cdb_status = MagicMock(return_value=[True, {
                cdb_consts.CDB1_IS_BUSY: is_busy,
                cdb_consts.CDB1_HAS_FAILED: has_failed,
                cdb_consts.CDB1_STATUS: status
            }])
            
            result = self.handler.send_cmd(cmd_id)
            
            assert result == expected, f"Failed for combination: busy={is_busy}, failed={has_failed}, status={status}"

    def test_get_last_cmd_status(self):
        """Test get_last_cmd_status reads from eeprom"""
        with patch.object(self.handler, 'read', return_value={'test': 'value'}):
            assert self.handler.get_last_cmd_status() == {'test': 'value'}

    def test_get_last_cmd_status_none(self):
        """Test get_last_cmd_status returns None when eeprom read fails"""
        with patch.object(self.handler, 'read', return_value=None):
            assert self.handler.get_last_cmd_status() is None

    @pytest.mark.parametrize("password, expected", [
        ("not_an_int", False),
        (-1, False),
        (0x100000000, False),
        (12.5, False),
        (None, False),
    ])
    def test_enter_password_invalid(self, password, expected):
        """Test enter_password with invalid passwords"""
        result = self.handler.enter_password(password)
        assert result == expected

    def test_enter_password_valid(self):
        """Test enter_password sends CDB command 0001h"""
        self.handler.send_cmd = MagicMock(return_value=True)
        result = self.handler.enter_password(0x00001011)
        assert result is True
        self.handler.send_cmd.assert_called_once_with(
            cdb_consts.CDB_ENTER_PASSWORD_CMD,
            {"password": 0x00001011}
        )

    def test_enter_password_default(self):
        """Test enter_password with the default password"""
        self.handler.send_cmd = MagicMock(return_value=True)
        result = self.handler.enter_password()
        assert result is True
        self.handler.send_cmd.assert_called_once_with(
            cdb_consts.CDB_ENTER_PASSWORD_CMD,
            {"password": cdb_consts.CDB_DEFAULT_PASSWORD}
        )

    def test_enter_password_cdb_failure(self):
        """Test enter_password propagates a CDB command failure to the caller"""
        self.handler.send_cmd = MagicMock(return_value=False)
        assert self.handler.enter_password(0x00001011) is False

    def test_enter_password_invalid_no_cmd(self):
        """Test an invalid password is rejected without sending a CDB command"""
        self.handler.send_cmd = MagicMock(return_value=True)
        result = self.handler.enter_password("not_an_int")
        assert result is False
        self.handler.send_cmd.assert_not_called()

    def test_write_lpl_block(self):
        """Test write_lpl_block sends correct command"""
        self.handler.send_cmd = MagicMock(return_value=True)
        result = self.handler.write_lpl_block(0x1000, b'\x01\x02')
        assert result is True
        self.handler.send_cmd.assert_called_once_with(
            cdb_consts.CDB_WRITE_FIRMWARE_LPL_CMD,
            {"blkaddr": 0x1000, "blkdata": b'\x01\x02'},
            timeout=None
        )

    def test_wait_for_cdb_status_immediate_success(self):
        """Test wait_for_cdb_status sleeps initial backoff and returns on first ready poll"""
        ready = {
            cdb_consts.CDB1_IS_BUSY: False,
            cdb_consts.CDB1_HAS_FAILED: False,
            cdb_consts.CDB1_STATUS: 0x1
        }
        self.handler.read = MagicMock(return_value=ready)

        clock = [0.0]

        def fake_sleep(secs):
            clock[0] += secs

        with patch("sonic_platform_base.sonic_xcvr.cdb.cdb.time.monotonic", side_effect=lambda: clock[0]), \
             patch("sonic_platform_base.sonic_xcvr.cdb.cdb.time.sleep", side_effect=fake_sleep) as mock_sleep:
            ret, status = self.handler.wait_for_cdb_status(timeout=1000)

        assert ret is True
        assert status == ready
        mock_sleep.assert_called_once_with(cdb_consts.CDB_POLL_INTERVAL_MIN / 1000.0)

    def test_wait_for_cdb_status_exponential_backoff_capped(self):
        """Test polling interval doubles each busy retry and caps at CDB_POLL_INTERVAL_MAX"""
        busy = {
            cdb_consts.CDB1_IS_BUSY: True,
            cdb_consts.CDB1_HAS_FAILED: False,
            cdb_consts.CDB1_STATUS: 0x3
        }
        ready = {
            cdb_consts.CDB1_IS_BUSY: False,
            cdb_consts.CDB1_HAS_FAILED: False,
            cdb_consts.CDB1_STATUS: 0x1
        }
        self.handler.read = MagicMock(side_effect=[busy] * 8 + [ready])

        clock = [0.0]
        sleeps = []

        def fake_sleep(secs):
            sleeps.append(round(secs * 1000.0, 3))
            clock[0] += secs

        with patch("sonic_platform_base.sonic_xcvr.cdb.cdb.time.monotonic", side_effect=lambda: clock[0]), \
             patch("sonic_platform_base.sonic_xcvr.cdb.cdb.time.sleep", side_effect=fake_sleep):
            ret, status = self.handler.wait_for_cdb_status(timeout=5000)

        assert ret is True
        assert status == ready
        assert sleeps == [1.0, 2.0, 4.0, 8.0, 16.0, 32.0, 64.0, 100.0, 100.0]

    def test_wait_for_cdb_status_failed_returns_early(self):
        """Test wait_for_cdb_status returns [True, status] immediately when command fails"""
        failed = {
            cdb_consts.CDB1_IS_BUSY: False,
            cdb_consts.CDB1_HAS_FAILED: True,
            cdb_consts.CDB1_STATUS: 0x2
        }
        self.handler.read = MagicMock(return_value=failed)

        clock = [0.0]

        def fake_sleep(secs):
            clock[0] += secs

        with patch("sonic_platform_base.sonic_xcvr.cdb.cdb.time.monotonic", side_effect=lambda: clock[0]), \
             patch("sonic_platform_base.sonic_xcvr.cdb.cdb.time.sleep", side_effect=fake_sleep) as mock_sleep:
            ret, status = self.handler.wait_for_cdb_status(timeout=1000)

        assert ret is True
        assert status == failed
        mock_sleep.assert_called_once_with(0.001)

    def test_wait_for_cdb_status_timeout_clamps_last_sleep(self):
        """Test wait_for_cdb_status clamps final sleep to remaining time and returns [False, status]"""
        busy = {
            cdb_consts.CDB1_IS_BUSY: True,
            cdb_consts.CDB1_HAS_FAILED: False,
            cdb_consts.CDB1_STATUS: 0x1
        }
        self.handler.read = MagicMock(return_value=busy)

        clock = [0.0]
        sleeps = []

        def fake_sleep(secs):
            sleeps.append(round(secs * 1000.0, 3))
            clock[0] += secs

        with patch("sonic_platform_base.sonic_xcvr.cdb.cdb.time.monotonic", side_effect=lambda: clock[0]), \
             patch("sonic_platform_base.sonic_xcvr.cdb.cdb.time.sleep", side_effect=fake_sleep):
            ret, status = self.handler.wait_for_cdb_status(timeout=10)

        assert ret is False
        assert status == busy
        assert sleeps == [1.0, 2.0, 4.0, 3.0]

    def test_wait_for_cdb_status_none_until_timeout(self):
        """Test wait_for_cdb_status retries when read returns None and times out cleanly"""
        self.handler.read = MagicMock(return_value=None)

        clock = [0.0]

        def fake_sleep(secs):
            clock[0] += secs

        with patch("sonic_platform_base.sonic_xcvr.cdb.cdb.time.monotonic", side_effect=lambda: clock[0]), \
             patch("sonic_platform_base.sonic_xcvr.cdb.cdb.time.sleep", side_effect=fake_sleep):
            ret, status = self.handler.wait_for_cdb_status(timeout=5)

        assert ret is False
        assert status is None

    def test_wait_for_cdb_status_invalid_timeout(self):
        """Test wait_for_cdb_status rejects non-positive timeout"""
        with pytest.raises(AssertionError, match="Timeout must be greater than 0"):
            self.handler.wait_for_cdb_status(timeout=0)

    def test_write_cmd_splits_body_to_max_write_length(self):
        """Test write_cmd splits command body to max_write_length before writing 2-byte trigger"""
        mem_map = CdbMemMap(MockCodes())
        cmd = mem_map.get_cdb_cmd(cdb_consts.CDB_WRITE_FIRMWARE_LPL_CMD)
        base_addr = cmd.getaddr()
        payload = {"blkaddr": 0x40, "blkdata": bytes(range(64))}
        expected = cmd.encode(payload)

        written = bytearray(len(expected))
        write_sizes = []

        def strict_writer(offset, size, data):
            assert size <= 64
            assert len(data) == size
            write_sizes.append((offset - base_addr, size))
            rel = offset - base_addr
            written[rel : rel + size] = data
            return True

        handler = CdbCmdHandler(MagicMock(), strict_writer, mem_map)
        handler.max_write_length = 64

        assert handler.write_cmd(cdb_consts.CDB_WRITE_FIRMWARE_LPL_CMD, payload) is True
        assert write_sizes == [(2, 64), (66, 10), (0, 2)]
        assert bytes(written) == expected

    def test_write_cmd_body_failure_does_not_trigger_cmd(self):
        """Test write_cmd returns False without writing 2-byte trigger when body write fails"""
        mem_map = CdbMemMap(MockCodes())
        cmd = mem_map.get_cdb_cmd(cdb_consts.CDB_WRITE_FIRMWARE_LPL_CMD)
        base_addr = cmd.getaddr()
        payload = {"blkaddr": 0x0, "blkdata": b'\xAB' * 64}

        calls = []

        def failing_writer(offset, size, data):
            calls.append((offset - base_addr, size))
            return False if len(calls) == 2 else True

        handler = CdbCmdHandler(MagicMock(), failing_writer, mem_map)
        handler.max_write_length = 64

        assert handler.write_cmd(cdb_consts.CDB_WRITE_FIRMWARE_LPL_CMD, payload) is False
        assert calls == [(2, 64), (66, 10)]
        assert all(rel != 0 for rel, _ in calls)


class TestCdbEnterPassword:
    """Test cases for CdbEnterPassword command"""

    def test_init(self):
        cmd = CdbEnterPassword()
        assert cmd.cmd_id == cdb_consts.CDB_ENTER_PASSWORD_CMD
        assert cmd.epl == 0
        assert cmd.lpl == 4

    def test_encode(self):
        cmd = CdbEnterPassword()
        encoded = cmd.encode({"password": 0x00001011})
        lpl_data = encoded[8:]
        assert len(lpl_data) == 4
        assert struct.unpack(">I", lpl_data)[0] == 0x00001011
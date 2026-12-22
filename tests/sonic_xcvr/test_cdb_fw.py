# test_cdb_fw.py
import pytest
from mock import MagicMock, patch, mock_open, call
#from unittest.mock import patch, mock_open, call
from sonic_platform_base.sonic_xcvr.cdb.cdb import CdbCmdHandler
from sonic_platform_base.sonic_xcvr.cdb.cdb_fw import CdbFwHandler
from sonic_platform_base.sonic_xcvr.fields import cdb_consts

class TestCdbFwHandler:
    """Test cases for CdbFwHandler class"""
    
    def setup_method(self):
        """Setup for each test method"""
        self.reader = MagicMock()
        self.writer = MagicMock()
        self.mem_map = MagicMock()

        # Mock the parent class initialization
        with patch.object(CdbFwHandler, 'initFwHandler', return_value=True):
            self.handler = CdbFwHandler(self.reader, self.writer, self.mem_map)
    
    def test_init_success(self):
        """Test successful initialization"""
        # Create a fresh handler without mocking initFwHandler
        handler = object.__new__(CdbFwHandler)
        # Initialize parent class
        super(CdbFwHandler, handler).__init__(self.reader, self.writer, self.mem_map)
        # Set initial attributes
        handler.start_payload_size = 0
        handler.is_lpl_only = False
        handler.rw_length_ext = 0
        
        # Mock methods
        handler.send_cmd = MagicMock(return_value=True)
        handler.read_reply = MagicMock(return_value={
            cdb_consts.CDB_START_CMD_PAYLOAD_SIZE: 128,
            cdb_consts.CDB_WRITE_MECHANISM: "EPL",
            cdb_consts.CDB_READ_WRITE_LENGTH_EXT: 2040
        })
        
        # Manually call initFwHandler
        assert handler.initFwHandler() == True
    
    def test_init_failure_assertion(self):
        """Test initialization failure raises RuntimeError"""
        with patch.object(CdbFwHandler, 'initFwHandler', return_value=False):
            with pytest.raises(RuntimeError, match="Failed to initialize firmware handler"):
                CdbFwHandler(self.reader, self.writer, self.mem_map)

    def test_init_runs_and_fails_under_optimized_mode(self):
        """Test CdbFwHandler.__init__ runs initFwHandler and propagates failure under python -O"""
        import os
        import subprocess
        import sys

        script = (
            "from unittest.mock import MagicMock, patch\n"
            "from sonic_platform_base.sonic_xcvr.cdb.cdb_fw import CdbFwHandler\n"
            "from sonic_platform_base.sonic_xcvr.api.public.cdb_fw import CmisCdbFw\n"
            "from sonic_platform_base.sonic_xcvr.fields import cdb_consts\n"
            "if __debug__:\n"
            "    raise SystemExit('expected python -O')\n"
            "reader, writer, mem_map = MagicMock(), MagicMock(), MagicMock()\n"
            "mem_map.get_field.return_value = MagicMock()\n"
            "with patch.object(CdbFwHandler, 'send_cmd', return_value=True), \\\n"
            "     patch.object(CdbFwHandler, 'read_reply', return_value={\n"
            "         cdb_consts.CDB_START_CMD_PAYLOAD_SIZE: 0,\n"
            "         cdb_consts.CDB_WRITE_MECHANISM: 'EPL',\n"
            "         cdb_consts.CDB_READ_WRITE_LENGTH_EXT: 112,\n"
            "     }), \\\n"
            "     patch.object(CdbFwHandler, 'read', return_value=1):\n"
            "    h = CdbFwHandler(reader, writer, mem_map)\n"
            "if h.rw_length_ext != 128 or h.max_write_length != 120:\n"
            "    raise SystemExit(f'unexpected limits: {h.rw_length_ext}, {h.max_write_length}')\n"
            "class DummyApi(CmisCdbFw):\n"
            "    def __init__(self):\n"
            "        self._init_cdb_fw_handler = True\n"
            "        self._cdb_fw_hdlr = None\n"
            "        self._cdb_mem_map = mem_map\n"
            "        self.xcvr_eeprom = MagicMock(reader=reader, writer=writer)\n"
            "    def is_cdb_supported(self):\n"
            "        return True\n"
            "with patch.object(CdbFwHandler, 'initFwHandler', return_value=False):\n"
            "    try:\n"
            "        CdbFwHandler(reader, writer, mem_map)\n"
            "        raise SystemExit('expected RuntimeError')\n"
            "    except RuntimeError:\n"
            "        pass\n"
            "    api = DummyApi()\n"
            "    if api.cdb_fw_hdlr is not None or api._init_cdb_fw_handler is not False:\n"
            "        raise SystemExit('factory did not catch init failure under -O')\n"
        )
        env = os.environ.copy()
        env["PYTHONPATH"] = os.pathsep.join(sys.path)
        res = subprocess.run([sys.executable, "-O", "-c", script], env=env, capture_output=True, text=True)
        assert res.returncode == 0, res.stderr
    
    def test_initFwHandler_send_cmd_failure(self):
        """Test initFwHandler when send_cmd fails"""
        # Create a new handler to test initFwHandler
        handler = object.__new__(CdbFwHandler)
        super(CdbFwHandler, handler).__init__(self.reader, self.writer, self.mem_map)
        handler.start_payload_size = 0
        handler.is_lpl_only = False
        handler.rw_length_ext = 0
        
        handler.send_cmd = MagicMock(return_value=False)
        
        result = handler.initFwHandler()
        
        assert result == False

    def test_initFwHandler_read_reply_none(self):
        """Test initFwHandler when read_reply returns None"""
        # Create a new handler to test initFwHandler
        handler = object.__new__(CdbFwHandler)
        super(CdbFwHandler, handler).__init__(self.reader, self.writer, self.mem_map)
        handler.start_payload_size = 0
        handler.is_lpl_only = False
        handler.rw_length_ext = 0
        
        handler.send_cmd = MagicMock(return_value=True)
        handler.read_reply = MagicMock(return_value=None)
        
        result = handler.initFwHandler()

        assert result == False

    def test_initFwHandler_lpl_only(self):
        """Test initFwHandler with LPL only mechanism"""
        # Create a new handler to test initFwHandler
        handler = object.__new__(CdbFwHandler)
        super(CdbFwHandler, handler).__init__(self.reader, self.writer, self.mem_map)
        handler.start_payload_size = 0
        handler.is_lpl_only = False
        handler.rw_length_ext = 0
        
        handler.send_cmd = MagicMock(return_value=True)
        handler.read_reply = MagicMock(return_value={
            cdb_consts.CDB_START_CMD_PAYLOAD_SIZE: 64,
            cdb_consts.CDB_WRITE_MECHANISM: "LPL",
            cdb_consts.CDB_READ_WRITE_LENGTH_EXT: 1000
        })
        
        result = handler.initFwHandler()
        assert result == True

    def test_initFwHandler_epl_mechanism(self):
        """Test initFwHandler with EPL mechanism"""
        # Create a new handler to test initFwHandler
        handler = object.__new__(CdbFwHandler)
        super(CdbFwHandler, handler).__init__(self.reader, self.writer, self.mem_map)
        handler.start_payload_size = 0
        handler.is_lpl_only = False
        handler.rw_length_ext = 0
        
        handler.send_cmd = MagicMock(return_value=True)
        handler.read_reply = MagicMock(return_value={
            cdb_consts.CDB_START_CMD_PAYLOAD_SIZE: 256,
            cdb_consts.CDB_WRITE_MECHANISM: "EPL",
            cdb_consts.CDB_READ_WRITE_LENGTH_EXT: 800.0
        })

        result = handler.initFwHandler()
        assert result == True
        assert isinstance(handler.rw_length_ext, int)
        assert handler.rw_length_ext == 808

    @pytest.mark.parametrize("max_pages_epl,rw_len_ext,expected_block_size", [
        (1, 112, 128),
        (2, 112, 256),
        (3, 112, 384),
        (4, 112, 512),
        (4, 2040, 512),
        (5, 112, 1024),
        (6, 112, 1536),
        (7, 112, 2048),
        (7, 2040, 2048),
    ])
    def test_initFwHandler_epl_uses_cdb_max_pages_epl(self, max_pages_epl, rw_len_ext, expected_block_size):
        """Test EPL block size is derived from Page 01h:163[3:0] (CdbMaxPagesEPL)"""
        handler = object.__new__(CdbFwHandler)
        CdbCmdHandler.__init__(handler, self.reader, self.writer, self.mem_map)
        handler.start_payload_size = 0
        handler.is_lpl_only = False
        handler.rw_length_ext = 0

        handler.send_cmd = MagicMock(return_value=True)
        handler.read_reply = MagicMock(return_value={
            cdb_consts.CDB_START_CMD_PAYLOAD_SIZE: 0,
            cdb_consts.CDB_WRITE_MECHANISM: "LPL and EPL",
            cdb_consts.CDB_READ_WRITE_LENGTH_EXT: rw_len_ext,
        })
        handler.read = MagicMock(return_value=max_pages_epl)

        assert handler.initFwHandler() is True
        assert handler.is_lpl_only is False
        assert handler.rw_length_ext == expected_block_size

    def test_initFwHandler_zero_epl_pages_falls_back_to_lpl(self):
        """Test CdbMaxPagesEPL=0 with 'LPL and EPL' falls back to LPL mode"""
        handler = object.__new__(CdbFwHandler)
        CdbCmdHandler.__init__(handler, self.reader, self.writer, self.mem_map)
        handler.start_payload_size = 0
        handler.is_lpl_only = False
        handler.rw_length_ext = 0

        handler.send_cmd = MagicMock(return_value=True)
        handler.read_reply = MagicMock(return_value={
            cdb_consts.CDB_START_CMD_PAYLOAD_SIZE: 0,
            cdb_consts.CDB_WRITE_MECHANISM: "LPL and EPL",
            cdb_consts.CDB_READ_WRITE_LENGTH_EXT: 112,
        })
        handler.read = MagicMock(return_value=0)

        assert handler.initFwHandler() is True
        assert handler.is_lpl_only is True
        assert handler.rw_length_ext == cdb_consts.LPL_MAX_PAYLOAD_SIZE

    def test_initFwHandler_epl_only_zero_epl_pages_fails(self):
        """Test EPL-only module reporting CdbMaxPagesEPL=0 fails initialization"""
        handler = object.__new__(CdbFwHandler)
        CdbCmdHandler.__init__(handler, self.reader, self.writer, self.mem_map)
        handler.start_payload_size = 0
        handler.is_lpl_only = False
        handler.rw_length_ext = 0
        handler.max_write_length = 0

        handler.send_cmd = MagicMock(return_value=True)
        handler.read_reply = MagicMock(return_value={
            cdb_consts.CDB_START_CMD_PAYLOAD_SIZE: 0,
            cdb_consts.CDB_WRITE_MECHANISM: "EPL",
            cdb_consts.CDB_READ_WRITE_LENGTH_EXT: 112,
        })
        handler.read = MagicMock(return_value=0)

        assert handler.initFwHandler() is False

    @pytest.mark.parametrize("bad_value", [None, 8, 15])
    def test_initFwHandler_epl_fallback_on_unrecognized_max_pages(self, bad_value):
        """Test unreadable or reserved CdbMaxPagesEPL falls back to ReadWriteLengthExt"""
        handler = object.__new__(CdbFwHandler)
        CdbCmdHandler.__init__(handler, self.reader, self.writer, self.mem_map)
        handler.start_payload_size = 0
        handler.is_lpl_only = False
        handler.rw_length_ext = 0

        handler.send_cmd = MagicMock(return_value=True)
        handler.read_reply = MagicMock(return_value={
            cdb_consts.CDB_START_CMD_PAYLOAD_SIZE: 0,
            cdb_consts.CDB_WRITE_MECHANISM: "EPL",
            cdb_consts.CDB_READ_WRITE_LENGTH_EXT: 112,
        })
        handler.read = MagicMock(return_value=bad_value)

        assert handler.initFwHandler() is True
        assert handler.is_lpl_only is False
        assert handler.rw_length_ext == 120

    def test_initFwHandler_epl_with_real_cdb_mem_map(self):
        """Test CdbMemMap reads Page 01h:163[3:0] and sizes EPL to 2048B despite 120B ReadWriteLengthExt"""
        from sonic_platform_base.sonic_xcvr.codes.public.cdb import CdbCodes
        from sonic_platform_base.sonic_xcvr.mem_maps.public.cmis.cdb import CdbMemMap

        mem_map = CdbMemMap(CdbCodes())
        page01_163_offset = mem_map.get_field(cdb_consts.CDB_MAX_PAGES_EPL).get_offset()

        def fake_reader(offset, size):
            if offset == page01_163_offset and size == 1:
                return b"\x67"
            return None

        handler = object.__new__(CdbFwHandler)
        CdbCmdHandler.__init__(handler, fake_reader, self.writer, mem_map)
        handler.start_payload_size = 0
        handler.is_lpl_only = False
        handler.rw_length_ext = 0

        handler.send_cmd = MagicMock(return_value=True)
        handler.read_reply = MagicMock(return_value={
            cdb_consts.CDB_START_CMD_PAYLOAD_SIZE: 0,
            cdb_consts.CDB_WRITE_MECHANISM: CdbCodes.CDB_WRITE_METHOD[0x11],
            cdb_consts.CDB_READ_WRITE_LENGTH_EXT: 112,
        })

        assert handler.initFwHandler() is True
        assert handler.is_lpl_only is False
        assert handler.rw_length_ext == 2048
        assert handler.max_write_length == 120

    def test_write_epl_pages_enforces_transaction_limit_for_2048_block(self):
        """Test 2048B EPL block stages all bytes across pages A0h-AFh with every write <= 120B"""
        from sonic_platform_base.sonic_xcvr.codes.public.cdb import CdbCodes
        from sonic_platform_base.sonic_xcvr.mem_maps.public.cmis.cdb import CdbMemMap

        mem_map = CdbMemMap(CdbCodes())
        page01_163_offset = mem_map.get_field(cdb_consts.CDB_MAX_PAGES_EPL).get_offset()
        staged = {}
        write_sizes = []

        def fake_reader(offset, size):
            if offset == page01_163_offset and size == 1:
                return b"\x67"
            return None

        def strict_writer(offset, size, data):
            assert size == len(data)
            assert size <= 120, f"Write size {size} exceeds 120-byte module limit"
            page_start = (offset // cdb_consts.PAGE_SIZE) * cdb_consts.PAGE_SIZE
            assert offset + size <= page_start + cdb_consts.PAGE_SIZE, "Write crossed page boundary"
            write_sizes.append(size)
            for idx, byte in enumerate(data):
                staged[offset + idx] = byte
            return True

        handler = object.__new__(CdbFwHandler)
        CdbCmdHandler.__init__(handler, fake_reader, strict_writer, mem_map)
        handler.start_payload_size = 0
        handler.is_lpl_only = False
        handler.rw_length_ext = 0
        handler.max_write_length = 0

        handler.send_cmd = MagicMock(return_value=True)
        handler.read_reply = MagicMock(return_value={
            cdb_consts.CDB_START_CMD_PAYLOAD_SIZE: 0,
            cdb_consts.CDB_WRITE_MECHANISM: CdbCodes.CDB_WRITE_METHOD[0x11],
            cdb_consts.CDB_READ_WRITE_LENGTH_EXT: 112,
        })

        assert handler.initFwHandler() is True
        assert handler.rw_length_ext == 2048
        assert handler.max_write_length == 120

        payload = bytes((i * 37) & 0xFF for i in range(2048))
        handler.write_epl_pages(payload)

        assert len(write_sizes) == 32
        assert max(write_sizes) == 120
        for page_idx in range(16):
            page_base = ((cdb_consts.EPL_PAGE + page_idx) * cdb_consts.PAGE_SIZE) + 128
            page_bytes = bytes(staged[page_base + off] for off in range(cdb_consts.PAGE_SIZE))
            assert page_bytes == payload[page_idx * 128 : (page_idx + 1) * 128]

    @pytest.mark.parametrize("write_mechanism", ["None", "Unknown"])
    def test_initFwHandler_unsupported_write_mechanism_preserves_readonly(self, write_mechanism):
        """Test WriteMechanism=None/Unknown with CdbMaxPagesEPL=0 keeps read-only FW info working"""
        handler = object.__new__(CdbFwHandler)
        CdbCmdHandler.__init__(handler, self.reader, self.writer, self.mem_map)
        handler.start_payload_size = 0
        handler.is_lpl_only = False
        handler.is_write_supported = False
        handler.rw_length_ext = 0
        handler.max_write_length = 0

        fw_info_reply = {"version": "1.0.0"}
        handler.send_cmd = MagicMock(return_value=True)
        handler.read_reply = MagicMock(side_effect=[
            {
                cdb_consts.CDB_START_CMD_PAYLOAD_SIZE: 64,
                cdb_consts.CDB_WRITE_MECHANISM: write_mechanism,
                cdb_consts.CDB_READ_WRITE_LENGTH_EXT: 112,
            },
            fw_info_reply,
        ])
        handler.read = MagicMock(return_value=0)

        assert handler.initFwHandler() is True
        assert handler.is_write_supported is False
        assert handler.rw_length_ext == 0
        assert handler.get_fw_mgmt_features() is None
        assert handler.get_firmware_info() == fw_info_reply
        assert handler.download_fw_image("/path/to/firmware.bin") == (False, 0)

    def test_write_epl_pages_clamps_explicit_max_write_length(self):
        """Test explicit max_write_length larger than module limit is clamped to self.max_write_length"""
        self.handler.max_write_length = 120
        self.handler.write_raw = MagicMock(return_value=True)

        data = b'X' * cdb_consts.PAGE_SIZE
        self.handler.write_epl_pages(data, max_write_length=128)
        sizes = [c[0][1] for c in self.handler.write_raw.call_args_list]
        assert sizes == [120, 8]

        self.handler.write_raw.reset_mock()
        self.handler.write_epl_pages(data, max_write_length=64)
        sizes = [c[0][1] for c in self.handler.write_raw.call_args_list]
        assert sizes == [64, 64]

    def test_write_epl_pages_rejects_oversized_block_before_writing(self):
        """Test write_epl_pages rejects payload exceeding module EPL capacity before touching writer"""
        self.handler.is_write_supported = True
        self.handler.is_lpl_only = False
        self.handler.rw_length_ext = 128
        self.handler.max_write_length = 120
        self.handler.write_raw = MagicMock(return_value=True)

        with pytest.raises(ValueError, match="exceeds module EPL payload limit 128"):
            self.handler.write_epl_pages(b'X' * 129)
        self.handler.write_raw.assert_not_called()

        self.handler.is_lpl_only = True
        with pytest.raises(ValueError, match="Module does not support EPL writes"):
            self.handler.write_epl_pages(b'X' * 64)
        self.handler.write_raw.assert_not_called()

    @patch("builtins.open", new_callable=mock_open)
    def test_download_fw_image_epl_pages_ioerror_aborts(self, mock_file):
        """Test download_fw_image catches IOError from write_epl_pages and aborts"""
        mock_file.return_value.read.side_effect = [b"D" * 128]
        self.handler.start_payload_size = 0
        self.handler.rw_length_ext = 128
        self.handler.is_lpl_only = False
        self.handler.write_epl_pages = MagicMock(side_effect=IOError("Failed to write EPL page 0xA0"))
        self.handler.abort_fw_download = MagicMock(return_value=True)

        result, bytes_written = self.handler.download_fw_image("/path/to/firmware.bin")
        assert result is False
        assert bytes_written == 0
        self.handler.abort_fw_download.assert_called_once()

    def test_get_fw_mgmt_features_none(self):
        """Test get_fw_mgmt_features returns None when both sizes are 0"""
        self.handler.start_payload_size = 0
        self.handler.rw_length_ext = 0
        result = self.handler.get_fw_mgmt_features()
        assert result is None

    def test_get_fw_mgmt_features_valid(self):
        """Test get_fw_mgmt_features returns tuple when initialized"""
        self.handler.start_payload_size = 112
        self.handler.rw_length_ext = 2048
        self.handler.is_lpl_only = True
        self.handler.is_abort_supported = True
        result = self.handler.get_fw_mgmt_features()
        assert result == (112, 2048, True, True)
    
    def test_get_firmware_info_success(self):
        """Test successful get_firmware_info"""
        expected_reply = {"version": "1.0.0", "build": "12345"}
        self.handler.send_cmd = MagicMock(return_value=True)
        self.handler.read_reply = MagicMock(return_value=expected_reply)
        
        result = self.handler.get_firmware_info()
        
        assert result == expected_reply
        self.handler.send_cmd.assert_called_once_with(cdb_consts.CDB_GET_FIRMWARE_INFO_CMD)
        self.handler.read_reply.assert_called_once_with(cdb_consts.CDB_GET_FIRMWARE_INFO_CMD)
    
    def test_get_firmware_info_send_failure(self):
        """Test get_firmware_info when send_cmd fails"""
        self.handler.send_cmd = MagicMock(return_value=False)
        
        result = self.handler.get_firmware_info()
        
        assert result == False
        self.handler.send_cmd.assert_called_once_with(cdb_consts.CDB_GET_FIRMWARE_INFO_CMD)
    
    @patch("builtins.open", new_callable=mock_open, read_data=b"A" * 512)
    def test_start_fw_download_success(self, mock_file):
        """Test successful start_fw_download"""
        self.handler.start_payload_size = 128
        self.handler.send_cmd = MagicMock(return_value=True)
        
        # Mock the file operations
        mock_file.return_value.seek.return_value = None
        mock_file.return_value.tell.return_value = 512  # Mock file size
        
        result = self.handler.start_fw_download("/path/to/firmware.bin")
        
        assert result == True
        mock_file.assert_called_once_with("/path/to/firmware.bin", 'rb')
        self.handler.send_cmd.assert_called_once()
        
        # Verify payload
        call_args = self.handler.send_cmd.call_args
        payload = call_args[0][1]
        assert payload["imgsize"] == 512
        assert payload["imghdr"] == b"A" * 128
        
    @patch("builtins.open", new_callable=mock_open, read_data=b"A" * 512)
    def test_start_fw_download_no_header(self, mock_file):
        """Test start_fw_download with no header required"""
        self.handler.start_payload_size = 0
        self.handler.send_cmd = MagicMock(return_value=True)
        
        # Mock the file operations
        mock_file.return_value.seek.return_value = None
        mock_file.return_value.tell.return_value = 512  # Mock file size
        
        result = self.handler.start_fw_download("/path/to/firmware.bin")
        
        assert result == True
        # Verify payload has None for header
        call_args = self.handler.send_cmd.call_args
        payload = call_args[0][1]
        assert payload["imgsize"] == 512
        assert payload["imghdr"] == b''    
    
    @patch("builtins.open", new_callable=mock_open, read_data=b"A" * 50)
    def test_start_fw_download_file_too_small(self, mock_file):
        """Test start_fw_download with file too small for header"""
        self.handler.start_payload_size = 128
        
        # Mock the file operations
        mock_file.return_value.seek.return_value = None
        mock_file.return_value.tell.return_value = 50  # Mock file size
        
        with pytest.raises(ValueError, match="Firmware image file is too small"):
            self.handler.start_fw_download("/path/to/firmware.bin")
    
    def test_run_fw_image_default_params(self):
        """Test run_fw_image with default parameters"""
        self.handler.send_cmd = MagicMock(return_value=True)
        
        result = self.handler.run_fw_image()
        
        assert result == True
        self.handler.send_cmd.assert_called_once_with(
            cdb_consts.CDB_RUN_FIRMWARE_IMAGE_CMD,
            {"runmode": 0x0, "delay": 512},
            timeout=cdb_consts.CDB_RUN_FIRMWARE_CMD_TIMEOUT
        )
    
    def test_run_fw_image_custom_params(self):
        """Test run_fw_image with custom parameters"""
        self.handler.send_cmd = MagicMock(return_value=True)
        
        result = self.handler.run_fw_image(runmode=0x2, resetdelay=5)
        
        assert result == True
        self.handler.send_cmd.assert_called_once_with(
            cdb_consts.CDB_RUN_FIRMWARE_IMAGE_CMD,
            {"runmode": 0x2, "delay": 5},
            timeout=cdb_consts.CDB_RUN_FIRMWARE_CMD_TIMEOUT
        )
    
    def test_complete_fw_download(self):
        """Test complete_fw_download"""
        self.handler.send_cmd = MagicMock(return_value=True)
        self.handler.timeout_complete = 20000
        
        result = self.handler.complete_fw_download()
        
        assert result == True
        self.handler.send_cmd.assert_called_once_with(cdb_consts.CDB_COMPLETE_FIRMWARE_DOWNLOAD_CMD,
                            timeout=self.handler.timeout_complete)
    
    def test_commit_fw_image(self):
        """Test commit_fw_image"""
        self.handler.send_cmd = MagicMock(return_value=True)
        
        result = self.handler.commit_fw_image()
        
        assert result == True
        self.handler.send_cmd.assert_called_once_with(cdb_consts.CDB_COMMIT_FIRMWARE_IMAGE_CMD)
    
    def test_abort_fw_download(self):
        """Test abort_fw_download"""
        self.handler.send_cmd = MagicMock(return_value=True)
        self.handler.timeout_abort = 5080
        
        result = self.handler.abort_fw_download()
        
        assert result == True
        self.handler.send_cmd.assert_called_once_with(cdb_consts.CDB_ABORT_FIRMWARE_DOWNLOAD_CMD,
                            timeout=self.handler.timeout_abort)
    
    @patch("builtins.open", new_callable=mock_open)
    def test_download_fw_image_lpl_success(self, mock_file):
        """Test successful download_fw_image with LPL only"""
        # Setup file content
        file_data = b"H" * 128 + b"D" * 1024  # Header + Data
        mock_file.return_value.read.side_effect = [
            b"H" * 128,  # Header read
            b"D" * 1024,  # First data chunk
            b""  # EOF
        ]
        
        self.handler.start_payload_size = 128
        self.handler.rw_length_ext = 1024
        self.handler.is_lpl_only = True
        self.handler.write_lpl_block = MagicMock(return_value=True)
        
        result, bytes_written = self.handler.download_fw_image("/path/to/firmware.bin")
        
        assert result == True
        assert bytes_written == 1024
        self.handler.write_lpl_block.assert_called_once_with(0, b"D" * 1024, timeout=self.handler.timeout_write)
    
    @patch("builtins.open", new_callable=mock_open)
    def test_download_fw_image_epl_success(self, mock_file):
        """Test successful download_fw_image with EPL"""
        # Setup file content
        mock_file.return_value.read.side_effect = [
            b"H" * 256,  # Header read
            b"D" * 2048,  # First data chunk
            b"E" * 1024,  # Second data chunk
            b""  # EOF
        ]
        
        self.handler.start_payload_size = 256
        self.handler.rw_length_ext = 2048
        self.handler.is_lpl_only = False
        self.handler.write_epl_pages = MagicMock(return_value=True)
        self.handler.write_epl_block = MagicMock(return_value=True)
        
        result, bytes_written = self.handler.download_fw_image("/path/to/firmware.bin")
        
        assert result == True
        assert bytes_written == 3072  # 2048 + 1024
        assert self.handler.write_epl_pages.call_count == 2
        assert self.handler.write_epl_block.call_count == 2
        
        # Verify calls
        calls = self.handler.write_epl_block.call_args_list
        assert calls[0] == call(0, b"D" * 2048, timeout=self.handler.timeout_write)
        assert calls[1] == call(2048, b"E" * 1024, timeout=self.handler.timeout_write)
    
    @patch("builtins.open", new_callable=mock_open)
    def test_download_fw_image_no_header(self, mock_file):
        """Test download_fw_image with no header required"""
        mock_file.return_value.read.side_effect = [
            b"D" * 512,  # Data chunk
            b""  # EOF
        ]
        
        self.handler.start_payload_size = 0
        self.handler.rw_length_ext = 1024
        self.handler.is_lpl_only = True
        self.handler.write_lpl_block = MagicMock(return_value=True)
        
        result, bytes_written = self.handler.download_fw_image("/path/to/firmware.bin")
        
        assert result == True
        assert bytes_written == 512
    
    @patch("builtins.open", new_callable=mock_open)
    def test_download_fw_image_epl_write_failure(self, mock_file):
        """Test download_fw_image with EPL write failure"""
        mock_file.return_value.read.side_effect = [
            b"H" * 128,  # Header
            b"D" * 1024,  # Data
        ]
        
        self.handler.start_payload_size = 128
        self.handler.rw_length_ext = 1024
        self.handler.is_lpl_only = False
        self.handler.write_epl_pages = MagicMock(return_value=True)
        self.handler.write_epl_block = MagicMock(return_value=False)
        
        result, bytes_written = self.handler.download_fw_image("/path/to/firmware.bin")
        
        assert result == False
        assert bytes_written == 0
    
    def test_download_fw_image_file_not_found(self):
        """Test download_fw_image with file not found"""
        with patch("builtins.open", side_effect=FileNotFoundError()):
            result, bytes_written = self.handler.download_fw_image("/nonexistent/file.bin")
            
            assert result == False
            assert bytes_written == 0
    
    @patch("builtins.open", new_callable=mock_open, read_data=b"A" * 50)
    def test_download_fw_image_file_too_small(self, mock_file):
        """Test download_fw_image with file too small for header"""
        self.handler.start_payload_size = 128
        
        result, bytes_written = self.handler.download_fw_image("/path/to/firmware.bin")
        
        assert result == False
        assert bytes_written == 0
    
    @patch("builtins.open", new_callable=mock_open)
    def test_download_fw_image_generic_exception(self, mock_file):
        """Test download_fw_image with generic exception"""
        mock_file.return_value.read.side_effect = Exception("Test exception")
        self.handler.abort_fw_download = MagicMock(return_value=True)
        
        result, bytes_written = self.handler.download_fw_image("/path/to/firmware.bin")
        
        assert result == False
        assert bytes_written == 0
        self.handler.abort_fw_download.assert_called_once()
    
    @patch("builtins.open", new_callable=mock_open)
    def test_download_fw_image_multiple_chunks(self, mock_file):
        """Test download_fw_image with multiple data chunks"""
        # Setup multiple chunks
        mock_file.return_value.read.side_effect = [
            b"H" * 64,   # Header
            b"A" * 512,  # Chunk 1
            b"B" * 512,  # Chunk 2
            b"C" * 256,  # Chunk 3 (partial)
            b""          # EOF
        ]
        
        self.handler.start_payload_size = 64
        self.handler.rw_length_ext = 512
        self.handler.is_lpl_only = True
        self.handler.write_lpl_block = MagicMock(return_value=True)
        
        result, bytes_written = self.handler.download_fw_image("/path/to/firmware.bin")
        
        assert result == True
        assert bytes_written == 1280  # 512 + 512 + 256
        assert self.handler.write_lpl_block.call_count == 3
        
        # Verify calls
        calls = self.handler.write_lpl_block.call_args_list
        assert calls[0] == call(0, b"A" * 512, timeout=self.handler.timeout_write)
        assert calls[1] == call(512, b"B" * 512, timeout=self.handler.timeout_write)
        assert calls[2] == call(1024, b"C" * 256, timeout=self.handler.timeout_write)
    
    def test_download_fw_image_empty_file_with_header(self):
        """Test download_fw_image with empty file when header is required"""
        with patch("builtins.open", mock_open(read_data=b"")):
            self.handler.start_payload_size = 128
            
            result, bytes_written = self.handler.download_fw_image("/path/to/empty.bin")
            
            assert result == False
            assert bytes_written == 0
    
    def test_download_fw_image_empty_file_no_header(self):
        """Test download_fw_image with empty file when no header required"""
        with patch("builtins.open", mock_open(read_data=b"")):
            self.handler.start_payload_size = 0
            
            result, bytes_written = self.handler.download_fw_image("/path/to/empty.bin")
            
            assert result == True
            assert bytes_written == 0


# Integration tests
class TestCdbFwHandlerIntegration:
    """Integration tests for CdbFwHandler"""
    
    @patch("builtins.open", new_callable=mock_open)
    def test_full_firmware_update_flow_lpl(self, mock_file):
        """Test complete firmware update flow with LPL"""
        # Setup
        reader = MagicMock()
        writer = MagicMock()
        mem_map = MagicMock()

        # Mock successful initialization
        with patch.object(CdbFwHandler, 'send_cmd', return_value=True):
            with patch.object(CdbFwHandler, 'read_reply', return_value={
                cdb_consts.CDB_START_CMD_PAYLOAD_SIZE: 64,
                cdb_consts.CDB_WRITE_MECHANISM: "LPL",
                cdb_consts.CDB_READ_WRITE_LENGTH_EXT: 240
            }):
                handler = CdbFwHandler(reader, writer, mem_map)
        
        # Setup file content and operations for start_fw_download
        mock_file.return_value.read.side_effect = [
            b"H" * 64,   # Header for start
            b"H" * 64,   # Header for download
            b"D" * 248,  # Data chunk
            b""          # EOF
        ]
        mock_file.return_value.seek.return_value = None
        mock_file.return_value.tell.return_value = 312  # 64 + 248
        
        # Mock methods
        handler.send_cmd = MagicMock(return_value=True)
        handler.write_lpl_block = MagicMock(return_value=True)
        
        # Execute full flow
        assert handler.start_fw_download("/path/to/fw.bin") == True
        result, bytes_written = handler.download_fw_image("/path/to/fw.bin")
        print(f"Download result: {result}, Bytes written: {bytes_written}")
        assert handler.complete_fw_download() == True
        assert handler.run_fw_image() == True
        assert handler.commit_fw_image() == True
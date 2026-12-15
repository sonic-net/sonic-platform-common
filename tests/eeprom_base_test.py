import os
import pytest
from unittest import mock
from unittest.mock import patch, MagicMock, mock_open
from sonic_platform_base.sonic_eeprom import eeprom_base, eeprom_tlvinfo
EEPROM_SYMLINK = "vpd_info"
EEPROM_HEX_FILE = "syseeprom.hex"
TEST_PATH = os.path.dirname(os.path.abspath(__file__))
EEPROM_HEX_FILE_FULL_PATH = os.path.join(TEST_PATH, EEPROM_HEX_FILE)
EEPROM_SYMLINK_FULL_PATH = os.path.join(TEST_PATH, EEPROM_SYMLINK)


class TestEepromTlvinfo:

    @classmethod
    def setup_class(cls):
        """
        Use a HEX file to generate a mock eeprom, the decoded content of the eeprom is like below:

        TlvInfo Header:
            Id String:    TlvInfo
            Version:      1
            Total Length: 527
        TLV Name             Code Len Value
        -------------------- ---- --- -----
        Product Name         0x21  64 MSN2700
        Part Number          0x22  20 MSN2700-CS2FO
        Serial Number        0x23  24 MT1623X09522
        Base MAC Address     0x24   6 7C:FE:90:F5:36:40
        Manufacture Date     0x25  19 06/10/2016 01:57:31
        Device Version       0x26   1 0
        MAC Addresses        0x2A   2 128
        Manufacturer         0x2B   8 Mellanox
        Platform Name        0x28  18 x86_64-mlnx_x86-r0
        ONIE Version         0x29  21 2018.05-5.2.0004-9600
        CRC-32               0xFE   4 0x89D74C56

        """
        if not os.path.exists(os.path.dirname(EEPROM_HEX_FILE_FULL_PATH)):
            assert False, "File {} is not exist".format(EEPROM_HEX_FILE_FULL_PATH)
        with open(EEPROM_HEX_FILE_FULL_PATH) as source:
            payload = bytes.fromhex(source.read())
        with open(EEPROM_SYMLINK_FULL_PATH, 'wb') as output:
            output.write(payload)
    
    @classmethod
    def teardown_class(cls):
        # Remove the mock eeprom after test
        if os.path.exists(EEPROM_SYMLINK_FULL_PATH):
            os.remove(EEPROM_SYMLINK_FULL_PATH)

    def test_eeprom_tlvinfo_read_api(self):
        # Test using the api to fetch Base MAC, Switch Addr Range, Model,
        # Serial Number and Part Number.
        eeprom_class = eeprom_tlvinfo.TlvInfoDecoder(EEPROM_SYMLINK_FULL_PATH, 0, '', True)
        eeprom = eeprom_class.read_eeprom()
        eeprom_class.decode_eeprom(eeprom)
        assert(eeprom_class.base_mac_addr(eeprom).rstrip('\0') == '7C:FE:90:F5:36:40')
        assert(eeprom_class.switchaddrrange(eeprom).rstrip('\0') == '128')
        assert(eeprom_class.modelstr(eeprom).rstrip('\0') == 'MSN2700')
        assert(eeprom_class.serial_number_str(eeprom).rstrip('\0') == 'MT1623X09522')
        assert(eeprom_class.part_number_str(eeprom).rstrip('\0') == 'MSN2700-CS2FO')

    def test_eeprom_tlvinfo_get_tlv_field(self):
        # Test getting fields by field code
        eeprom_class = eeprom_tlvinfo.TlvInfoDecoder(EEPROM_SYMLINK_FULL_PATH, 0, '', True)
        eeprom = eeprom_class.read_eeprom()
        (is_valid, t) = eeprom_class.get_tlv_field(eeprom, eeprom_class._TLV_CODE_MANUF_DATE)
        assert(is_valid and t[2].decode("ascii").rstrip('\0') == '06/10/2016 01:57:31')

        (is_valid, t) = eeprom_class.get_tlv_field(eeprom, eeprom_class._TLV_CODE_MANUF_NAME)
        assert(is_valid and t[2].decode("ascii").rstrip('\0') == 'Mellanox')

        (is_valid, t) = eeprom_class.get_tlv_field(eeprom, eeprom_class._TLV_CODE_PLATFORM_NAME)
        assert(is_valid and t[2].decode("ascii").rstrip('\0') == 'x86_64-mlnx_x86-r0')

        (is_valid, t) = eeprom_class.get_tlv_field(eeprom, eeprom_class._TLV_CODE_ONIE_VERSION)
        assert(is_valid and t[2].decode("ascii").rstrip('\0') == '2018.05-5.2.0004-9600')

        (is_valid, t) = eeprom_class.get_tlv_field(eeprom, 0xFF)
        assert(not is_valid)

    def test_eeprom_tlvinfo_set_eeprom(self):
        eeprom_class = eeprom_tlvinfo.TlvInfoDecoder(EEPROM_SYMLINK_FULL_PATH, 0, '', True)
        eeprom = eeprom_class.read_eeprom()

        # Test updating existing fields
        eeprom_new = eeprom_class.set_eeprom(eeprom, ['0x21 = MSN3700'])
        (is_valid, t) = eeprom_class.get_tlv_field(eeprom_new, 0x21)
        assert(is_valid and t[2].decode("ascii").rstrip('\0') == 'MSN3700')

        eeprom_new = eeprom_class.set_eeprom(eeprom, ['0x22 = MSN3700-CS2FO'])
        (is_valid, t) = eeprom_class.get_tlv_field(eeprom_new, 0x22)
        assert(is_valid and t[2].decode("ascii").rstrip('\0') == 'MSN3700-CS2FO')

        eeprom_new = eeprom_class.set_eeprom(eeprom, ['0x23 = MT1234567890'])
        (is_valid, t) = eeprom_class.get_tlv_field(eeprom_new, 0x23)
        assert(is_valid and t[2].decode("ascii").rstrip('\0') == 'MT1234567890')

        eeprom_new = eeprom_class.set_eeprom(eeprom, ['0x24 = FF:FF:FF:FF:FF:FF'])
        assert(eeprom_class.base_mac_addr(eeprom_new).rstrip('\0') == 'FF:FF:FF:FF:FF:FF')

        eeprom_new = eeprom_class.set_eeprom(eeprom, ['0x25 = 11/11/1111 11:11:11'])
        (is_valid, t) = eeprom_class.get_tlv_field(eeprom_new, 0x25)
        assert(is_valid and t[2].decode("ascii").rstrip('\0') == '11/11/1111 11:11:11')

        eeprom_new = eeprom_class.set_eeprom(eeprom, ['0x26 = 11'])
        (is_valid, t) = eeprom_class.get_tlv_field(eeprom_new, 0x26)
        assert(is_valid and str(ord(t[2])) == '11')

        eeprom_new = eeprom_class.set_eeprom(eeprom, ['0x2A = 129'])
        assert(eeprom_class.switchaddrrange(eeprom_new).rstrip('\0') == '129')

        eeprom_new = eeprom_class.set_eeprom(eeprom, ['0x2B = Nvidia'])
        (is_valid, t) = eeprom_class.get_tlv_field(eeprom_new, 0x2B)
        assert(is_valid and t[2].decode("ascii").rstrip('\0') == 'Nvidia')

        eeprom_new = eeprom_class.set_eeprom(eeprom, ['0x28 = x86_64-nvidia_x86-r0'])
        (is_valid, t) = eeprom_class.get_tlv_field(eeprom_new, 0x28)
        assert(is_valid and t[2].decode("ascii").rstrip('\0') == 'x86_64-nvidia_x86-r0')

        eeprom_new = eeprom_class.set_eeprom(eeprom, ['0x29 = 2022.05-5.2.0004-115200'])
        (is_valid, t) = eeprom_class.get_tlv_field(eeprom_new, 0x29)
        assert(is_valid and t[2].decode("ascii").rstrip('\0') == '2022.05-5.2.0004-115200')

        # Test adding none-existing fields
        (is_valid, t) = eeprom_class.get_tlv_field(eeprom_new, 0x27)
        assert(not is_valid)
        eeprom_new = eeprom_class.set_eeprom(eeprom, ['0x27 = B2'])
        (is_valid, t) = eeprom_class.get_tlv_field(eeprom_new, 0x27)
        assert(is_valid and t[2].decode("ascii").rstrip('\0') == 'B2')

        (is_valid, t) = eeprom_class.get_tlv_field(eeprom_new, 0x2F)
        assert(not is_valid)
        eeprom_new = eeprom_class.set_eeprom(eeprom, ['0x2F = service_tag'])
        (is_valid, t) = eeprom_class.get_tlv_field(eeprom_new, 0x2F)
        assert(is_valid and t[2].decode("ascii").rstrip('\0') == 'service_tag')

        (is_valid, t) = eeprom_class.get_tlv_field(eeprom_new, 0x2C)
        assert(not is_valid)
        eeprom_new = eeprom_class.set_eeprom(eeprom, ['0x2C = CN'])
        (is_valid, t) = eeprom_class.get_tlv_field(eeprom_new, 0x2C)
        assert(is_valid and t[2].decode("ascii").rstrip('\0') == 'CN')

        (is_valid, t) = eeprom_class.get_tlv_field(eeprom_new, 0x2D)
        assert(not is_valid)
        eeprom_new = eeprom_class.set_eeprom(eeprom, ['0x2D = NVDIA'])
        (is_valid, t) = eeprom_class.get_tlv_field(eeprom_new, 0x2D)
        assert(is_valid and t[2].decode("ascii").rstrip('\0') == 'NVDIA')

        (is_valid, t) = eeprom_class.get_tlv_field(eeprom_new, 0x2E)
        assert(not is_valid)
        eeprom_new = eeprom_class.set_eeprom(eeprom, ['0x2E = A2'])
        (is_valid, t) = eeprom_class.get_tlv_field(eeprom_new, 0x2E)
        assert(is_valid and t[2].decode("ascii").rstrip('\0') == 'A2')

        # Test adding invalid field
        (is_valid, t) = eeprom_class.get_tlv_field(eeprom_new, 0x20)
        assert(not is_valid)
        with mock.patch('sys.exit') as exit_mock:
            eeprom_new = eeprom_class.set_eeprom(eeprom, ['0x20 = Invalid'])
            assert exit_mock.called

    def test_eeprom_tlvinfo_update_eeprom_db(self):
        eeprom_class = eeprom_tlvinfo.TlvInfoDecoder(EEPROM_SYMLINK_FULL_PATH, 0, '', True)
        eeprom = eeprom_class.read_eeprom()
        eeprom_class._state_db = mock.MagicMock()
        writer = mock.MagicMock()
        writer.hmset.return_value = True
        with mock.patch('swsscommon.swsscommon.SonicV2Connector', return_value=writer) as connector:
            assert 0 == eeprom_class.update_eeprom_db(eeprom)
        connector.assert_called_once_with(use_unix_socket_path=True, authenticate=True)
        writer.connect.assert_called_once_with(writer.STATE_DB, retry_on=False)
        eeprom_class._state_db.hmset.assert_not_called()

        # Keep the value-conversion regression on the visitor's owned writer.
        assert writer.hmset.call_count > 0
        for call in writer.hmset.call_args_list:
            fvs = call.args[2]
            for field, value in fvs.items():
                assert isinstance(value, str), \
                    "hmset value for {!r} is {!r}, expected str".format(field, value)

    def test_eeprom_tlvinfo_read_eeprom_db(self):
        # Test reading from DB by mocking the STATE_DB connector get.
        # SonicV2Connector.get() returns a decoded str (not bytes), so the
        # side_effect returns field-specific decoded values (including a
        # trailing-NUL value that _redis_hget must strip, and None for a
        # missing field) rather than a constant, and the connector calls are
        # asserted below.
        eeprom_class = eeprom_tlvinfo.TlvInfoDecoder(EEPROM_SYMLINK_FULL_PATH, 0, '', True)

        state_db = mock.MagicMock()
        state_db.STATE_DB = 'STATE_DB'
        db_values = {
            ('EEPROM_INFO|State', 'Initialized'): '1',
            # Trailing NUL must be stripped by _redis_hget.rstrip('\0').
            ('EEPROM_INFO|TlvHeader', 'Version'): '1\x00',
            ('EEPROM_INFO|TlvHeader', 'Id String'): 'TlvInfo',
            ('EEPROM_INFO|TlvHeader', 'Total Length'): '170',
            ('EEPROM_INFO|Checksum', 'Valid'): '1',
        }

        def fake_get(db, key, field):
            # Only STATE_DB is expected; a missing field yields None so the
            # None-handling path (e.g. Num_vendor_ext -> ValueError/TypeError)
            # is exercised too.
            assert db == state_db.STATE_DB
            return db_values.get((key, field))

        state_db.get = mock.MagicMock(side_effect=fake_get)

        with mock.patch('swsscommon.swsscommon.SonicV2Connector', return_value=state_db) as connector:
            assert eeprom_class.read_eeprom_db() == 0
            assert eeprom_class.state_db is state_db
        connector.assert_called_once_with(use_unix_socket_path=True)
        state_db.connect.assert_called_once_with('STATE_DB', retry_on=False)

        # The Initialized gate and the header/checksum fields must have been
        # read from STATE_DB via the connector.
        state_db.get.assert_any_call(state_db.STATE_DB, 'EEPROM_INFO|State', 'Initialized')
        state_db.get.assert_any_call(state_db.STATE_DB, 'EEPROM_INFO|TlvHeader', 'Version')
        state_db.get.assert_any_call(state_db.STATE_DB, 'EEPROM_INFO|Checksum', 'Valid')
        # The trailing NUL on Version must be stripped before use.
        assert eeprom_class._redis_hget('EEPROM_INFO|TlvHeader', 'Version') == '1'
        # A field absent from the DB decodes to None (no NUL-strip on None).
        assert eeprom_class._redis_hget('EEPROM_INFO|TlvHeader', 'Missing') is None

class TestEepromDecoder(object):
    def setup(self):
        print("SETUP")

    @patch('builtins.print')
    @patch('sonic_platform_base.sonic_eeprom.eeprom_base.EepromDecoder.checksum_field_size', MagicMock(return_value=10))
    def test_encode_checksum_not_supported(self, mock_print):
        with pytest.raises(SystemExit) as e:
            eeprom = eeprom_base.EepromDecoder('path', 'format', 'start', 'status', 'readonly')
            eeprom.encode_checksum('crc')
        mock_print.assert_called_with('checksum type not yet supported')
        assert e.value.code == 1

    @patch('builtins.print')
    @patch('sonic_platform_base.sonic_eeprom.eeprom_base.EepromDecoder.checksum_type', MagicMock(return_value='dell-crc32'))
    def test_calculate_checksum_not_supported(self, mock_print):
        with pytest.raises(SystemExit) as e:
            eeprom = eeprom_base.EepromDecoder('path', 'format', 'start', 'status', 'readonly')
            eeprom.calculate_checksum('crc')
        mock_print.assert_called_with('checksum type not yet supported')
        assert e.value.code == 1

    @patch('builtins.print')
    def test_set_eeprom_invalid_field(self, mock_print):
        with pytest.raises(SystemExit) as e:
            eeprom = eeprom_base.EepromDecoder('path', ['format'], 'start', 'status', 'readonly')
            eeprom.set_eeprom('eeprom', ['0x20 = Invalid'])
        mock_print.assert_called_with("Error: invalid field '0x20'")
        assert e.value.code == 1

    @mock.patch("builtins.open", new_callable=mock.mock_open)
    @mock.patch("os.makedirs")
    @mock.patch("os.path.exists", return_value=False)
    @mock.patch("os.chmod")
    def test_write_cache(self, mock_chmod, mock_exists, mock_makedirs, mock_open):
        # Create an instance of TlvInfoDecoder with a mock cache_name
        eeprom_decoder = eeprom_tlvinfo.TlvInfoDecoder("/dev/null", 0, "", True)
        eeprom_decoder.cache_name = "/tmp/mock_cache"

        # Mock EEPROM data to write
        mock_eeprom_data = b"mock_eeprom_data"

        # Call the write_cache method
        eeprom_decoder.write_cache(mock_eeprom_data)

        # Verify that os.makedirs was called with the correct directory
        mock_makedirs.assert_called_once_with("/tmp")

        # Verify that os.chmod was called to set directory permissions
        mock_chmod.assert_any_call("/tmp", 0o755)

        # Verify that the file was opened in write-binary mode
        mock_open.assert_called_once_with("/tmp/mock_cache", "wb")

        # Verify that the file's seek method was called with the correct offset
        mock_open().seek.assert_called_once_with(eeprom_decoder.s)

        # Verify that the file's write method was called with the EEPROM data
        mock_open().write.assert_called_once_with(mock_eeprom_data)

        # Verify that os.chmod was called to set file permissions
        mock_chmod.assert_any_call("/tmp/mock_cache", 0o755)


    def teardown(self):
        print("TEAR DOWN")


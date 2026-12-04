from pathlib import Path
from unittest.mock import patch
from mock import MagicMock
import pytest

from sonic_platform_base.sonic_xcvr import xcvr_api_factory

from sonic_platform_base.sonic_xcvr.api.credo.aec_800g import CredoAec800gApi
from sonic_platform_base.sonic_xcvr.mem_maps.credo.aec_800g import CredoAec800gMemMap
from sonic_platform_base.sonic_xcvr.xcvr_eeprom import XcvrEeprom
from sonic_platform_base.sonic_xcvr.codes.credo.aec_800g import CredoAec800gCodes
from sonic_platform_base.sonic_xcvr.api.innolight.fr_800g import CmisFr800gApi
from sonic_platform_base.sonic_xcvr.api.hisense.aoc_2x100g import CmisAocSingleBankApi
from sonic_platform_base.sonic_xcvr.api.amphenol.backplane import AmphBackplaneImpl
from sonic_platform_base.sonic_xcvr.fields import consts
from sonic_platform_base.sonic_xcvr.xcvr_api_factory import XcvrApiFactory
from sonic_platform_base.sonic_xcvr.api.public.sff8636 import Sff8636Api
from sonic_platform_base.sonic_xcvr.api.public.sff8436 import Sff8436Api
from sonic_platform_base.sonic_xcvr.api.public.sff8472 import Sff8472Api
from sonic_platform_base.sonic_xcvr.api.public.cmis import CmisApi
from sonic_platform_base.sonic_xcvr.api.public.c_cmis import CCmisApi
from sonic_platform_base.sonic_xcvr.api.arista.cmis_enhanced_lpo import CmisEnhancedLpoApi
from sonic_platform_base.sonic_xcvr.api.pinewave.cmis_module_precoding import PinewaveCmisApi

def mock_reader_sff8636(start, length):
    return bytes([0x0d]) if start == 0 else bytes ([0x06])

def mock_reader_sff8436(start, length):
    return bytes([0x0d]) if start == 0 else bytes ([0x00])

def mock_reader_cmis(start, length):
    return bytes([0x18])


@pytest.fixture
def fr800g_config(monkeypatch):
    monkeypatch.setattr(
        xcvr_api_factory, "CMIS_FR800G_CONFIG_FILE",
        Path(__file__).with_name("data") / "cmis_fr800g.yaml")


class TestXcvrApiFactory(object):
    @patch('sonic_platform_base.sonic_xcvr.eeprom_rw.ModuleEepromLowerMemoryInfo.get_vendor_name', MagicMock(return_value='Credo'))
    @patch('sonic_platform_base.sonic_xcvr.eeprom_rw.ModuleEepromLowerMemoryInfo.get_vendor_part_num', MagicMock(return_value='CAC81X321M2MC1MS'))
    def test_create_xcvr_api_credo(self):
        api = XcvrApiFactory(mock_reader_cmis, MagicMock()).create_xcvr_api()
        assert isinstance(api, CredoAec800gApi)

    @patch('sonic_platform_base.sonic_xcvr.eeprom_rw.ModuleEepromLowerMemoryInfo.get_vendor_name', MagicMock(return_value='CISCO-INNOLIGHT'))
    @patch('sonic_platform_base.sonic_xcvr.eeprom_rw.ModuleEepromLowerMemoryInfo.get_vendor_part_num', MagicMock(return_value='T-DH8CNT-NCI'))
    def test_create_xcvr_api_innolight(self):
        api = XcvrApiFactory(mock_reader_cmis, MagicMock()).create_xcvr_api()
        assert isinstance(api, CmisFr800gApi)

    @patch('sonic_platform_base.sonic_xcvr.eeprom_rw.ModuleEepromLowerMemoryInfo.get_vendor_name', MagicMock(return_value='Hisense'))
    @patch('sonic_platform_base.sonic_xcvr.eeprom_rw.ModuleEepromLowerMemoryInfo.get_vendor_part_num', MagicMock(return_value='DEF8504-2C03-MB3'))
    def test_create_xcvr_api_hisense(self):
        api = XcvrApiFactory(mock_reader_cmis, MagicMock()).create_xcvr_api()
        assert isinstance(api, CmisAocSingleBankApi)

    @pytest.mark.parametrize("reader, expected_api", [
        (mock_reader_sff8636, Sff8636Api),
        (mock_reader_sff8436, Sff8436Api),
    ])
    def test_create_xcvr_api_8436_8636(self, reader, expected_api):
        api = XcvrApiFactory(reader, MagicMock()).create_xcvr_api()
        assert isinstance(api, expected_api)

    @patch('sonic_platform_base.sonic_xcvr.xcvr_api_factory.XcvrApiFactory._create_api', MagicMock(side_effect=Exception('')))
    @patch('sonic_platform_base.sonic_xcvr.xcvr_api_factory.XcvrApiFactory._create_cmis_api', MagicMock(side_effect=Exception('')))
    def test_create_xcvr_api_with_exception(self):
        api = XcvrApiFactory(mock_reader_cmis, MagicMock())
        assert api.create_xcvr_api() is None


    @pytest.mark.parametrize("vendor,part,expected", [
        ("QUALIFIED", "REGISTER-OPTIC", CmisFr800gApi),
        ("OTHER", "REGISTER-OPTIC", CmisApi),
        ("qualified", "REGISTER-OPTIC", CmisApi),
        ("QUALIFIED", "OTHER", CmisApi),
        ("QUALIFIED", "register-optic", CmisApi),
    ])
    def test_fr800g_exact_membership(
            self, cmis_eeprom, fr800g_config, vendor, part, expected):
        data, reader, writer = cmis_eeprom
        data[129:145] = vendor.encode().ljust(16, b" ")
        data[148:164] = part.encode().ljust(16, b" ")
        assert type(XcvrApiFactory(reader, writer).create_xcvr_api()) is expected
        writer.assert_not_called()

    @pytest.mark.parametrize("vendor,part,module_id,expected", [
        ("Credo", "CAC81X321M2MC1MS", 0x19, CredoAec800gApi),
        ("UNKNOWN", "SFP", 0x03, Sff8472Api),
    ])
    def test_existing_branch_short_circuits_list(
            self, cmis_eeprom, vendor, part, module_id, expected):
        data, reader, writer = cmis_eeprom
        data[0] = module_id
        data[129:145] = vendor.encode().ljust(16, b" ")
        data[148:164] = part.encode().ljust(16, b" ")
        with patch.object(XcvrApiFactory, "_is_cmis_fr800g_module") as lookup:
            assert type(XcvrApiFactory(reader, writer).create_xcvr_api()) is expected
        lookup.assert_not_called()

    @pytest.mark.parametrize("vendor,part,expected", [
        ("INNOLIGHT", "T-DL8CNT-NCI", CmisFr800gApi),
        ("CISCO-INNOLIGHT", "T-DH8CNT-NCI", CmisFr800gApi),
        ("INNOLIGHT", "T-DH8CNT-N00", CmisFr800gApi),
        ("INNOLIGHT", "T-DP4CNH-NCI", CmisFr800gApi),
        ("INNOLIGHT", "T-DP8CNT-NNO", CmisFr800gApi),
        ("INNOLIGHT", "T-DP8CNH-NNO", CmisFr800gApi),
        ("INNOLIGHT", "T-DC8CNT-NNO", CmisFr800gApi),
        ("INNOLIGHT", "T-DP8CNL-NNO", CmisFr800gApi),
        ("INNOLIGHT", "T-OL8CNT-N00", CmisFr800gApi),
        ("INNOLIGHT", "T-OH8CNH-N00", CmisFr800gApi),
        ("INNOLIGHT", "T-OH8CNH-NNO", CmisFr800gApi),
        ("INNOLIGHT", "T-OL8CNT-NNO", CmisFr800gApi),
        ("EOPTOLINK", "EOLD-168HG-02-41", CmisFr800gApi),
        ("CISCO-EOPTOLINK", "EOLD-138HG-02-41", CmisFr800gApi),
        ("innolight", "T-DL8CNT-NCI", CmisApi),
        ("cisco-eoptolink", "EOLD-168HG-02-41", CmisApi),
        ("CISCO-INNOLIGHT", "t-dh8cnt-nci", CmisApi),
    ])
    def test_production_list_preserves_vendor_matching(
            self, cmis_eeprom, vendor, part, expected):
        data, reader, writer = cmis_eeprom
        data[129:145] = vendor.encode().ljust(16, b" ")
        data[148:164] = part.encode().ljust(16, b" ")
        factory = XcvrApiFactory(reader, writer)
        with patch.object(factory, "_is_cmis_fr800g_module",
                          wraps=factory._is_cmis_fr800g_module) as lookup:
            assert type(factory.create_xcvr_api()) is expected
        lookup.assert_called_once_with(vendor, part)
        writer.assert_not_called()

    @pytest.mark.parametrize("vendor,part,coherent,expected", [
        ("Hisense", "DEF8504-2C01-MB3", False, CmisAocSingleBankApi),
        ("ARISTA", "LPO-800G-2DR4", False, CmisEnhancedLpoApi),
        ("PINEWAVE", "T-RH8ENH-NMT", False, PinewaveCmisApi),
        ("UNKNOWN", "COHERENT", True, CCmisApi),
    ])
    def test_unlisted_specialized_apis_unchanged(
            self, cmis_eeprom, fr800g_config, vendor, part, coherent, expected):
        data, reader, writer = cmis_eeprom
        data[129:145] = vendor.encode().ljust(16, b" ")
        data[148:164] = part.encode().ljust(16, b" ")
        data[270] = 0x10 if coherent else 0
        assert type(XcvrApiFactory(reader, writer).create_xcvr_api()) is expected
        writer.assert_not_called()

    @pytest.mark.parametrize("contents", [
        None, "[", "[]", "QUALIFIED: REGISTER-OPTIC", "QUALIFIED: [42]",
    ])
    def test_invalid_list_keeps_default(
            self, cmis_eeprom, monkeypatch, tmp_path, caplog, contents):
        _, reader, writer = cmis_eeprom
        config = tmp_path / "cmis_fr800g.yaml"
        if contents is not None:
            config.write_text(contents)
        monkeypatch.setattr(xcvr_api_factory, "CMIS_FR800G_CONFIG_FILE", config)
        assert type(XcvrApiFactory(reader, writer).create_xcvr_api()) is CmisApi
        assert "Unable to read CMIS firmware compatibility list" in caplog.text
        writer.assert_not_called()

    def test_list_lookup_waits_for_discovery(self, cmis_eeprom, fr800g_config):
        data, reader, writer = cmis_eeprom
        with patch.object(XcvrApiFactory, "_is_cmis_fr800g_module") as lookup:
            factory = XcvrApiFactory(reader, writer)
            reader.assert_not_called()
            lookup.assert_not_called()
            reader.side_effect = lambda offset, size: None
            assert factory.create_xcvr_api() is None
            lookup.assert_not_called()
        reader.side_effect = lambda offset, size: data[offset:offset + size]
        assert type(factory.create_xcvr_api()) is CmisFr800gApi
        writer.assert_not_called()

    def test_production_list_uses_existing_reporter_without_cdb(self, cmis_eeprom):
        data, reader, writer = cmis_eeprom
        data[129:145] = b"INNOLIGHT".ljust(16, b" ")
        data[148:164] = b"T-DL8CNT-NCI".ljust(16, b" ")
        with patch.object(CmisApi, "is_cdb_supported", return_value=True), patch.object(
                CmisApi, "get_module_fw_info", side_effect=AssertionError("Unexpected CDB query")) as query:
            api = XcvrApiFactory(reader, writer).create_xcvr_api()
            assert type(api) is CmisFr800gApi
            assert api.get_transceiver_info_firmware_versions() == {
                "active_firmware": "172.133.0", "inactive_firmware": "171.132.0"}
        query.assert_not_called()
        writer.assert_not_called()


class TestAmphBackplaneImpl:
    @pytest.fixture
    def amph_backplane(self, monkeypatch):
        """
        Fixture to create an instance of AmphBackplaneImpl with a mocked XcvrEeprom.
        """
        # Create a mock for XcvrEeprom
        mock_xcvr_eeprom = MagicMock(spec=XcvrEeprom)
        
        # Patch the super().__init__ call in AmphBackplaneImpl
        original_init = AmphBackplaneImpl.__init__
        
        def patched_init(self, xcvr_eeprom):
            # Store xcvr_eeprom directly without calling super().__init__
            self.xcvr_eeprom = xcvr_eeprom
        
        # Apply the patch
        monkeypatch.setattr(AmphBackplaneImpl, "__init__", patched_init)
        
        # Create and return the instance
        instance = AmphBackplaneImpl(mock_xcvr_eeprom)
        
        # Restore the original __init__ method
        monkeypatch.setattr(AmphBackplaneImpl, "__init__", original_init)
        
        return instance

    def test_get_slot_id(self, amph_backplane):
        """
        Test the get_slot_id method.
        """
        # Mock the read method to return a valid slot ID
        amph_backplane.xcvr_eeprom.read.return_value = "1"
        slot_id = amph_backplane.get_slot_id()
        assert slot_id == "1"

        # Mock the read method to return None
        amph_backplane.xcvr_eeprom.read.return_value = None
        slot_id = amph_backplane.get_slot_id()
        assert slot_id == "N/A"

        # Verify the read method was called with the correct constant
        amph_backplane.xcvr_eeprom.read.assert_called_with(consts.CARTRDIGE_SLOT_ID)

    def test_get_transceiver_info(self, amph_backplane, monkeypatch):
        """
        Test the get_transceiver_info method.
        """
        # Mock the admin_info returned by xcvr_eeprom.read
        admin_info = {
            consts.VENDOR_SERIAL_NO_FIELD: "SN12345",
            consts.VENDOR_NAME_FIELD: "Amphenol",
            consts.VENDOR_PART_NO_FIELD: "ModelX",
            consts.VENDOR_DATE_FIELD: "2025-03-31", 
            consts.VENDOR_OUI_FIELD: "00:11:22",
            consts.VENDOR_REV_FIELD: "RevA",
            "type": "Type1",
            "type_abbrv_name": "T1",
            "specification_compliance": "passive_copper_media_interface",
            "Identifier": "Backplane Catridge",
            "Identifier Abbreviation" : "BPC",
            "Length Cable Assembly" : "2.0",
        }

        amph_backplane.xcvr_eeprom.read = MagicMock()
        amph_backplane.xcvr_eeprom.read.side_effect = lambda field: admin_info if field == consts.ADMIN_INFO_FIELD else "1" if field == consts.CARTRDIGE_SLOT_ID else None

        # Mock all the required functions
        monkeypatch.setattr(amph_backplane, "get_module_hardware_revision", MagicMock(return_value="Rev1"))
        monkeypatch.setattr(amph_backplane, "get_application_advertisement", MagicMock(return_value="['App1', 'App2']"))
        monkeypatch.setattr(amph_backplane, "get_host_electrical_interface", MagicMock(return_value="400GBASE-CR4 (Clause 162)"))
        monkeypatch.setattr(amph_backplane, "get_host_lane_count", MagicMock(return_value=4))
        monkeypatch.setattr(amph_backplane, "get_cable_length", MagicMock(return_value=2.0))
        monkeypatch.setattr(amph_backplane, "get_cmis_rev", MagicMock(return_value="CMIS5.0"))
        monkeypatch.setattr(amph_backplane, "is_transceiver_vdm_supported", MagicMock(return_value=False))
        monkeypatch.setattr(amph_backplane, "get_host_lane_assignment_option", MagicMock(return_value=1))
        monkeypatch.setattr(amph_backplane, "get_vendor_rev", MagicMock(return_value="RevA"))
        monkeypatch.setattr(amph_backplane, "get_module_media_type", MagicMock(return_value='passive_copper_media_interface'))

        # Call the method under test
        result = amph_backplane.get_transceiver_info()

        # Expected result based on mocked values and admin_info
        expected_info = {
            "type": "Backplane Catridge",
            "type_abbrv_name": "BPC",
            "hardware_rev": "Rev1",
            "cable_length": 2.0,
            "application_advertisement": "['App1', 'App2']",
            "host_electrical_interface": "400GBASE-CR4 (Clause 162)",
            "host_lane_count": 4,
            "cable_type": "Length Cable Assembly(m)",
            "cmis_rev": "CMIS5.0",
            "specification_compliance": "passive_copper_media_interface",
            "vdm_supported": False,
            "serial": "SN12345",
            "manufacturer": "Amphenol",
            "model": "ModelX",
            "vendor_date": "2025-03-31",
            "vendor_oui": "00:11:22",
            "vendor_rev": "RevA",
            "slot_id": "1",
            "host_lane_assignment_option": 1,
        }

        # Verify the result
        assert result == expected_info
    
    def test_get_transceiver_info_none(self, amph_backplane):
        """Test get_transceiver_info when admin_info is None"""
        # Override the mock to return None for admin_info
        amph_backplane.xcvr_eeprom.read.return_value = None
        # Call the method
        transceiver_info = amph_backplane.get_transceiver_info()
        
        # Verify the result is None
        assert transceiver_info is None
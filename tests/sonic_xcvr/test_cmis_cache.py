import pytest
from unittest.mock import MagicMock
from sonic_platform_base.sonic_xcvr.api.public.cmis import CmisApi
from sonic_platform_base.sonic_xcvr.codes.public.sff8024 import Sff8024
from sonic_platform_base.sonic_xcvr.fields import consts

class TestReadOnlyCacheDecorator:
    def setup_method(self):
        # Initialize CmisApi with a mock EEPROM and clear initial reads
        eeprom = MagicMock()
        self.api = CmisApi(eeprom)
        self.api.set_cache_enabled(True)
        self.api.xcvr_eeprom.read.reset_mock()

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

    def test_get_model_caching(self):
        # Ensure get_model value is cached and read() called only once
        self.api.xcvr_eeprom.read.return_value = 'model_val'
        first = self.api.get_model()
        second = self.api.get_model()
        assert first == 'model_val'
        assert second == 'model_val'
        assert self.api.xcvr_eeprom.read.call_count == 1

    def test_get_cmis_rev_caching(self):
        # get_cmis_rev reads major and minor once, then caches result
        # side_effect: first call returns major, second minor
        self.api.xcvr_eeprom.read.side_effect = [5, 3, 7, 9]
        v1 = self.api.get_cmis_rev()
        v2 = self.api.get_cmis_rev()
        assert v1 == '5.3'
        assert v2 == '5.3'
        # Only the first two reads (major and minor) should occur
        assert self.api.xcvr_eeprom.read.call_count == 2

    def test_clear_cache_for_get_model(self):
        # Ensure clear_cache('get_model') clears the cache so read() is re-called
        self.api.xcvr_eeprom.read.return_value = 'val1'
        _ = self.api.get_model()
        _ = self.api.get_model()
        assert self.api.xcvr_eeprom.read.call_count == 1
        # Clear only get_model cache
        self.clear_cache('get_model')
        self.api.xcvr_eeprom.read.return_value = 'val2'
        _ = self.api.get_model()
        assert self.api.xcvr_eeprom.read.call_count == 2
        assert self.api.get_model() == 'val2'

    def test_clear_all_caches(self):
        # Ensure clear_cache() clears all cached methods
        # Setup: get_model and get_cmis_rev use side effects
        self.api.xcvr_eeprom.read.side_effect = ['m1', 1, 2]
        _ = self.api.get_model()
        _ = self.api.get_cmis_rev()
        assert self.api.xcvr_eeprom.read.call_count == 3
        # Clear all caches
        self.clear_cache()
        # Reset read mock and provide new side effects
        self.api.xcvr_eeprom.read.reset_mock()
        self.api.xcvr_eeprom.read.side_effect = ['m2', 3, 4]
        m2 = self.api.get_model()
        rev = self.api.get_cmis_rev()
        assert m2 == 'm2'
        assert rev == '3.4'
        # Both methods should re-read their values
        assert self.api.xcvr_eeprom.read.call_count == 3

class TestReadOnlyCacheDictAndListDecorator:
    def setup_method(self):
        # Initialize CmisApi with a mock EEPROM and clear initial reads
        eeprom = MagicMock()
        self.api = CmisApi(eeprom)
        self.api.set_cache_enabled(True)
        self.api.xcvr_eeprom.read.reset_mock()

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

    def test_get_application_advertisement_no_cache_if_empty(self):
        # Empty dict should not be cached and read() should be called each time
        self.api.xcvr_eeprom.read.return_value = {}
        first = self.api.get_application_advertisement()
        second = self.api.get_application_advertisement()
        assert first == {}
        assert second == {}
        assert self.api.xcvr_eeprom.read.call_count == 2

    def test_get_application_advertisement_caching_if_non_empty(self):
        # Non-empty dict should be cached and read() should be called only once
        media_type = Sff8024.MODULE_MEDIA_TYPE[1]     # e.g. "nm_850_media_interface"
        prefix    = consts.MODULE_MEDIA_INTERFACE_850NM
        raw = {
            f"{consts.HOST_ELECTRICAL_INTERFACE}_1":          "iface1",
            f"{prefix}_1":                                     "mod_iface1",
            f"{consts.MEDIA_LANE_COUNT}_1":                    2,
            f"{consts.HOST_LANE_COUNT}_1":                     1,
            f"{consts.HOST_LANE_ASSIGNMENT_OPTION}_1":         3,
            f"{consts.MEDIA_LANE_ASSIGNMENT_OPTION}_1":        4,
        }
        # Make read() return raw for APPLS_ADVT_FIELD and valid media type string for MEDIA_TYPE_FIELD
        def read_side_effect(field_name):
            if field_name == consts.APPLS_ADVT_FIELD:
                return raw
            if field_name == consts.MEDIA_TYPE_FIELD:
                # Return the module media type string that matches our prefix
                return Sff8024.MODULE_MEDIA_TYPE[1]
            return None
        self.api.xcvr_eeprom.read.side_effect = read_side_effect
        first = self.api.get_application_advertisement()
        second = self.api.get_application_advertisement()
        # The returned dict should be processed into the correct keys
        expected = {
            1: {
                'host_electrical_interface_id': 'iface1',
                'module_media_interface_id': 'mod_iface1',
                'media_lane_count': 2,
                'host_lane_count': 1,
                'host_lane_assignment_options': 3,
                'media_lane_assignment_options': 4
            }
        }
        assert first == expected
        assert second == expected
        # Should have read APPLS_ADVT_FIELD and MEDIA_TYPE_FIELD once each
        assert self.api.xcvr_eeprom.read.call_count == 2

    def test_clear_cache_for_get_application_advertisement(self):
        # Non-empty dict is cached, clear_cache should force re-read
        media_type = Sff8024.MODULE_MEDIA_TYPE[1]
        prefix = consts.MODULE_MEDIA_INTERFACE_850NM
        raw = {
            f"{consts.HOST_ELECTRICAL_INTERFACE}_1": 'iface1',
            f"{prefix}_1": 'mod_iface1',
            f"{consts.MEDIA_LANE_COUNT}_1": 2,
            f"{consts.HOST_LANE_COUNT}_1": 1,
            f"{consts.HOST_LANE_ASSIGNMENT_OPTION}_1": 3,
            f"{consts.MEDIA_LANE_ASSIGNMENT_OPTION}_1": 4,
        }
        def read_side_effect(field_name):
            if field_name == consts.APPLS_ADVT_FIELD:
                return raw
            if field_name == consts.MEDIA_TYPE_FIELD:
                return media_type
            return None
        self.api.xcvr_eeprom.read.side_effect = read_side_effect
        first = self.api.get_application_advertisement()
        second = self.api.get_application_advertisement()
        assert self.api.xcvr_eeprom.read.call_count == 2
        # Clear the specific cache and read again
        self.clear_cache('get_application_advertisement')
        third = self.api.get_application_advertisement()
        assert third == first
        assert self.api.xcvr_eeprom.read.call_count == 4

class TestCacheDisabled:
    def setup_method(self):
        # Initialize CmisApi with caching disabled
        eeprom = MagicMock()
        self.api = CmisApi(eeprom)
        self.api.set_cache_enabled(False)
        # Clear initial EEPROM reads from __init__ (is_flat_memory calls)
        self.api.xcvr_eeprom.read.reset_mock()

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

    def test_get_model_not_cached(self):
        # get_model should not cache; read() called each time
        self.api.xcvr_eeprom.read.return_value = 'model_val'
        first = self.api.get_model()
        second = self.api.get_model()
        assert first == 'model_val'
        assert second == 'model_val'
        assert self.api.xcvr_eeprom.read.call_count == 2

    def test_get_application_advertisement_not_cached(self):
        # get_application_advertisement should not cache when disabled
        self.api.xcvr_eeprom.read.return_value = {}
        first = self.api.get_application_advertisement()
        second = self.api.get_application_advertisement()
        assert first == {}
        assert second == {}
        assert self.api.xcvr_eeprom.read.call_count == 2


class TestFlatMemoryTransientFailureCache:
    def setup_method(self):
        CmisApi.set_cache_enabled(True)
        self.eeprom = MagicMock()
        self.eeprom.read.return_value = None
        self.api = CmisApi(self.eeprom)
        self.eeprom.read.reset_mock()

    def test_init_and_flat_memory_caching(self):
        init_eeprom = MagicMock(read=MagicMock(side_effect=[None, None, False, True]))
        api = CmisApi(init_eeprom)
        assert init_eeprom.read.call_count == 1
        assert api._vdm is CmisApi._VDM_UNSET
        assert api.is_flat_memory() is None
        assert api.is_flat_memory() is False
        assert api.is_flat_memory() is False
        assert init_eeprom.read.call_count == 3

        flat_api = CmisApi(MagicMock(read=MagicMock(side_effect=[True, False])))
        assert flat_api.is_flat_memory() is True
        assert flat_api.is_flat_memory() is True
        assert flat_api.xcvr_eeprom.read.call_count == 1

        paged_api = CmisApi(MagicMock(read=MagicMock(side_effect=[False, True])))
        assert paged_api.is_flat_memory() is False
        assert paged_api.vdm is not None
        assert paged_api.xcvr_eeprom.read.call_count == 1

    def test_transient_none_flat_memory_guards_do_not_read_paged_fields(self):
        self.eeprom.read.return_value = None
        assert self.api.get_temperature_support() is False
        assert self.api.get_voltage_support() is False
        assert self.api.get_transceiver_thresholds_support() is False
        assert self.api.get_max_supported_banks() == 0
        assert self.api.get_lpmode() is False
        assert self.api.get_module_inactive_firmware() == 'N/A'
        assert all(
            c.args == (consts.FLAT_MEM_FIELD,)
            for c in self.eeprom.read.call_args_list
        )

    def test_vdm_lazy_init_and_flat_memory_behavior(self):
        self.eeprom.read.side_effect = [None, None, False]
        assert self.api.vdm is None
        assert self.api.is_vdm_statistic_supported() is None
        vdm_first = self.api.vdm
        assert vdm_first is not None and self.api.vdm is vdm_first
        vdm_first.is_vdm_statistic_supported = MagicMock(return_value=True)
        assert self.api.is_vdm_statistic_supported() is True
        assert self.api.is_vdm_statistic_supported() is True
        vdm_first.is_vdm_statistic_supported.assert_called_once()

        flat_api = CmisApi(MagicMock(read=MagicMock(side_effect=[True, False])))
        flat_api.set_cache_enabled(True)
        assert flat_api.vdm is None
        assert flat_api.is_transceiver_vdm_supported() is False
        assert flat_api.is_vdm_statistic_supported() is False
        assert flat_api.xcvr_eeprom.read.call_count == 1

    @pytest.mark.parametrize("method_name, fields, expected", [
        ("get_rx_los_support", {consts.RX_LOS_SUPPORT: True}, True),
        ("get_tx_cdr_lol_support", {consts.TX_CDR_LOL_SUPPORT_FIELD: True}, True),
        ("get_rx_cdr_lol_support", {consts.RX_CDR_LOL_SUPPORT_FIELD: True}, True),
        ("get_tx_bias_support", {consts.TX_BIAS_SUPPORT_FIELD: True}, True),
        ("get_tx_power_support", {consts.TX_POWER_SUPPORT_FIELD: True}, True),
        ("get_rx_power_support", {consts.RX_POWER_SUPPORT_FIELD: True}, True),
        ("get_tx_fault_support", {consts.TX_FAULT_SUPPORT_FIELD: True}, True),
        ("get_tx_los_support", {consts.TX_LOS_SUPPORT_FIELD: True}, True),
        ("get_tx_disable_support", {consts.TX_DISABLE_SUPPORT_FIELD: True}, True),
        ("get_rx_disable_support", {consts.RX_DISABLE_SUPPORT_FIELD: True}, True),
        ("get_tx_adaptive_eq_fail_flag_supported", {consts.TX_ADAPTIVE_INPUT_EQ_FAIL_FLAG_SUPPORTED: True}, True),
        ("is_cdb_supported", {consts.CDB_SUPPORT: 1}, True),
        ("is_transceiver_vdm_supported", {consts.VDM_SUPPORTED: True}, True),
        ("get_module_hardware_revision", {consts.HW_MAJOR_REV: 2, consts.HW_MINOR_REV: 1}, "2.1"),
        ("get_host_electrical_interface", {consts.HOST_ELECTRICAL_INTERFACE: "400GAUI-8 C2M (Annex 120E)"}, "400GAUI-8 C2M (Annex 120E)"),
    ])
    def test_cached_getters_recover_after_transient_flat_mem_failure(self, method_name, fields, expected):
        flat_responses = iter([None, False])
        self.eeprom.read.side_effect = lambda f: next(flat_responses) if f == consts.FLAT_MEM_FIELD else fields.get(f)
        getter = getattr(self.api, method_name)
        assert getter() is None
        assert getter() == expected
        assert getter() == expected
        assert self.eeprom.read.call_count == 2 + len(fields)

    def test_get_application_advertisement_recovers_after_transient_failure(self):
        prefix = consts.MODULE_MEDIA_INTERFACE_850NM
        app = lambda idx, lanes: {
            f"{consts.HOST_ELECTRICAL_INTERFACE}_{idx}": f"iface{idx}",
            f"{prefix}_{idx}": f"mod{idx}",
            f"{consts.MEDIA_LANE_COUNT}_{idx}": lanes,
            f"{consts.HOST_LANE_COUNT}_{idx}": lanes,
            f"{consts.HOST_LANE_ASSIGNMENT_OPTION}_{idx}": 1,
            f"{consts.MEDIA_LANE_ASSIGNMENT_OPTION}_{idx}": 1,
        }
        flat_responses = iter([None, False])
        field_map = {
            consts.APPLS_ADVT_FIELD: app(1, 4),
            consts.APPLS_ADVT_FIELD_PAGE01: app(9, 8),
            consts.MEDIA_TYPE_FIELD: Sff8024.MODULE_MEDIA_TYPE[1],
        }
        self.eeprom.read.side_effect = lambda f: next(flat_responses) if f == consts.FLAT_MEM_FIELD else (
            dict(field_map[f]) if isinstance(field_map.get(f), dict) else field_map.get(f)
        )
        assert self.api.get_application_advertisement() == {}
        advt = self.api.get_application_advertisement()
        assert 1 in advt and 9 in advt
        assert self.api.get_application_advertisement() == advt

    @pytest.mark.parametrize("method_name, field, raw_value, expected", [
        ("get_datapath_init_duration", consts.DP_PATH_INIT_DURATION, "500", 5000.0),
        ("get_datapath_deinit_duration", consts.DP_PATH_DEINIT_DURATION, "50", 50.0),
        ("get_datapath_tx_turnon_duration", consts.DP_TX_TURNON_DURATION, "8", 8.0),
        ("get_datapath_tx_turnoff_duration", consts.DP_TX_TURNOFF_DURATION, "6", 6.0),
        ("get_module_pwr_up_duration", consts.MODULE_PWRUP_DURATION, "8", 8.0),
        ("get_module_pwr_down_duration", consts.MODULE_PWRDN_DURATION, "5000", 5000.0),
    ])
    def test_duration_getters_recover_and_cache(self, method_name, field, raw_value, expected):
        flat_responses = iter([None, False])
        self.eeprom.read.side_effect = (
            lambda f: next(flat_responses) if f == consts.FLAT_MEM_FIELD else (raw_value if f == field else None)
        )
        getter = getattr(self.api, method_name)
        assert getter() == 0
        assert getter() == expected
        assert getter() == expected
        assert self.eeprom.read.call_count == 3

        flat_eeprom = MagicMock(read=MagicMock(side_effect=[True, False]))
        flat_api = CmisApi(flat_eeprom)
        flat_api.set_cache_enabled(True)
        flat_getter = getattr(flat_api, method_name)
        assert flat_getter() == 0
        assert flat_getter() == 0
        assert flat_eeprom.read.call_count == 1

    @pytest.mark.parametrize("method_name", [
        "is_transceiver_vdm_supported",
        "is_vdm_statistic_supported",
    ])
    def test_vdm_support_concurrent_first_access_race(self, method_name):
        # Simulate caller A reading FLAT_MEM_FIELD -> None while caller B concurrently
        # initializes self._vdm to CmisVdmApi before caller A finishes.
        flat_calls = 0

        def read_side_effect(field):
            nonlocal flat_calls
            if field == consts.FLAT_MEM_FIELD:
                flat_calls += 1
                if flat_calls == 1:
                    # Interleaved caller B observes paged module and initializes _vdm
                    assert self.api.vdm is not None
                    return None
                return False
            if field == consts.VDM_SUPPORTED:
                return True
            return None

        self.eeprom.read.side_effect = read_side_effect
        getter = getattr(self.api, method_name)

        # Caller A must return None (not cached) instead of latching False
        assert getter() is None
        vdm = self.api.vdm
        assert vdm is not None
        if method_name == "is_vdm_statistic_supported":
            vdm.is_vdm_statistic_supported = MagicMock(return_value=True)

        # Subsequent call computes and caches the paged VDM support value
        assert getter() is True
        assert getter() is True
        if method_name == "is_vdm_statistic_supported":
            vdm.is_vdm_statistic_supported.assert_called_once()
        else:
            vdm_supported_reads = [
                c for c in self.eeprom.read.call_args_list
                if c.args == (consts.VDM_SUPPORTED,)
            ]
            assert len(vdm_supported_reads) == 1

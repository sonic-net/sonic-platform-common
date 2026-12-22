"""
    cmisCDB.py

    Implementation of APIs related to VDMs
"""

from ...fields import consts
from ...mem_maps.public.cmis.pages.page import CmisPage
from ..xcvr_api import XcvrApi
import struct
import time

PAGE_SIZE = 128
PAGE_OFFSET = 128
THRSH_SPACING = 8
VDM_SIZE = 2
VDM_FLAG_PAGE = 0x2c

class CmisVdmApi(XcvrApi):

    VDM_REAL_VALUE = 0x1
    VDM_THRESHOLD = 0x2
    VDM_FLAG = 0x4
    ALL_FIELD = 0xff

    # Observable type filters
    VDM_OBSERVABLE_BASIC = 0x1      # Basic (instantaneous) observable types
    VDM_OBSERVABLE_STATISTIC = 0x2  # Statistic (min/max/avg) observable types
    VDM_OBSERVABLE_ALL = 0x3        # Both basic and statistic

    def __init__(self, xcvr_eeprom):
        super(CmisVdmApi, self).__init__(xcvr_eeprom)
        # Raw VDM descriptor pages, keyed by page. Populated lazily by
        # _read_vdm_descriptor_page; recreated with the api object on OIR/reboot.
        self._vdm_descriptor = {}

    def _get_vdm_page_offset(self, page):
        '''
        Linear EEPROM offset of the upper half of a VDM page, in the bank of
        this api. The VDM pages (0x20-0x2F) are banked, so on a multi-bank
        module each bank has its own descriptors, values, thresholds and flags.
        '''
        return CmisPage.linear_offset(page, self.xcvr_eeprom.mem_map.bank, PAGE_OFFSET, PAGE_SIZE)

    def _read_vdm_descriptor_page(self, page):
        '''
        Read a raw VDM descriptor page (0x20-0x23), caching it on the instance.

        The VDM descriptors -- observable Type ID, threshold-set ID, and
        monitored-lane assignment for each of the 64 slots in the page -- are a
        static, read-only module advertisement in CMIS: they describe how the
        VDM value/threshold pages are laid out and do not change while the
        module is powered/plugged in. So the descriptor page is read once and
        reused across DOM cycles, removing one 128 B page read per descriptor
        page per port per cycle.

        Only a non-empty read is cached, so a transient read failure is retried
        on the next cycle rather than disabling VDM for the life of the api
        object. Pages are cached independently, and only the pages actually
        requested are read. The cache lives on the api object, which xcvrd
        recreates on module re-insertion, so it needs no explicit invalidation.
        '''
        if not self._vdm_descriptor.get(page):
            offset = self._get_vdm_page_offset(page)
            self._vdm_descriptor[page] = self.xcvr_eeprom.read_raw(offset, PAGE_SIZE)
        return self._vdm_descriptor[page]

    def get_F16(self, value):
        '''
        This function converts raw data to "F16" format defined in cmis.
        '''
        scale_exponent = (value >> 11) & 0x1f
        mantissa = value & 0x7ff
        result = mantissa*10**(scale_exponent-24)
        return result

    def get_vdm_page(self, page, VDM_flag_page, field_option=ALL_FIELD, observable_type=VDM_OBSERVABLE_ALL):
        '''
        This function returns VDM items from a specific VDM page.
        Output format is a dictionary. Key is observable type; value is a dictionary.
        In the inside dictionary, key is lane; value is a list
        [
            vdm_value,
            vdm_thrsh_high_alarm,
            vdm_thrsh_low_alarm,
            vdm_thrsh_high_warn,
            vdm_thrsh_low_warn,
            vdm_high_alarm_flag,
            vdm_low_alarm_flag,
            vdm_high_warn_flag,
            vdm_low_warn_flag
        ]

        Args:
            page: VDM descriptor page (0x20-0x23)
            VDM_flag_page: Raw flag page data or None
            field_option: Bitmask to select real value, threshold, and/or flag fields
            observable_type: Bitmask to filter by observable type.
                VDM_OBSERVABLE_BASIC (0x1) for basic (instantaneous) types,
                VDM_OBSERVABLE_STATISTIC (0x2) for statistic (min/max/avg) types,
                VDM_OBSERVABLE_ALL (0x3) for both.
        '''
        if page not in [0x20, 0x21, 0x22, 0x23]:
            raise ValueError('Page not in VDM Descriptor range!')
        vdm_descriptor = self._read_vdm_descriptor_page(page)
        if not vdm_descriptor:
            return {}

        # Odd Adress VDM observable type ID, real-time monitored value in Page + 4
        vdm_typeID = vdm_descriptor[1::2]
        # Even Address
        # Bit 7-4: Threshold set ID in Page + 8, in group of 8 bytes, 16 sets/page
        # Bit 3-0: n. Monitored lane n+1 
        vdm_lane = [(elem & 0xf) for elem in vdm_descriptor[0::2]]
        VDM_thresholdID = [(elem>>4) for elem in vdm_descriptor[0::2]]
        vdm_valuePage = page + 4
        vdm_thrshPage = page + 8
        vdm_Page_data = {}
        VDM_TYPE_DICT = self.xcvr_eeprom.mem_map.codes.VDM_TYPE

        if field_option & self.VDM_REAL_VALUE:
            vdm_value_page_raw = self.xcvr_eeprom.read_raw(
                self._get_vdm_page_offset(vdm_valuePage), PAGE_SIZE, True)
            if not vdm_value_page_raw:
                return {}
        else:
            vdm_value_page_raw = None

        if field_option & self.VDM_THRESHOLD:
            vdm_thrsh_page_raw = self.xcvr_eeprom.read_raw(
                self._get_vdm_page_offset(vdm_thrshPage), PAGE_SIZE, True)
            if not vdm_thrsh_page_raw:
                return {}
        else:
            vdm_thrsh_page_raw = None

        for index, typeID in enumerate(vdm_typeID):
            if typeID not in VDM_TYPE_DICT:
                continue

            vdm_info_dict = VDM_TYPE_DICT[typeID]

            # Filter by observable type (basic vs statistic)
            vdm_obs_type = vdm_info_dict[3] if len(vdm_info_dict) > 3 else 'B'
            if vdm_obs_type == 'B' and not (observable_type & self.VDM_OBSERVABLE_BASIC):
                continue
            if vdm_obs_type == 'S' and not (observable_type & self.VDM_OBSERVABLE_STATISTIC):
                continue

            thrshID = VDM_thresholdID[index]
            vdm_type = vdm_info_dict[0]
            vdm_format = vdm_info_dict[1]
            scale = vdm_info_dict[2]

            if field_option & self.VDM_REAL_VALUE:
                value_slice = VDM_SIZE * index
                vdm_value_raw = vdm_value_page_raw[value_slice:value_slice + VDM_SIZE]
                if len(vdm_value_raw) < VDM_SIZE:
                    continue
                if vdm_format == 'S16':
                    vdm_value = struct.unpack('>h',vdm_value_raw)[0] * scale
                elif vdm_format == 'U16':
                    vdm_value = struct.unpack('>H',vdm_value_raw)[0] * scale
                elif vdm_format == 'F16':
                    vdm_value_int = struct.unpack('>H',vdm_value_raw)[0]
                    vdm_value = self.get_F16(vdm_value_int)
                else:
                    continue
            else:
                vdm_value = None

            if field_option & self.VDM_THRESHOLD:
                thrsh_slice = THRSH_SPACING * thrshID
                vdm_thrsh_raw = vdm_thrsh_page_raw[thrsh_slice:thrsh_slice + VDM_SIZE * 4]
                if len(vdm_thrsh_raw) < VDM_SIZE * 4:
                    continue
                vdm_thrsh_high_alarm_raw = vdm_thrsh_raw[0:2]
                vdm_thrsh_low_alarm_raw = vdm_thrsh_raw[2:4]
                vdm_thrsh_high_warn_raw = vdm_thrsh_raw[4:6]
                vdm_thrsh_low_warn_raw = vdm_thrsh_raw[6:8]

                if vdm_format == 'S16':
                    vdm_thrsh_high_alarm = struct.unpack('>h', vdm_thrsh_high_alarm_raw)[0] * scale
                    vdm_thrsh_low_alarm = struct.unpack('>h', vdm_thrsh_low_alarm_raw)[0] * scale
                    vdm_thrsh_high_warn = struct.unpack('>h', vdm_thrsh_high_warn_raw)[0] * scale
                    vdm_thrsh_low_warn = struct.unpack('>h', vdm_thrsh_low_warn_raw)[0] * scale
                elif vdm_format == 'U16':
                    vdm_thrsh_high_alarm = struct.unpack('>H', vdm_thrsh_high_alarm_raw)[0] * scale
                    vdm_thrsh_low_alarm = struct.unpack('>H', vdm_thrsh_low_alarm_raw)[0] * scale
                    vdm_thrsh_high_warn = struct.unpack('>H', vdm_thrsh_high_warn_raw)[0] * scale
                    vdm_thrsh_low_warn = struct.unpack('>H', vdm_thrsh_low_warn_raw)[0] * scale
                elif vdm_format == 'F16':
                    vdm_thrsh_high_alarm_int = struct.unpack('>H', vdm_thrsh_high_alarm_raw)[0]
                    vdm_thrsh_low_alarm_int = struct.unpack('>H', vdm_thrsh_low_alarm_raw)[0]
                    vdm_thrsh_high_warn_int = struct.unpack('>H', vdm_thrsh_high_warn_raw)[0]
                    vdm_thrsh_low_warn_int = struct.unpack('>H', vdm_thrsh_low_warn_raw)[0]
                    vdm_thrsh_high_alarm = self.get_F16(vdm_thrsh_high_alarm_int)
                    vdm_thrsh_low_alarm = self.get_F16(vdm_thrsh_low_alarm_int)
                    vdm_thrsh_high_warn = self.get_F16(vdm_thrsh_high_warn_int)
                    vdm_thrsh_low_warn = self.get_F16(vdm_thrsh_low_warn_int)
                else:
                    continue
            else:
                vdm_thrsh_high_alarm = None
                vdm_thrsh_low_alarm = None
                vdm_thrsh_high_warn = None
                vdm_thrsh_low_warn = None

            if VDM_flag_page:
                vdm_flag_offset = 32 * (page - 0x20) + index//2
                bit_offset = 4*(index%2)
                vdm_high_alarm_flag = bool((VDM_flag_page[vdm_flag_offset] >> (bit_offset)) & 0x1)
                vdm_low_alarm_flag = bool((VDM_flag_page[vdm_flag_offset] >> (bit_offset+1)) & 0x1)
                vdm_high_warn_flag = bool((VDM_flag_page[vdm_flag_offset] >> (bit_offset+2)) & 0x1)
                vdm_low_warn_flag = bool((VDM_flag_page[vdm_flag_offset] >> (bit_offset+3)) & 0x1)
            else:
                vdm_high_alarm_flag = None
                vdm_low_alarm_flag = None
                vdm_high_warn_flag = None
                vdm_low_warn_flag = None

            if vdm_type not in vdm_Page_data:
                vdm_Page_data[vdm_type] = {
                    vdm_lane[index]+1: [
                        vdm_value,
                        vdm_thrsh_high_alarm,
                        vdm_thrsh_low_alarm,
                        vdm_thrsh_high_warn,
                        vdm_thrsh_low_warn,
                        vdm_high_alarm_flag,
                        vdm_low_alarm_flag,
                        vdm_high_warn_flag,
                        vdm_low_warn_flag]
                }

            else:
                vdm_Page_data[vdm_info_dict[0]][vdm_lane[index]+1] = [
                    vdm_value,
                    vdm_thrsh_high_alarm,
                    vdm_thrsh_low_alarm,
                    vdm_thrsh_high_warn,
                    vdm_thrsh_low_warn,
                    vdm_high_alarm_flag,
                    vdm_low_alarm_flag,
                    vdm_high_warn_flag,
                    vdm_low_warn_flag]
        return vdm_Page_data

    def get_vdm_allpage(self, field_option=ALL_FIELD, observable_type=VDM_OBSERVABLE_ALL):
        '''
        This function returns VDM items from all advertised VDM pages.
        Output format is a dictionary. Key is observable type; value is a dictionary.
        In the inside dictionary, key is lane; value is a list
        [
            vdm_value,
            vdm_thrsh_high_alarm,
            vdm_thrsh_low_alarm,
            vdm_thrsh_high_warn,
            vdm_thrsh_low_warn,
            vdm_high_alarm_flag,
            vdm_low_alarm_flag,
            vdm_high_warn_flag,
            vdm_low_warn_flag
        ]

        Args:
            field_option: Bitmask to select real value, threshold, and/or flag fields
            observable_type: Bitmask to filter by observable type.
                VDM_OBSERVABLE_BASIC (0x1) for basic (instantaneous) types,
                VDM_OBSERVABLE_STATISTIC (0x2) for statistic (min/max/avg) types,
                VDM_OBSERVABLE_ALL (0x3) for both.
        '''
        vdm_pages_supported = self.xcvr_eeprom.read(consts.VDM_SUPPORTED)
        if not vdm_pages_supported:
            return None
        vdm_groups_supported_raw = self.xcvr_eeprom.read(consts.VDM_SUPPORTED_PAGE)
        if vdm_groups_supported_raw is None:
            return None
        VDM_START_PAGE = 0x20
        vdm = dict()

        if field_option & self.VDM_FLAG:
            vdm_flag_page = self.xcvr_eeprom.read_raw(self._get_vdm_page_offset(VDM_FLAG_PAGE), PAGE_SIZE)
        else:
            vdm_flag_page = None

        for page in range(VDM_START_PAGE, VDM_START_PAGE + vdm_groups_supported_raw + 1):
            vdm_current_page = self.get_vdm_page(page, vdm_flag_page, field_option, observable_type)
            vdm.update(vdm_current_page)
        return vdm

    def is_vdm_statistic_supported(self):
        '''
        Checks whether the optic advertises any VDM statistic observable types
        by scanning the VDM descriptor pages for type IDs classified as 'S' in VDM_TYPE.

        Returns:
            bool: True if at least one statistic observable type is advertised, False otherwise.
        '''
        vdm_pages_supported = self.xcvr_eeprom.read(consts.VDM_SUPPORTED)
        if not vdm_pages_supported:
            return False
        vdm_groups_supported_raw = self.xcvr_eeprom.read(consts.VDM_SUPPORTED_PAGE)
        if vdm_groups_supported_raw is None:
            return False

        VDM_START_PAGE = 0x20
        VDM_TYPE_DICT = self.xcvr_eeprom.mem_map.codes.VDM_TYPE

        for page in range(VDM_START_PAGE, VDM_START_PAGE + vdm_groups_supported_raw + 1):
            vdm_descriptor = self.xcvr_eeprom.read_raw(self._get_vdm_page_offset(page), PAGE_SIZE)
            if not vdm_descriptor:
                continue
            # Odd addresses contain the VDM observable type IDs
            vdm_typeIDs = vdm_descriptor[1::2]
            for typeID in vdm_typeIDs:
                if typeID in VDM_TYPE_DICT:
                    info = VDM_TYPE_DICT[typeID]
                    if len(info) > 3 and info[3] == 'S':
                        return True
        return False

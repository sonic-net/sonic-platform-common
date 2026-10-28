from abc import ABC, abstractmethod
from dataclasses import dataclass
from enum import Enum
from typing import Optional

from sonic_platform_base import device_base
from sonic_platform_base.sonic_xcvr.xcvr_eeprom import XcvrEeprom
from sonic_platform_base.sonic_xcvr.cdb_firmware import CdbFirmwareMixin
from sonic_platform_base.sonic_xcvr.eeprom_rw import EepromReadWriteMixin


class OeId(Enum):
    BROADCOM_DAVISSON = 1
    NVIDIA_SPC6_CPO = 2
    BROADCOM_BAILLY = 3


class ElsfpId(Enum):
    pass


@dataclass
class CpoHardwareInfo:
    oe_id: OeId
    elsfp_id: Optional[ElsfpId]
    elsfp_low_mem_offset: int = 0


@dataclass(slots=True)
class CpoFwOpsEntry:
    """A firmware operation target resolved by cpoutil."""
    cpo_module_index: int
    component_class: str
    component_index: int
    file_path: str | None = None


class CpoApiFactory(ABC):
    def __init__(self, device: "CpoDeviceBase"):
        self._device = device

    def _create_api(self, codes_class, mem_map_class, api_class, init_cdb_fw_handler=False, cdb_mem_map=None):
        mem_map = mem_map_class(codes_class, self._device.bank)
        eeprom = XcvrEeprom(self._device.read_eeprom, self._device.write_eeprom, mem_map)
        if cdb_mem_map is not None:
            return api_class(eeprom, init_cdb_fw_handler=init_cdb_fw_handler, cdb_mem_map=cdb_mem_map)
        return api_class(eeprom, init_cdb_fw_handler=init_cdb_fw_handler)

    @abstractmethod
    def create_api(self):
        raise NotImplementedError


class CpoDeviceBase(device_base.DeviceBase, EepromReadWriteMixin, CdbFirmwareMixin):
    def __init__(self, hardware_id: CpoHardwareInfo, bank: int = 0):
        self.bank = bank
        self.hardware_id = hardware_id
        self._api = None
        self._api_factory = self._make_api_factory()

    @abstractmethod
    def _make_api_factory(self) -> CpoApiFactory:
        raise NotImplementedError

    def refresh_api(self):
        self._api = self._api_factory.create_api()

    def get_api(self):
        if self._api is None:
            self.refresh_api()
        return self._api

    def remove_api(self):
        self._api = None


class CpoBase(device_base.DeviceBase):
    # Device type definition. Note, this is a constant.
    DEVICE_TYPE = "cpo"

    PLATFORM_SPECIFIC_FORMAT_MAP = {
        "info": {"oe": {}, "els": {}},
        "dom": {"oe": {}, "els": {}},
        "status": {"oe": {}, "els": {}},
    }

    def __init__(self, hardware_id: CpoHardwareInfo, oe: "OeBase", elsfp: "ElsfpBase"):
        self.hardware_id = hardware_id
        self.oe = oe
        self.elsfp = elsfp

    def refresh_xcvr_api(self):
        self.oe.refresh_api()
        self.elsfp.refresh_api()

    def get_xcvr_api(self):
        # We always default to the OE API for CPO. If the ELSFP API is required,
        # then that can be accessed via self.elsfp.get_api() directly.
        return self.oe.get_api()

    def remove_xcvr_api(self):
        self.oe.remove_api()
        self.elsfp.remove_api()

    def get_platform_specific_format_map(self, category: str, endpoint: str) -> dict:
        """Return static display metadata for an OE or ELS field category.

        Platforms can define PLATFORM_SPECIFIC_FORMAT_MAP with "info", "dom"
        and "status" categories. Each category has "oe" and "els" dictionaries
        mapping raw field names to a "label" and an optional "unit".
        """
        return self.PLATFORM_SPECIFIC_FORMAT_MAP.get(category, {}).get(endpoint, {})

    # Controls default to the associated OE object, preserving platform
    # overrides. Reset and low-power mode affect all banks and associated ports
    # of the OE, rather than only the interface represented by this object.
    # In X(CpoBase, SfpOptoeBase), these hooks shadow same-named methods from
    # SfpOptoeBase. Put a mixin whose implementation should take precedence
    # before CpoBase, or explicitly override/delegate the hook on the platform.
    def get_reset_status(self) -> bool:
        """Delegate to the associated OE; platforms may override this hook."""
        return self.oe.get_reset_status()

    def reset(self) -> bool:
        """Delegate to the associated OE; platforms may override this hook."""
        return self.oe.reset()

    def get_lpmode(self) -> bool:
        """Delegate to the associated OE; platforms may override this hook."""
        return self.oe.get_lpmode()

    def set_lpmode(self, lpmode: bool) -> bool:
        """Delegate to the associated OE; platforms may override this hook."""
        return self.oe.set_lpmode(lpmode)

    def get_tx_disable(self) -> list:
        """
        Retrieves the Tx-disable state of the CPO virtual module

        Returns:
            A list of Booleans, one per channel, True if the channel is
            Tx-disabled, False if not
        """
        raise NotImplementedError

    def tx_disable(self, tx_disable: bool) -> bool:
        """
        Disables or enables Tx on all channels of the CPO virtual module

        Args:
            tx_disable: A Boolean, True to disable Tx, False to enable it

        Returns:
            A boolean, True if successful, False if not
        """
        raise NotImplementedError

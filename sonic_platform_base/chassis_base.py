"""
    chassis_base.py

    Base class for implementing a platform-specific class with which
    to interact with a chassis device in SONiC.
"""

import os
import subprocess
import sys
import syslog
try:
    from sonic_py_common import device_info
except ImportError:
    # Unit-test packages may shadow sonic_py_common with a partial mock that
    # does not provide device_info. This should not occur outside of test
    # environments.
    device_info = None
from . import device_base

class ChassisBase(device_base.DeviceBase):
    """
    Base class for interfacing with a platform chassis
    """
    # Device type definition. Note, this is a constant.
    DEVICE_TYPE = "chassis"

    # Possible reboot causes
    REBOOT_CAUSE_POWER_LOSS = "Power Loss"
    REBOOT_CAUSE_POWER_DOWN_REQUEST_FROM_BMC = "Power down request from BMC"
    REBOOT_CAUSE_THERMAL_OVERLOAD_CPU = "Thermal Overload: CPU"
    REBOOT_CAUSE_THERMAL_OVERLOAD_ASIC = "Thermal Overload: ASIC"
    REBOOT_CAUSE_THERMAL_OVERLOAD_OTHER = "Thermal Overload: Other"
    REBOOT_CAUSE_INSUFFICIENT_FAN_SPEED = "Insufficient Fan Speed"
    REBOOT_CAUSE_WATCHDOG = "Watchdog"
    REBOOT_CAUSE_HARDWARE_OTHER = "Hardware - Other"
    REBOOT_CAUSE_HARDWARE_BIOS = "BIOS"
    REBOOT_CAUSE_HARDWARE_CPU = "CPU"
    REBOOT_CAUSE_HARDWARE_BUTTON = "Push button"
    REBOOT_CAUSE_HARDWARE_RESET_FROM_ASIC = "Reset from ASIC"
    REBOOT_CAUSE_NON_HARDWARE = "Non-Hardware"

    def __init__(self):
        # List of ComponentBase-derived objects representing all components
        # available on the chassis
        self._component_list = []

        # List of ModuleBase-derived objects representing all modules
        # available on the chassis (for use with modular chassis)
        self._module_list = []

        # List of FanBase-derived objects representing all fans
        # available on the chassis
        self._fan_list = []

        # List of FanDrawerBase-derived objects representing all fan drawers
        # available on the chassis
        self._fan_drawer_list = []

        # List of PsuBase-derived objects representing all power supply units
        # available on the chassis
        self._psu_list = []

        # List of PdbBase-derived objects representing all power distribution boards
        # available on the chassis
        self._pdb_list = []

        # List of ThermalBase-derived objects representing all thermals
        # available on the chassis
        self._thermal_list = []
        self._voltage_sensor_list = []
        self._current_sensor_list = []

        # List of SfpBase-derived objects representing all sfps
        # available on the chassis, indexed by physical port.
        self._sfp_list = []

        # List of CpoBase-derived objects representing all CPO ports
        # available on the chassis, indexed by physical port.
        self._cpo_list = []

        # Set once the port lists have been checked for consistency. The check
        # is deferred until the lists are first accessed, since subclasses
        # populate them after ChassisBase.__init__ has returned.
        self._port_lists_validated = False

        # Object derived from WatchdogBase for interacting with hardware watchdog
        self._watchdog = None

        # Object derived from eeprom_tlvinfo.TlvInfoDecoder indicating the eeprom on the chassis
        self._eeprom = None

        # System status LED
        self._status_led = None

        # BMC
        self._bmc = None

        # SED (Self-Encrypting Drive) password management
        self._sed_mgmt = None

        # On platforms that provide a cpo.json file, populate self._cpo_list
        # based on the device topology described in that file. A lookup that
        # fails leaves a chassis without CPO ports rather than no chassis at
        # all, and is logged because on a CPO platform most port handling then
        # stops working. Building from a topology that was found is left to
        # fail loudly, since on a CPO platform that is a real fault.
        try:
            cpo_data = device_info.get_cpo_data() if device_info else None
        except Exception as e:
            syslog.syslog(syslog.LOG_ERR,
                          "Failed to read the CPO topology, the chassis has no "
                          "CPO ports: {!r}".format(e))
            cpo_data = None
        if cpo_data:
            self.construct_cpo_devices(cpo_data)

    def get_base_mac(self):
        """
        Retrieves the base MAC address for the chassis

        Returns:
            A string containing the MAC address in the format
            'XX:XX:XX:XX:XX:XX'
        """
        raise NotImplementedError

    def get_system_eeprom_info(self):
        """
        Retrieves the full content of system EEPROM information for the chassis

        Returns:
            A dictionary where keys are the type code defined in
            OCP ONIE TlvInfo EEPROM format and values are their corresponding
            values.
            Ex. { '0x21':'AG9064', '0x22':'V1.0', '0x23':'AG9064-0109867821',
                  '0x24':'001c0f000fcd0a', '0x25':'02/03/2018 16:22:00',
                  '0x26':'01', '0x27':'REV01', '0x28':'AG9064-C2358-16G'}
        """
        raise NotImplementedError

    def get_reboot_cause(self):
        """
        Retrieves the cause of the previous reboot

        Returns:
            A tuple (string, string) where the first element is a string
            containing the cause of the previous reboot. This string must be
            one of the predefined strings in this class. If the first string
            is "REBOOT_CAUSE_HARDWARE_OTHER", the second string can be used
            to pass a description of the reboot cause.
        """
        raise NotImplementedError

    def get_supervisor_slot(self):
        """
        Retrieves the physical-slot of the supervisor-module in the modular
        chassis. On the supervisor or line-card modules, it will return the
        physical-slot of the supervisor-module.

        On the fixed-platforms, the API can be ignored.

        Users of the API can catch the exception and return a default
        ModuleBase.MODULE_INVALID_SLOT and bypass code for fixed-platforms.

        Returns:
            An integer, the vendor specific physical slot identifier of the
            supervisor module in the modular-chassis.
        """
        return NotImplementedError

    def get_my_slot(self):
        """
        Retrieves the physical-slot of this module in the modular chassis.
        On the supervisor, it will return the physical-slot of the supervisor
        module. On the linecard, it will return the physical-slot of the
        linecard module where this instance of SONiC is running.

        On the fixed-platforms, the API can be ignored.

        Users of the API can catch the exception and return a default
        ModuleBase.MODULE_INVALID_SLOT and bypass code for fixed-platforms.

        Returns:
            An integer, the vendor specific physical slot identifier of this
            module in the modular-chassis.
        """
        return NotImplementedError

    def is_modular_chassis(self):
        """
        Retrieves whether the sonic instance is part of modular chassis

        Returns:
            A bool value, should return False by default or for fixed-platforms.
            Should return True for supervisor-cards, line-cards etc running as part
            of modular-chassis.
            For SmartSwitch this should return False.
        """
        return False

    def is_bmc(self):
        """
        Retrieves whether the sonic instance is a BMC

        Returns:
            A bool value, should return False by default. BMC card instances
            running SONiC should return True
        """
        return False

    def is_liquid_cooled(self):
        """
        Gets back if the device is Liquid/Hybrid cooled or not

        Returns:
            A bool value, should return False by default.
            Air cooled devices return back False
            Liquid/Hybrid cooled devices return back True
        """
        return False

    def get_liquid_cooling(self):
        """
        Retrieves the liquid cooling object of the chassis

        Returns:
            An object derived from LiquidCoolingBase representing the
            chassis liquid cooling subsystem (including leakage sensors).
        """
        return NotImplementedError
    
    def init_midplane_switch(self):
        """
        Initializes the midplane functionality of the modular chassis. For
        example, any validation of midplane, populating any lookup tables etc
        can be done here. The expectation is that the required kernel modules,
        ip-address assignment etc are done before the pmon, database dockers
        are up.

        Returns:
            A bool value, should return True if the midplane initialized
            successfully.
        """
        return NotImplementedError

    ##############################################
    # Component methods
    ##############################################

    def get_num_components(self):
        """
        Retrieves the number of components available on this chassis

        Returns:
            An integer, the number of components available on this chassis
        """
        return len(self._component_list)

    def get_all_components(self):
        """
        Retrieves all components available on this chassis

        Returns:
            A list of objects derived from ComponentBase representing all components
            available on this chassis
        """
        return self._component_list

    def get_component(self, index):
        """
        Retrieves component represented by (0-based) index <index>

        Args:
            index: An integer, the index (0-based) of the component to retrieve

        Returns:
            An object dervied from ComponentBase representing the specified component
        """
        component = None

        try:
            component = self._component_list[index]
        except IndexError:
            sys.stderr.write("Component index {} out of range (0-{})\n".format(
                             index, len(self._component_list)-1))

        return component

    ##############################################
    # Module methods
    ##############################################

    def get_num_modules(self):
        """
        Retrieves the number of modules available on this chassis
        On a SmarSwitch chassis this will be the number of DPUs.

        Returns:
            An integer, the number of modules available on this chassis.
            On a SmartSwitch this will be the number of DPUs
        """
        return len(self._module_list)

    def get_all_modules(self):
        """
        Retrieves all modules available on this chassis. On a SmartSwitch
        chassis this will return all the DPUs.

        Returns:
            A list of objects derived from ModuleBase representing all
            modules available on this chassis. On a SmartSwitch this 
            will be a list of DPU objects.
        """
        return self._module_list

    def get_module(self, index):
        """
        Retrieves module represented by (0-based) index <index>
        On a SmartSwitch index:0 will fetch DPU0 and so on

        In case of a Switch modelled as a chassis with BMC card,
        On BMC : index 0 will fetch SWITCH-HOST

        Args:
            index: An integer, the index (0-based) of the module to
            retrieve

        Returns:
            An object derived from ModuleBase representing the specified
            module
        """
        module = None

        try:
            module = self._module_list[index]
        except IndexError:
            sys.stderr.write("Module index {} out of range (0-{})\n".format(
                             index, len(self._module_list)-1))

        return module

    def get_module_index(self, module_name):
        """
        Retrieves module index from the module name

        Args:
            module_name: A string, prefixed by SUPERVISOR, LINE-CARD or FABRIC-CARD
            Ex. SUPERVISOR0, LINE-CARD1, FABRIC-CARD5
            SmartSwitch Example: DPU0, DPU1, DPU2 ... DPUX
            In case of a Switch modelled as a chassis with BMC card: SWITCH-HOST

        Returns:
            An integer, the index of the ModuleBase object in the module_list
        """
        raise NotImplementedError

    ##############################################
    # SmartSwitch methods
    ##############################################

    def get_dpu_id(self, **kwargs):
        """
        Retrieves the DPU ID for the specified DPU module on a Smart Switch chassis.

        When run on the Smart Switch chassis, it fetches the ID corresponding to provided DPU module name.
        When run on the Smart Switch DPU chassis, returns the ID of the DPU.
        This method is relevant only for Smart Switch chassis.

        Args:
            name (str, optional): The name of the DPU module (e.g., "DPU0", "DPU1").

        Returns:
            int: The DPU ID associated with the given module name.
            For example, for name "DPU0", returns 0; for "DPU1", returns 1, and so on.
        """
        raise NotImplementedError

    def is_smartswitch(self):
        """
        Checks whether the current SONiC instance is part of a Smart Switch platform.

        Returns:
            bool: True if the instance is part of a Smart Switch, False otherwise.
        """
        return False

    def is_dpu(self):
        """
        Checks whether the current SONiC instance is running on a DPU.

        Returns:
            bool: True if the instance is running on a DPU, False otherwise.
        """
        return False

    def get_dataplane_state(self):
        """
        Retrieves the status of the dataplane.

        Returns:
            bool: True if the dataplane is UP, False if it is down.
        """
        raise NotImplementedError

    def get_controlplane_state(self):
        """
        Retrieves the status of the DPU control plane.

        Returns:
            bool: True if the control plane is UP, False if it is down.
        """
        raise NotImplementedError


    ##############################################
    # Fan methods
    ##############################################

    def get_num_fans(self):
        """
        Retrieves the number of fans available on this chassis

        Returns:
            An integer, the number of fan modules available on this chassis
        """
        return len(self._fan_list)

    def get_all_fans(self):
        """
        Retrieves all fan modules available on this chassis

        Returns:
            A list of objects derived from FanBase representing all fan
            modules available on this chassis
        """
        return self._fan_list

    def get_fan(self, index):
        """
        Retrieves fan module represented by (0-based) index <index>

        Args:
            index: An integer, the index (0-based) of the fan module to
            retrieve

        Returns:
            An object dervied from FanBase representing the specified fan
            module
        """
        fan = None

        try:
            fan = self._fan_list[index]
        except IndexError:
            sys.stderr.write("Fan index {} out of range (0-{})\n".format(
                             index, len(self._fan_list)-1))

        return fan

    def get_num_fan_drawers(self):
        """
        Retrieves the number of fan drawers available on this chassis

        Returns:
            An integer, the number of fan drawers available on this chassis
        """
        return len(self._fan_drawer_list)

    def get_all_fan_drawers(self):
        """
        Retrieves all fan drawers available on this chassis

        Returns:
            A list of objects derived from FanDrawerBase representing all fan
            drawers available on this chassis
        """
        return self._fan_drawer_list

    def get_fan_drawer(self, index):
        """
        Retrieves fan drawers represented by (0-based) index <index>

        Args:
            index: An integer, the index (0-based) of the fan drawer to
            retrieve

        Returns:
            An object dervied from FanDrawerBase representing the specified fan
            drawer
        """
        fan_drawer = None

        try:
            fan_drawer = self._fan_drawer_list[index]
        except IndexError:
            sys.stderr.write("Fan drawer index {} out of range (0-{})\n".format(
                             index, len(self._fan_drawer_list)-1))

        return fan_drawer

    ##############################################
    # PSU methods
    ##############################################

    def get_num_psus(self):
        """
        Retrieves the number of power supply units available on this chassis

        Returns:
            An integer, the number of power supply units available on this
            chassis
        """
        return len(self._psu_list)

    def get_all_psus(self):
        """
        Retrieves all power supply units available on this chassis

        Returns:
            A list of objects derived from PsuBase representing all power
            supply units available on this chassis
        """
        return self._psu_list

    def get_psu(self, index):
        """
        Retrieves power supply unit represented by (0-based) index <index>

        Args:
            index: An integer, the index (0-based) of the power supply unit to
            retrieve

        Returns:
            An object dervied from PsuBase representing the specified power
            supply unit
        """
        psu = None

        try:
            psu = self._psu_list[index]
        except IndexError:
            sys.stderr.write("PSU index {} out of range (0-{})\n".format(
                             index, len(self._psu_list)-1))

        return psu

    ##############################################
    # PDB methods
    ##############################################

    def get_num_pdbs(self):
        """
        Retrieves the number of power distribution boards available on this chassis

        Returns:
            An integer, the number of power distribution boards available on this
            chassis
        """
        return len(self._pdb_list)

    def get_all_pdbs(self):
        """
        Retrieves all power distribution boards available on this chassis

        Returns:
            A list of objects derived from PdbBase representing all power
            distribution boards available on this chassis
        """
        return self._pdb_list

    def get_pdb(self, index):
        """
        Retrieves power distribution board object represented by (0-based) index <index>

        Args:
            index: An integer, the index (0-based) of the power distribution board object to
            retrieve

        Returns:
            An object dervied from PdbBase representing the specified power
            distribution board object
        """
        pdb = None

        try:
            pdb = self._pdb_list[index]
        except IndexError:
            sys.stderr.write("PDB index {} out of range (0-{})\n".format(
                             index, len(self._pdb_list)-1))

        return pdb

    ##############################################
    # THERMAL methods
    ##############################################

    def get_num_thermals(self):
        """
        Retrieves the number of thermals available on this chassis

        Returns:
            An integer, the number of thermals available on this chassis
        """
        return len(self._thermal_list)

    def get_all_thermals(self):
        """
        Retrieves all thermals available on this chassis

        Returns:
            A list of objects derived from ThermalBase representing all thermals
            available on this chassis
        """
        return self._thermal_list

    def get_thermal(self, index):
        """
        Retrieves thermal unit represented by (0-based) index <index>

        Args:
            index: An integer, the index (0-based) of the thermal to
            retrieve

        Returns:
            An object dervied from ThermalBase representing the specified thermal
        """
        thermal = None

        try:
            thermal = self._thermal_list[index]
        except IndexError:
            sys.stderr.write("THERMAL index {} out of range (0-{})\n".format(
                             index, len(self._thermal_list)-1))

        return thermal

    def get_thermal_manager(self):
        """
        Retrieves thermal manager class on this chassis
        :return: A class derived from ThermalManagerBase representing the
        specified thermal manager. ThermalManagerBase is returned as default
        """
        raise NotImplementedError

    ##############################################
    # Voltage Sensor Methods
    ##############################################

    def get_num_voltage_sensors(self):
        """
        Retrieves the number of voltage sensors available on this chassis

        Returns:
            An integer, the number of voltage sensors available on this chassis
        """
        return len(self._voltage_sensor_list)

    def get_all_voltage_sensors(self):
        """
        Retrieves all voltage sensors available on this chassis

        Returns:
            A list of objects derived from VoltageSensorBase representing all voltage 
            sensors available on this chassis
        """
        return self._voltage_sensor_list

    def get_voltage_sensor(self, index):
        """
        Retrieves voltage sensor unit represented by (0-based) index <index>

        Args:
            index: An integer, the index (0-based) of the voltage sensor to
            retrieve

        Returns:
            An object derived from VoltageSensorBase representing the specified voltage sensor
        """
        voltage_sensor = None

        try:
            voltage_sensor = self._voltage_sensor_list[index]
        except IndexError:
            sys.stderr.write("Voltage sensor index {} out of range (0-{})\n".format(
                             index, len(self._voltage_sensor_list)-1))

        return voltage_sensor

    ##############################################
    # Current Sensor Methods
    ##############################################

    def get_num_current_sensors(self):
        """
        Retrieves the number of current sensors available on this chassis

        Returns:
            An integer, the number of current sensors available on this chassis
        """
        return len(self._current_sensor_list)

    def get_all_current_sensors(self):
        """
        Retrieves all current sensors available on this chassis

        Returns:
            A list of objects derived from CurrentSensorBase representing all current
            sensors available on this chassis
        """
        return self._current_sensor_list

    def get_current_sensor(self, index):
        """
        Retrieves current sensor object represented by (0-based) index <index>

        Args:
            index: An integer, the index (0-based) of the current sensor to
            retrieve

        Returns:
            An object derived from CurrentSensorBase representing the specified current 
            sensor
        """
        current_sensor = None

        try:
            current_sensor = self._current_sensor_list[index]
        except IndexError:
            sys.stderr.write("Current sensor index {} out of range (0-{})\n".format(
                             index, len(self._current_sensor_list)-1))

        return current_sensor

    ##############################################
    # SFP methods
    ##############################################

    def construct_cpo_devices(self, cpo_data):
        """
        Construct objects representing the devices driving traffic through
        a front panel port on the chassis based on topology data in
        cpo.json

        Subclasses should implement this method on platforms that provide
        a cpo.json file.

        Args:
            cpo_data: device topology data parsed from cpo.json
        """
        raise NotImplementedError

    def _validate_port_lists(self):
        """
        Check that _sfp_list and _cpo_list follow the indexing convention:
        both are indexed by physical front panel port, with None at the
        indices driven by the other technology. A platform which has only one
        kind of port need only populate the corresponding list.
        """
        if self._port_lists_validated:
            return

        if not self._sfp_list or not self._cpo_list:
            # This is a platform that only has one type of transceiver technology.
            # We do not need to perform validation against both lists, because only
            # one will be used.
            return

        if len(self._sfp_list) != len(self._cpo_list):
            raise RuntimeError(
                "_sfp_list (length {}) and _cpo_list (length {}) must be the "
                "same length: both are indexed by physical front panel port, "
                "with None at the indices driven by the other technology".format(
                    len(self._sfp_list), len(self._cpo_list)))

        for index, (sfp, cpo) in enumerate(zip(self._sfp_list, self._cpo_list)):
            if sfp is not None and cpo is not None:
                raise RuntimeError(
                    "Physical port {} has both an SFP and a CPO object; each "
                    "port must appear in exactly one of _sfp_list and "
                    "_cpo_list".format(index))

        self._port_lists_validated = True

    def get_num_sfps(self):
        """
        Retrieves the number of sfps available on this chassis

        Returns:
            An integer, the number of sfps available on this chassis
        """
        self._validate_port_lists()
        return sum(1 for sfp in self._sfp_list if sfp is not None)

    def get_all_sfps(self):
        """
        Retrieves all sfps available on this chassis

        Returns:
            A list of objects derived from SfpBase representing all sfps
            available on this chassis
        """
        self._validate_port_lists()
        return [ sfp for sfp in self._sfp_list if sfp is not None ]

    def get_sfp(self, index):
        """
        Retrieves sfp corresponding to physical port <index>

        Args:
            index: An integer (>=0), the index of the sfp to retrieve.
                   The index should correspond to the physical port in a chassis.
                   For example:-
                   1 for Ethernet0, 2 for Ethernet4 and so on for one platform.
                   0 for Ethernet0, 1 for Ethernet4 and so on for another platform.

        Returns:
            An object dervied from SfpBase representing the specified sfp,
            or None if the port is not an SFP port
        """
        sfp = None

        self._validate_port_lists()
        try:
            sfp = self._sfp_list[index]
        except IndexError:
            sys.stderr.write("SFP index {} out of range (0-{})\n".format(
                             index, len(self._sfp_list)-1))

        return sfp

    def get_media_settings_key(self, physical_port, transceiver_dict, port_speed, lane_count):
        """
        Derive a platform-specific media settings key for the given port.

        This is an optional vendor override hook. Platforms may implement it to
        return a custom key used to look up SerDes SI settings in
        media_settings.json. When a non-None key is returned, it takes the
        highest precedence over the vendor, media and medium lane speed keys.

        Args:
            physical_port: physical port number for this logical port
            transceiver_dict: dictionary of transceiver info keyed by physical port
            port_speed: logical port speed in Mbps
            lane_count: number of lanes for this logical port

        Returns:
            A platform-specific key string, or None if the platform does not
            provide a custom key (default behavior).
        """
        return None

    def get_num_cpos(self):
        """
        Retrieves the number of CPO ports available on this chassis

        Returns:
            An integer, the number of CPO ports available on this chassis
        """
        self._validate_port_lists()
        return sum(1 for cpo in self._cpo_list if cpo is not None)

    def get_all_cpos(self):
        """
        Retrieves all CPO ports available on this chassis

        Returns:
            A list of objects derived from CpoBase representing all CPO ports
            available on this chassis
        """
        self._validate_port_lists()
        return [cpo for cpo in self._cpo_list if cpo is not None]

    def get_cpo(self, index):
        """
        Retrieves the CPO port corresponding to physical port <index>, if
        that port is driven by CPO devices.

        Args:
            index: An integer (>=0), the physical port index (same indexing as
                   get_sfp()).

        Returns:
            An object derived from CpoBase representing the specified CPO port,
            or None if the port is not a CPO port.
        """
        cpo = None
        self._validate_port_lists()
        try:
            cpo = self._cpo_list[index]
        except IndexError:
            if len(self._cpo_list) > 0:
                sys.stderr.write("CPO index {} out of range (0-{})\n".format(
                                 index, len(self._cpo_list)-1))
        return cpo

    def get_port_or_cage_type(self, index):
        """
        Retrieves sfp port or cage type corresponding to physical port <index>

        Args:
            index: An integer (>=0), the index of the sfp to retrieve.
                   The index should correspond to the physical port in a chassis.
                   For example:-
                   1 for Ethernet0, 2 for Ethernet4 and so on for one platform.
                   0 for Ethernet0, 1 for Ethernet4 and so on for another platform.

        Returns:
            The masks of all types of port or cage that can be supported on the port
            Types are defined in sfp_base.py
            Eg.
                Both SFP and SFP+ are supported on the port, the return value should be 0x0a
                which is 0x02 | 0x08
        """
        raise NotImplementedError

    ##############################################
    # System LED methods
    ##############################################

    def initizalize_system_led(self):
        """
        Initialize the system status LED.

        Returns:
            bool: True if the system LED was initialized successfully.
        """
        if device_info and device_info.is_switch_bmc():
            # BMC platforms have no controllable system LED, nothing to initialize.
            return True
        raise NotImplementedError

    def set_status_led(self, color):
        """
        Sets the state of the system LED

        Args:
            color: A string representing the color with which to set the
                   system LED

        Returns:
            bool: True if system LED state is set successfully, False if not
        """
        if device_info and device_info.is_switch_bmc():
            # BMC platforms have no controllable system LED.
            return False
        raise NotImplementedError

    def get_status_led(self):
        """
        Gets the state of the system LED

        Returns:
            A string, one of the valid LED color strings which could be vendor
            specified.
        """
        if device_info and device_info.is_switch_bmc():
            # BMC platforms have no controllable system LED.
            return "N/A"
        raise NotImplementedError

    ##############################################
    # System LED methods
    ##############################################

    def set_uid_led(self, color):
        """
        Sets the state of the system UID LED

        Args:
            color: A string representing the color with which to set the
                   system UID LED

        Returns:
            bool: True if system LED state is set successfully, False if not
        """
        raise NotImplementedError

    def get_uid_led(self):
        """
        Gets the state of the system UID LED

        Returns:
            A string, one of the valid LED color strings which could be vendor
            specified.
        """
        raise NotImplementedError

    ##############################################
    # BMC interface methods
    ##############################################

    def get_bmc_if_link_status(self):
        """
        Checks BMC USB interface link state (sysfs) and peer reachability (ping).
        Vendors may override with a platform-specific signal.

        Returns:
            tuple: (link_state: bool, message: str)
        """
        if not device_info or not (device_info.is_switch_host() or device_info.is_switch_bmc()):
            return (False, "Platform does not support BMC")

        bmc_data = device_info.get_bmc_data() or {}
        iface = bmc_data.get('bmc_if_name')
        peer_ip = bmc_data.get('bmc_addr' if device_info.is_switch_host() else 'bmc_if_addr')
        if not iface or not peer_ip:
            return (False, "BMC interface not configured in bmc.json")

        try:
            with open('/sys/class/net/{}/operstate'.format(iface)) as f:
                if f.read().strip() != 'up':
                    return (False, '{} link is down'.format(iface))
        except (IOError, OSError):
            return (False, '{} interface not found'.format(iface))

        try:
            rc = subprocess.run(
                ['ping', '-c', '1', '-W', '3', '-I', iface, peer_ip],
                capture_output=True, timeout=10).returncode
        except Exception:
            rc = 1
        if rc != 0:
            return (False, '{} peer {} unreachable'.format(iface, peer_ip))

        return (True, '')

    ##############################################
    # Other methods
    ##############################################

    def get_watchdog(self):
        """
        Retreives hardware watchdog device on this chassis

        Returns:
            An object derived from WatchdogBase representing the hardware
            watchdog device
        """
        return self._watchdog

    def get_eeprom(self):
        """
        Retreives eeprom device on this chassis

        Returns:
            An object derived from WatchdogBase representing the hardware
            eeprom device
        """
        return self._eeprom

    def get_change_event(self, timeout=0):
        """
        Returns a nested dictionary containing all devices which have
        experienced a change at chassis level

        Args:
            timeout: Timeout in milliseconds (optional). If timeout == 0,
                this method will block until a change is detected.

        Returns:
            (bool, dict):
                - True if call successful, False if not;
                - A nested dictionary where key is a device type,
                  value is a dictionary with key:value pairs in the format of
                  {'device_id':'device_event'},
                  where device_id is the device ID for this device and
                        device_event,
                             status='1' represents device inserted,
                             status='0' represents device removed.
                  Ex. {'fan':{'0':'0', '2':'1'}, 'sfp':{'11':'0'}}
                      indicates that fan 0 has been removed, fan 2
                      has been inserted and sfp 11 has been removed.
                  Specifically for SFP event, besides SFP plug in and plug out,
                  there are some other error event could be raised from SFP, when
                  these error happened, SFP eeprom will not be avalaible, XCVRD shall
                  stop to read eeprom before SFP recovered from error status.
                      status='2' I2C bus stuck,
                      status='3' Bad eeprom,
                      status='4' Unsupported cable,
                      status='5' High Temperature,
                      status='6' Bad cable.
        """
        raise NotImplementedError

    def get_elsfp_change_event(self, timeout=0):
        """
        Returns a nested dictionary containing the ELSFPs which have
        experienced a presence change at chassis level

        This is the CPO (co-packaged optics) counterpart of get_change_event().
        For a CPO port the optical engine is co-packaged and always present, so
        the ELSFP is the only removable device. Since get_change_event() is a
        single blocking event stream, ELSFP events are reported through this
        separate stream so that the CPO and the traditional transceiver tasks
        can each block on their own stream without consuming each other's
        events. Implementations must therefore not report ELSFP events on
        get_change_event().

        An ELSFP may be associated with more than one physical port. In that
        case the event is reported once for each of those physical ports.

        Args:
            timeout: Timeout in milliseconds (optional). If timeout == 0,
                this method will block until a change is detected.

        Returns:
            (bool, dict):
                - True if call successful, False if not;
                - A nested dictionary where key is the device type 'elsfp',
                  value is a dictionary with key:value pairs in the format of
                  {'device_id':'device_event'},
                  where device_id is the physical port index the ELSFP is
                  associated with and device_event,
                             status='1' represents ELSFP inserted,
                             status='0' represents ELSFP removed.
                  Ex. {'elsfp':{'1':'1', '2':'1', '11':'0'}}
                      indicates that the ELSFP shared by physical ports 1 and 2
                      has been inserted and the ELSFP on physical port 11 has
                      been removed.
                  The error statuses defined for get_change_event() ('2' I2C bus
                  stuck, '3' Bad eeprom, '4' Unsupported cable, '5' High
                  Temperature, '6' Bad cable) apply here as well.
        """
        raise NotImplementedError

    def get_bmc(self):
        """
        Get bmc device on this chassis

        Returns:
            An object derived from BMCBase representing the BMC device
        """
        return self._bmc

    def get_sed_mgmt(self):
        """
        Get SED (Self-Encrypting Drive) password management object for the platform.

        Returns:
            An object derived from SedMgmtBase, or None if SED management is not supported.
        """
        return self._sed_mgmt

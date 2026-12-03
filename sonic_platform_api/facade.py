"""The Python facade over the vendor's platform API.

GENERATED from sonic_platform_api/facade.pyi by generator/generate.py.  Do not
edit: regenerate.  Adding a field or a row is one edit, to the stub.

Every base-class call here goes through `_call`, which treats a `None` return
exactly as it treats `NotImplementedError`.  That is not a simplification --
it is what every daemon's own `try_get()` already does (thermalctld:104,
psud:272, chassisd:183, sensormond:36, bmcctld:297), and the facade has to
reproduce it or the rows it publishes differ from the rows the Python daemons
publish today.
"""

import enum
import numbers
import re
from typing import Literal

from . import _escape_hatch

# Base-class methods a consumer reaches that this facade deliberately does not
# declare, and why.  Here at runtime as well as in the stub so that the answer
# to "why is there no get_num_psus" is in the module somebody is reading.
OMITTED = (
    ("ChassisBase.get_num_components", "len(get_components())"),
    ("ChassisBase.get_num_fans", "len(get_fans())"),
    ("ChassisBase.get_num_fan_drawers", "len(get_fan_drawers())"),
    ("ChassisBase.get_num_modules", "len(get_modules())"),
    ("ChassisBase.get_num_psus", "len(get_psus())"),
    ("ChassisBase.get_num_pdbs", "len(get_psus()) filtered on kind"),
    ("ChassisBase.get_num_thermals", "len(get_thermals())"),
    ("ChassisBase.get_num_sfps", "the caller supplies physical indices from port_config"),
    ("ModuleBase.get_num_components", "len(get_components()) filtered on parent"),
    ("ModuleBase.get_num_fans", "len(get_fans()) filtered on parent"),
    ("ModuleBase.get_num_psus", "len(get_psus()) filtered on parent"),
    ("ModuleBase.get_num_thermals", "len(get_thermals()) filtered on parent"),
    ("ModuleBase.get_num_sfps", "the caller supplies physical indices from port_config"),
    ("PsuBase.get_num_fans", "len(get_fans()) filtered on parent"),
    ("PsuBase.get_num_thermals", "len(get_thermals()) filtered on parent"),
    ("FanDrawerBase.get_num_fans", "len(get_fans()) filtered on parent"),
    ("LiquidCoolingBase.get_num_leak_sensors", "len(get_leak_sensors())"),
    ("ChassisBase.get_component", "rows are addressed by key"),
    ("ChassisBase.get_fan", "rows are addressed by key"),
    ("ChassisBase.get_fan_drawer", "rows are addressed by key"),
    ("ChassisBase.get_module", "rows are addressed by key"),
    ("ChassisBase.get_psu", "rows are addressed by key"),
    ("ChassisBase.get_pdb", "rows are addressed by key"),
    ("ChassisBase.get_thermal", "rows are addressed by key"),
    ("ModuleBase.get_component", "rows are addressed by key"),
    ("ModuleBase.get_fan", "rows are addressed by key"),
    ("ModuleBase.get_psu", "rows are addressed by key"),
    ("ModuleBase.get_thermal", "rows are addressed by key"),
    ("ModuleBase.get_sfp", "rows are addressed by key"),
    ("PsuBase.get_fan", "rows are addressed by key"),
    ("PsuBase.get_thermal", "rows are addressed by key"),
    ("FanDrawerBase.get_fan", "rows are addressed by key"),
    ("SfpBase.get_thermal", "rows are addressed by key"),
    ("ChassisBase.get_all_fans", "already reached through drawer, module or PSU"),
    ("ChassisBase.get_all_sfps", "filtered list positions are not physical port indices"),
    ("ModuleBase.get_all_sfps", "the caller supplies physical indices to get_sfps"),
    ("LiquidCoolingBase.get_leak_sensor_status", "duplicate of get_all_leak_sensors"),
    ("SensorFs.get_name", "SensorInfo column, read through SensorBase"),
    ("SensorFs.get_value", "SensorInfo column"),
    ("SensorFs.get_position_in_parent", "SensorInfo column"),
    ("SensorFs.get_high_threshold", "SensorInfo column"),
    ("SensorFs.get_low_threshold", "SensorInfo column"),
    ("SensorFs.get_high_critical_threshold", "SensorInfo column"),
    ("SensorFs.get_low_critical_threshold", "SensorInfo column"),
    ("SensorFs.get_minimum_recorded", "SensorInfo column"),
    ("SensorFs.get_maximum_recorded", "SensorInfo column"),
    ("SensorFs.set_high_threshold", "set_sensor_high_threshold"),
    ("SensorFs.set_low_threshold", "set_sensor_low_threshold"),
    ("VoltageSensorBase.get_type", "SensorInfo.kind, fixed by the source"),
    ("VoltageSensorBase.get_unit", "SensorInfo column, read through SensorBase"),
    ("CurrentSensorBase.get_type", "SensorInfo.kind, fixed by the source"),
    ("CurrentSensorBase.get_unit", "SensorInfo column, read through SensorBase"),
    ("SensorBase.get_type", "SensorInfo.kind, fixed by the source"),
    ("PdbBase.get_voltage", "PsuBase.get_voltage; PdbBase delegates to it"),
    ("PdbBase.get_current", "PsuBase.get_current; PdbBase delegates to it"),
    ("PdbBase.get_power", "PsuBase.get_power; PdbBase delegates to it"),
    ("BMCWatchdog.arm", "WatchdogBase.arm; BMCWatchdog overrides it"),
    ("BMCWatchdog.disarm", "WatchdogBase.disarm"),
    ("BMCWatchdog.is_armed", "WatchdogBase.is_armed"),
    ("BMCWatchdog.get_remaining_time", "WatchdogBase.get_remaining_time"),
    ("LeakSensorProfileBase.get_type", "LeakProfile.type"),
    ("LeakSensorProfileBase.get_leak_max_minor_duration_sec", "LeakProfile.max_minor_duration_sec"),
    ("PlatformBase.get_chassis", "the bridge\u0027s constructor, not a facade call"),
    ("ModuleBase.get_state_db", "the caller opens its own DB connection"),
)

# What a consumer reaches that a later phase declares, and why not yet.
DEFERRED = (
    ("ChassisBase.get_cpo", "the CPO phase: co-packaged optics ports are not yet covered"),
    ("ChassisBase.get_port_or_cage_type", "transceivers: the sonic_xcvr phase"),
    ("SfpBase.get_num_thermals", "transceivers: the sonic_xcvr phase"),
    ("SfpBase.get_power_override", "transceivers: the sonic_xcvr phase"),
    ("SfpBase.get_rx_los", "transceivers: the sonic_xcvr phase"),
    ("SfpBase.get_rx_power", "transceivers: the sonic_xcvr phase"),
    ("SfpBase.get_tx_bias", "transceivers: the sonic_xcvr phase"),
    ("SfpBase.get_tx_disable", "transceivers: the sonic_xcvr phase"),
    ("SfpBase.get_tx_disable_channel", "transceivers: the sonic_xcvr phase"),
    ("SfpBase.get_tx_fault", "transceivers: the sonic_xcvr phase"),
    ("SfpBase.get_tx_power", "transceivers: the sonic_xcvr phase"),
    ("SfpBase.set_power", "transceivers: the sonic_xcvr phase"),
    ("SfpBase.set_power_override", "transceivers: the sonic_xcvr phase"),
    ("SfpBase.tx_disable", "transceivers: the sonic_xcvr phase"),
    ("SfpBase.tx_disable_channel", "transceivers: the sonic_xcvr phase"),
    ("PcieBase.get_pcie_device", "the CLI phase: only pcieutil reaches it"),
    ("PcieUtil.get_pcie_device", "the CLI phase: only pcieutil reaches it"),
    ("PcieUtil.dump_conf_yaml", "the CLI phase: only pcieutil reaches it"),
    ("StorageBase.get_vendor_output", "the CLI phase: only ssdutil --vendor reaches it"),
    ("SsdUtil.get_vendor_output", "the CLI phase: only ssdutil --vendor reaches it"),
    ("EmmcUtil.get_vendor_output", "the CLI phase: only ssdutil --vendor reaches it"),
    ("UsbUtil.get_vendor_output", "the CLI phase: only ssdutil --vendor reaches it"),
)

# Implemented Json results whose schemas still need typed declarations.
DEFERRED_JSON = (
    ("sfp_get_transceiver_info", "typed module identity and vendor extensions"),
    ("sfp_get_transceiver_info_firmware_versions", "typed firmware versions"),
    ("sfp_get_transceiver_status", "typed module and lane status"),
    ("sfp_get_transceiver_status_flags", "typed module and lane flags"),
    ("sfp_get_transceiver_dom_real_value", "typed DOM readings with units"),
    ("sfp_get_transceiver_dom_flags", "typed DOM alarm and warning flags"),
    ("sfp_get_transceiver_threshold_info", "typed thresholds with units"),
    ("sfp_get_transceiver_pm", "typed legacy performance monitoring"),
    ("sfp_get_transceiver_vdm_real_value_basic", "typed VDM readings with units"),
    ("sfp_get_transceiver_vdm_real_value_statistic", "typed VDM statistics"),
    ("sfp_get_transceiver_vdm_flags", "typed VDM alarm and warning flags"),
    ("sfp_get_transceiver_vdm_thresholds", "typed VDM thresholds with units"),
    ("sfp_get_application_advertisement", "typed CMIS applications"),
    ("sfp_get_datapath_state", "typed per-lane datapath states"),
    ("sfp_get_config_datapath_hostlane_status", "typed per-lane configuration status"),
    ("sfp_get_dpinit_pending", "typed per-lane initialization status"),
)


LedColor = Literal["green", "amber", "red", "off"]
FanKind = Literal["drawer", "module", "psu", "pdb"]
PowerEntityKind = Literal["psu", "pdb"]
ThermalKind = Literal["chassis", "psu", "pdb", "module", "module_psu"]
ModuleType = Literal["SUPERVISOR", "LINE-CARD", "FABRIC-CARD", "DPU", "SWITCH-HOST"]
ModuleStatus = Literal["Empty", "Offline", "PoweredDown", "Present", "Fault", "ProvisionReady", "ProvisionPending", "Provisioned", "Online"]
SensorKind = Literal["voltage", "current"]
EepromUpdate = Literal["updated", "read_failed", "update_failed"]
LeakSeverity = Literal["MINOR", "CRITICAL"]
ChangeEventKind = Literal["removed", "inserted", "i2c_stuck", "bad_eeprom", "unsupported_cable", "high_temperature", "bad_cable"]


class DeviceNotFound(KeyError):
    """No device at a key: one that names nothing, or that is not a key at all.

    A `KeyError`, which is what a lookup that found nothing has always been
    in Python; its own class so that a `KeyError` a vendor's getter raises --
    a dictionary miss in a sysfs table -- is not taken for one.  The Rust
    bridge maps this class, and only this class, to `PlatformError::NotFound`.
    """


def _call(fn, default=None, as_text=False):
    """Invoke a base-class getter, or say it is not there.

    A missing getter, a raised `NotImplementedError`, or a returned None
    yields the default. With `as_text=True`, return Python's `str()` of every
    other answer, including a returned `NotImplementedError` class. In the
    ordinary mode that class also yields the default.
    """
    if fn is None:
        return default
    try:
        r = fn()
    except NotImplementedError:
        return default
    if as_text and r is not None:
        return str(r)
    if r is None or r is NotImplementedError:
        return default
    return r


def _get(obj, name):
    return getattr(obj, name, None)


def _call_unsupported_default(fn, default):
    """Default only an unsupported getter; None remains an unknown reading."""
    if fn is None:
        return default
    try:
        value = fn()
    except NotImplementedError:
        return default
    return default if value is NotImplementedError else value


_UNSUPPORTED = object()


def _cached_call(reads, key, fn, unsupported=None):
    """Read once per row, preserving unsupported separately from explicit None."""
    if key not in reads:
        try:
            reads[key] = (True, _call_unsupported_default(fn, _UNSUPPORTED))
        except Exception as error:
            reads[key] = (False, error)
    succeeded, value = reads[key]
    if not succeeded:
        raise value
    return unsupported if value is _UNSUPPORTED else value


def _iter(seq):
    return seq if seq is not None else ()


def _pairs(mapping):
    """A mapping as (key, value) pairs, in the order the platform read them.

    Nothing for a platform that answered something other than a mapping: this
    runs in a polling loop, and the alternative is an AttributeError every
    cycle on hardware that is merely unusual.
    """
    return mapping.items() if hasattr(mapping, 'items') else ()


def _one(obj):
    """A singular accessor as a list of at most one.

    `get_watchdog()` answers one object or nothing.  Iterating it directly
    would be a TypeError on most platforms, and on one that answered a string
    it would be one row per character.
    """
    return () if obj is None else (obj,)


def _default(v, d):
    return d if v is None else v


def _at(v, i):
    """One slot of a fixed-arity tuple return.

    A platform that answered with something unindexable, or with a shorter
    tuple than the base class documents, reads as absent rather than as a
    crash in a polling loop.

    A platform that answered a bare string instead of the tuple means the
    whole string, the way chassisd reads `get_midplane_down_reason()`: it is
    the first slot, and there is no second.  Indexing it would split the
    reason into characters.
    """
    if v is None:
        return None
    if isinstance(v, str):
        return v if i == 0 else None
    try:
        return v[i]
    except (TypeError, IndexError, KeyError):
        return None


_KEY_STEP = re.compile(r'^([a-z][a-z0-9_]*)(?:\[(0|[1-9][0-9]*)\])?$')


def _parse_key(key):
    """A DeviceKey as its steps: (collection, position or None), outermost first.

    `DeviceNotFound` for anything that is not one, the same error an unknown
    key raises: a caller that built a key by hand has no device to act on
    either way.
    """
    if not isinstance(key, str) or not key:
        raise DeviceNotFound('not a device key: %r' % (key,))
    path = []
    for step in key.split('/'):
        m = _KEY_STEP.match(step)
        if m is None:
            raise DeviceNotFound('not a device key: %r' % (key,))
        path.append((m.group(1), None if m.group(2) is None else int(m.group(2))))
    return tuple(path)


def _shape(path):
    """What a key says about the source that made it: the collections, and
    which steps carry a position."""
    return tuple((name, pos is not None) for name, pos in path)


def _nth(seq, pos):
    """The device at `pos` in a collection, or None past its end."""
    items = list(_iter(seq))
    return items[pos] if pos < len(items) else None


def _indices(values):
    """Physical port indices, never negative list positions or booleans."""
    for index in values:
        if type(index) is not int or not 0 <= index <= 0xffffffff:
            raise ValueError('physical port index must be a non-negative u32')
        yield index


def _indexed(obj, getter, index):
    fn = _get(obj, getter)
    return _call(None if fn is None else lambda: fn(index))


def _fmt(v, template, parent, i, **fixed):
    """A name, or the key its consumers already publish it under.  `fixed`
    are the fields the source sets that the template also names, a sensor's
    `{kind}`."""
    if v is not None:
        return str(v)
    return template.format(parent=parent, i=i + 1, **fixed)


def _present(v, missing):
    """A parent's name, or None where it answered one of `missing`.

    `FlattenSource(parent_missing=...)`.  Mellanox's virtual fan drawer is
    named 'N/A' (fan_drawer.py:118), and thermalctld publishes its fans under
    the chassis rather than under a drawer called that (thermalctld:450-456).
    """
    if v is None or str(v) in missing:
        return None
    return v


def _raw(v):
    """What a parent answered, as thermalctld publishes it: `str(try_get())`."""
    return 'N/A' if v is None else str(v)


def _text(v):
    """A column the stub declares as a string: `str`, or one of a fixed set.

    The Python daemons publish these with `str()`, so whatever a vendor
    answers with is publishable.  The Rust bridge downcasts to `str`, and one
    column that is not took the whole row read with it.  Two answers do that:

    - an `enum.Enum` whose *value* is the string -- mlnx's
      `get_leak_severity()`.  It crosses as that value, which is what a
      Python caller comparing it to the string sees.
    - anything else that is not a string -- accton's PDDF fan answers
      `get_direction()` with False when the read fails, and thermalctld
      publishes "False".  It crosses as `str()` of itself.

    Normalising here rather than in the bridge keeps the two sides reading the
    same declaration: the stub says the column is a string, so it crosses as
    one.
    """
    if v is None or isinstance(v, str):
        return v
    if isinstance(v, enum.Enum):
        v = v.value
    return v if isinstance(v, str) else str(v)


def _call_with_name(name_fn, fn):
    """`WithName()`: a getter that takes the device's own name.

    `ModuleBase.get_module_state_transition(module_name)` is one; Python passes
    the name too (`chassisd:1271`).  Called with no argument it raises, and
    since a row is built eagerly that one column takes the whole row with it --
    on a SmartSwitch NPU it left chassisd logging "Failed to read the modules"
    every cycle with no CHASSIS_MIDPLANE_TABLE published.

    The name is read through the same `get_name()` the row's own `name` column
    uses, so the two cannot drift apart.
    """
    if fn is None:
        return None
    name = _call(name_fn)
    if name is None:
        return None
    try:
        r = fn(name)
    except NotImplementedError:
        return None
    return None if (r is None or r is NotImplementedError) else r


def _call_narrowed(fn):
    """`Narrowed()`: a vendor that narrowed the signature has no answer here.

    `ChassisBase.get_dpu_id` is `(self, **kwargs)` in the base class and
    `(self, name)` on Mellanox, so the zero-argument call the row makes raises
    TypeError on a SmartSwitch NPU.  The row is built eagerly, so without this
    that one column takes the whole `ChassisInfo` with it -- and the caller
    that only wanted `is_smartswitch` reads None and concludes the platform is
    a fixed switch.

    Narrow on purpose: `_call` does not catch TypeError, because everywhere
    else a TypeError means the generator emitted the wrong call.
    """
    if fn is None:
        return None
    try:
        return _call(fn)
    except TypeError:
        return None



class _LeakSensorSnapshot(object):
    """One cycle's readings, cached before aggregate classification."""
    def __init__(self, sensor):
        self._sensor = sensor
        self._readings = {}
        for method in ('get_name', 'is_leak_sensor_ok', 'is_leak', 'get_leak_severity'):
            self._readings[method] = _call(_get(sensor, method))
        self._readings['is_test_leak'] = bool(
            self._readings['is_leak_sensor_ok'] and self._readings['is_leak']
            and _call(_get(sensor, 'is_test_leak')) is True)
        self._include_profile = True
    def __getattr__(self, name):
        if name in self._readings:
            return lambda: self._readings[name]
        return getattr(self._sensor, name, None)
    def get_leak_profile(self):
        if not self._include_profile:
            return None
        return _call(_get(self._sensor, 'get_leak_profile'))

def _leak_snapshot_sensors(sensors):
    readings = [_LeakSensorSnapshot(sensor) for sensor in _iter(sensors)]
    physical = any(sensor.is_leak_sensor_ok() and sensor.is_leak()
                   and not sensor.is_test_leak() for sensor in readings)
    for sensor in readings:
        sensor._include_profile = not (physical and sensor.is_test_leak())
    return readings


def _truthy(v):
    """`Truthy()`: the field is used in a boolean context, so evaluate it as one.

    `LeakageSensorBase.is_leak` is declared bool but Mellanox answers the
    string 'N/A' when the sysfs read fails (liquid_cooling.py:46-57), and the
    Python daemon's `if sensor_is_leak:` (thermalctld:676) therefore treats it
    as leaking.  Normalising the sentinel to None instead would make a failed
    leak sensor read as "not leaking" -- the one direction that matters, since
    bmcctld cuts power on CRITICAL and would never see one.

    None stays None: `if None:` is false in Python too, so an absent reading
    keeps behaving the way the daemon already expects.

    An action's bool answer goes through here too, for the same reason: its
    caller reads it as `if not answer:`.
    """
    return None if v is None else bool(v)


def _scalar(v, sentinels, coerce_from):
    """`Observed()`: a sentinel is a missing reading, not a value.

    Vendors return the number as int, str or a numpy scalar as readily as
    float, at positions the base class documents as float.  Both this and the
    Rust bridge normalise through the same declared table, so the two sides
    cannot disagree about what "no reading" looks like.

    A number that is neither an `int` nor a `float` keeps its fraction: an
    integral one (`numpy.int64`) becomes an int, anything else that converts
    (`Decimal`, `numpy.float32`) becomes a float.  Trying `int()` first
    truncated `Decimal('45.7')` to 45.  A string is the other way round:
    `int()` first keeps every digit of a whole number past 2**53, and
    '45.7', which `int()` refuses, is left to the `str` rule.  Where the
    column is an integer, the bridge narrows it, as it does a float.
    """
    if v is None:
        return None
    for s in sentinels:
        if v == s:
            return None
    if isinstance(v, bool):
        return None
    if isinstance(v, (int, float)):
        return v
    for kind in coerce_from:
        if kind == 'str' and isinstance(v, str):
            try:
                return float(v)
            except ValueError:
                return None
        if kind == 'int':
            if isinstance(v, str):
                try:
                    return int(v)
                except ValueError:
                    continue
            if isinstance(v, numbers.Integral):
                return int(v)
            try:
                return float(v)
            except (TypeError, ValueError):
                pass
    return None



class ThermalInfo(object):
    """One temperature sensor, wherever in the tree it is mounted."""

    __slots__ = ('name', 'kind', 'parent_name', 'key', 'parent_key', 'position_in_parent', 'temperature', 'is_replaceable', 'min_recorded', 'max_recorded', 'high_threshold', 'low_threshold', 'high_critical_threshold', 'low_critical_threshold', 'error', 'error_repr', 'error_column', )

    def __init__(self, **fields):
        """Keyword-only, and uniform across every row.

        Spelling the columns out again here would duplicate `__slots__`, which
        is the list the stub already carries -- and a constructor that drifts
        from it is exactly what the generator exists to prevent.
        """
        for key in self.__slots__:
            setattr(self, key, fields.pop(key, None))
        if fields:
            raise TypeError('ThermalInfo got unexpected field(s): %s'
                            % ', '.join(sorted(fields)))

    def __repr__(self):
        return 'ThermalInfo(%s)' % ', '.join(
            '%s=%r' % (k, getattr(self, k)) for k in self.__slots__)

    def __eq__(self, other):
        if not isinstance(other, ThermalInfo):
            return NotImplemented
        return all(getattr(self, k) == getattr(other, k) for k in self.__slots__)


class FanInfo(object):
    """One fan.  `kind` says where it is mounted, which is what decides
    whether `drawer_name` means anything."""

    __slots__ = ('name', 'kind', 'parent_name', 'key', 'parent_key', 'drawer_name', 'position_in_parent', 'is_replaceable', 'presence', 'speed_pct', 'target_speed_pct', 'is_under_speed', 'is_over_speed', 'status', 'direction', 'model', 'serial', 'status_led', 'error', 'error_repr', 'error_column', )

    def __init__(self, **fields):
        """Keyword-only, and uniform across every row.

        Spelling the columns out again here would duplicate `__slots__`, which
        is the list the stub already carries -- and a constructor that drifts
        from it is exactly what the generator exists to prevent.
        """
        for key in self.__slots__:
            setattr(self, key, fields.pop(key, None))
        if fields:
            raise TypeError('FanInfo got unexpected field(s): %s'
                            % ', '.join(sorted(fields)))

    def __repr__(self):
        return 'FanInfo(%s)' % ', '.join(
            '%s=%r' % (k, getattr(self, k)) for k in self.__slots__)

    def __eq__(self, other):
        if not isinstance(other, FanInfo):
            return NotImplemented
        return all(getattr(self, k) == getattr(other, k) for k in self.__slots__)


class FanDrawerInfo(object):
    """One fan drawer: the field-replaceable unit a chassis fan sits in."""

    __slots__ = ('name', 'key', 'position_in_parent', 'presence', 'status', 'is_replaceable', 'model', 'serial', 'status_led', 'maximum_consumed_power', 'name_text', 'error', 'error_repr', 'error_column', )

    def __init__(self, **fields):
        """Keyword-only, and uniform across every row.

        Spelling the columns out again here would duplicate `__slots__`, which
        is the list the stub already carries -- and a constructor that drifts
        from it is exactly what the generator exists to prevent.
        """
        for key in self.__slots__:
            setattr(self, key, fields.pop(key, None))
        if fields:
            raise TypeError('FanDrawerInfo got unexpected field(s): %s'
                            % ', '.join(sorted(fields)))

    def __repr__(self):
        return 'FanDrawerInfo(%s)' % ', '.join(
            '%s=%r' % (k, getattr(self, k)) for k in self.__slots__)

    def __eq__(self, other):
        if not isinstance(other, FanDrawerInfo):
            return NotImplemented
        return all(getattr(self, k) == getattr(other, k) for k in self.__slots__)


class PsuInfo(object):
    """A PSU or a PDB.  `PdbBase` extends `PsuBase` and psud publishes both
    into the same table, so they are one row type with a `kind`."""

    __slots__ = ('name', 'kind', 'key', 'position_in_parent', 'presence', 'is_replaceable', 'model', 'serial', 'revision', 'power_good', 'status_led', 'voltage', 'current', 'power', 'input_voltage', 'input_current', 'input_power', 'temperature', 'temperature_high_threshold', 'voltage_high_threshold', 'voltage_low_threshold', 'maximum_supplied_power', 'maximum_supplied_power_for_budget', 'power_warning_suppress_threshold', 'power_critical_threshold', )

    def __init__(self, **fields):
        """Keyword-only, and uniform across every row.

        Spelling the columns out again here would duplicate `__slots__`, which
        is the list the stub already carries -- and a constructor that drifts
        from it is exactly what the generator exists to prevent.
        """
        for key in self.__slots__:
            setattr(self, key, fields.pop(key, None))
        if fields:
            raise TypeError('PsuInfo got unexpected field(s): %s'
                            % ', '.join(sorted(fields)))

    def __repr__(self):
        return 'PsuInfo(%s)' % ', '.join(
            '%s=%r' % (k, getattr(self, k)) for k in self.__slots__)

    def __eq__(self, other):
        if not isinstance(other, PsuInfo):
            return NotImplemented
        return all(getattr(self, k) == getattr(other, k) for k in self.__slots__)


class ChassisInfo(object):
    """The chassis itself.  A singleton: there is one, and it is the device."""

    __slots__ = ('name', 'presence', 'model', 'serial', 'revision', 'status', 'base_mac', 'is_modular_chassis', 'is_smartswitch', 'is_dpu', 'is_bmc', 'is_liquid_cooled', 'reboot_cause', 'reboot_cause_detail', 'my_slot', 'supervisor_slot', 'dpu_id', 'dataplane_state', 'controlplane_state', 'status_led', )

    def __init__(self, **fields):
        """Keyword-only, and uniform across every row.

        Spelling the columns out again here would duplicate `__slots__`, which
        is the list the stub already carries -- and a constructor that drifts
        from it is exactly what the generator exists to prevent.
        """
        for key in self.__slots__:
            setattr(self, key, fields.pop(key, None))
        if fields:
            raise TypeError('ChassisInfo got unexpected field(s): %s'
                            % ', '.join(sorted(fields)))

    def __repr__(self):
        return 'ChassisInfo(%s)' % ', '.join(
            '%s=%r' % (k, getattr(self, k)) for k in self.__slots__)

    def __eq__(self, other):
        if not isinstance(other, ChassisInfo):
            return NotImplemented
        return all(getattr(self, k) == getattr(other, k) for k in self.__slots__)


class ModuleInfo(object):
    """One line card, fabric card, supervisor or DPU."""

    __slots__ = ('name', 'parent_name', 'key', 'parent_key', 'position_in_parent', 'presence', 'status', 'is_replaceable', 'model', 'serial', 'description', 'slot', 'type', 'oper_status', 'base_mac', 'dpu_id', 'maximum_consumed_power', 'midplane_ip', 'is_midplane_reachable', 'state_transition', 'name_text', 'presence_text', 'replaceable_text', 'slot_text', 'oper_status_text', 'shutdown_allowed', )

    def __init__(self, **fields):
        """Keyword-only, and uniform across every row.

        Spelling the columns out again here would duplicate `__slots__`, which
        is the list the stub already carries -- and a constructor that drifts
        from it is exactly what the generator exists to prevent.
        """
        for key in self.__slots__:
            setattr(self, key, fields.pop(key, None))
        if fields:
            raise TypeError('ModuleInfo got unexpected field(s): %s'
                            % ', '.join(sorted(fields)))

    def __repr__(self):
        return 'ModuleInfo(%s)' % ', '.join(
            '%s=%r' % (k, getattr(self, k)) for k in self.__slots__)

    def __eq__(self, other):
        if not isinstance(other, ModuleInfo):
            return NotImplemented
        return all(getattr(self, k) == getattr(other, k) for k in self.__slots__)


class ComponentInfo(object):
    """One field-upgradeable component: a BIOS, a CPLD, an FPGA, an SSD."""

    __slots__ = ('name', 'parent_name', 'key', 'parent_key', 'description', 'firmware_version', )

    def __init__(self, **fields):
        """Keyword-only, and uniform across every row.

        Spelling the columns out again here would duplicate `__slots__`, which
        is the list the stub already carries -- and a constructor that drifts
        from it is exactly what the generator exists to prevent.
        """
        for key in self.__slots__:
            setattr(self, key, fields.pop(key, None))
        if fields:
            raise TypeError('ComponentInfo got unexpected field(s): %s'
                            % ', '.join(sorted(fields)))

    def __repr__(self):
        return 'ComponentInfo(%s)' % ', '.join(
            '%s=%r' % (k, getattr(self, k)) for k in self.__slots__)

    def __eq__(self, other):
        if not isinstance(other, ComponentInfo):
            return NotImplemented
        return all(getattr(self, k) == getattr(other, k) for k in self.__slots__)


class SensorInfo(object):
    """One voltage or current sensor.

    `kind` rather than two row types: the columns are identical, the daemon
    publishes them to two tables off the same loop, and a consumer that wanted
    only one filters."""

    __slots__ = ('name', 'kind', 'parent_name', 'key', 'parent_key', 'position_in_parent', 'value', 'is_replaceable', 'unit', 'min_recorded', 'max_recorded', 'high_threshold', 'low_threshold', 'high_critical_threshold', 'low_critical_threshold', 'error', 'error_repr', 'error_column', )

    def __init__(self, **fields):
        """Keyword-only, and uniform across every row.

        Spelling the columns out again here would duplicate `__slots__`, which
        is the list the stub already carries -- and a constructor that drifts
        from it is exactly what the generator exists to prevent.
        """
        for key in self.__slots__:
            setattr(self, key, fields.pop(key, None))
        if fields:
            raise TypeError('SensorInfo got unexpected field(s): %s'
                            % ', '.join(sorted(fields)))

    def __repr__(self):
        return 'SensorInfo(%s)' % ', '.join(
            '%s=%r' % (k, getattr(self, k)) for k in self.__slots__)

    def __eq__(self, other):
        if not isinstance(other, SensorInfo):
            return NotImplemented
        return all(getattr(self, k) == getattr(other, k) for k in self.__slots__)


class LeakProfile(object):
    """A named leak policy, published once at start-up.

    Separate from `LeakSensorInfo` because the daemon publishes it to its own
    table once rather than every cycle, and because several sensors share one."""

    __slots__ = ('type', 'max_minor_duration_sec', )

    def __init__(self, **fields):
        """Keyword-only, and uniform across every row.

        Spelling the columns out again here would duplicate `__slots__`, which
        is the list the stub already carries -- and a constructor that drifts
        from it is exactly what the generator exists to prevent.
        """
        for key in self.__slots__:
            setattr(self, key, fields.pop(key, None))
        if fields:
            raise TypeError('LeakProfile got unexpected field(s): %s'
                            % ', '.join(sorted(fields)))

    def __repr__(self):
        return 'LeakProfile(%s)' % ', '.join(
            '%s=%r' % (k, getattr(self, k)) for k in self.__slots__)

    def __eq__(self, other):
        if not isinstance(other, LeakProfile):
            return NotImplemented
        return all(getattr(self, k) == getattr(other, k) for k in self.__slots__)


class LeakSensorInfo(object):
    """One liquid-cooling leak sensor."""

    __slots__ = ('name', 'parent_name', 'sensor_type', 'location', 'is_leak', 'is_ok', 'severity', 'profile_type', 'profile_max_minor_duration_sec', 'is_test', )

    def __init__(self, **fields):
        """Keyword-only, and uniform across every row.

        Spelling the columns out again here would duplicate `__slots__`, which
        is the list the stub already carries -- and a constructor that drifts
        from it is exactly what the generator exists to prevent.
        """
        for key in self.__slots__:
            setattr(self, key, fields.pop(key, None))
        if fields:
            raise TypeError('LeakSensorInfo got unexpected field(s): %s'
                            % ', '.join(sorted(fields)))

    def __repr__(self):
        return 'LeakSensorInfo(%s)' % ', '.join(
            '%s=%r' % (k, getattr(self, k)) for k in self.__slots__)

    def __eq__(self, other):
        if not isinstance(other, LeakSensorInfo):
            return NotImplemented
        return all(getattr(self, k) == getattr(other, k) for k in self.__slots__)


class WatchdogInfo(object):
    """The hardware watchdog.  A singleton per chassis."""

    __slots__ = ('is_armed', 'remaining_time', )

    def __init__(self, **fields):
        """Keyword-only, and uniform across every row.

        Spelling the columns out again here would duplicate `__slots__`, which
        is the list the stub already carries -- and a constructor that drifts
        from it is exactly what the generator exists to prevent.
        """
        for key in self.__slots__:
            setattr(self, key, fields.pop(key, None))
        if fields:
            raise TypeError('WatchdogInfo got unexpected field(s): %s'
                            % ', '.join(sorted(fields)))

    def __repr__(self):
        return 'WatchdogInfo(%s)' % ', '.join(
            '%s=%r' % (k, getattr(self, k)) for k in self.__slots__)

    def __eq__(self, other):
        if not isinstance(other, WatchdogInfo):
            return NotImplemented
        return all(getattr(self, k) == getattr(other, k) for k in self.__slots__)


class SfpInfo(object):
    """A chassis transceiver slot, including empty cages.

    Inventory does not read EEPROM or latched flags. Reads and actions address
    the key individually so a presence check cannot consume a DOM alarm, and
    CMIS bring-up need not decode an entire module for one state field.
    `index` is the vendor's physical port index, also used by change events;
    it is never a position in get_all_sfps()."""

    __slots__ = ('key', 'index', )

    def __init__(self, **fields):
        """Keyword-only, and uniform across every row.

        Spelling the columns out again here would duplicate `__slots__`, which
        is the list the stub already carries -- and a constructor that drifts
        from it is exactly what the generator exists to prevent.
        """
        for key in self.__slots__:
            setattr(self, key, fields.pop(key, None))
        if fields:
            raise TypeError('SfpInfo got unexpected field(s): %s'
                            % ', '.join(sorted(fields)))

    def __repr__(self):
        return 'SfpInfo(%s)' % ', '.join(
            '%s=%r' % (k, getattr(self, k)) for k in self.__slots__)

    def __eq__(self, other):
        if not isinstance(other, SfpInfo):
            return NotImplemented
        return all(getattr(self, k) == getattr(other, k) for k in self.__slots__)


class ChangeEvent(object):
    """One device that changed, out of the two-level mapping the base class
    returns.

    `{'fan': {'0': '0', '2': '1'}, 'sfp': {'11': '0'}}` becomes three rows.
    The nesting carries no information a row cannot: the outer key is the
    device type and the inner key is the device id, and a consumer that wanted
    them grouped can group them."""

    __slots__ = ('device_type', 'device_id', 'status', 'kind', )

    def __init__(self, **fields):
        """Keyword-only, and uniform across every row.

        Spelling the columns out again here would duplicate `__slots__`, which
        is the list the stub already carries -- and a constructor that drifts
        from it is exactly what the generator exists to prevent.
        """
        for key in self.__slots__:
            setattr(self, key, fields.pop(key, None))
        if fields:
            raise TypeError('ChangeEvent got unexpected field(s): %s'
                            % ', '.join(sorted(fields)))

    def __repr__(self):
        return 'ChangeEvent(%s)' % ', '.join(
            '%s=%r' % (k, getattr(self, k)) for k in self.__slots__)

    def __eq__(self, other):
        if not isinstance(other, ChangeEvent):
            return NotImplemented
        return all(getattr(self, k) == getattr(other, k) for k in self.__slots__)


class ChangeEventBatch(object):
    """What one `get_change_event` call answered.

    `ok` is carried rather than raised on.  It reads like a success flag and
    is not one: `ok=False` is how a platform reports a system-level event,
    with the detail in the mapping under the key the daemon watches for
    (xcvrd:301-323 maps the pair to SYSTEM_NOT_READY or SYSTEM_FAIL).  A
    facade that raised on it would delete that path.

    `ok=True` with no events is the ordinary timeout: nothing changed."""

    __slots__ = ('ok', 'events', )

    def __init__(self, **fields):
        """Keyword-only, and uniform across every row.

        Spelling the columns out again here would duplicate `__slots__`, which
        is the list the stub already carries -- and a constructor that drifts
        from it is exactly what the generator exists to prevent.
        """
        for key in self.__slots__:
            setattr(self, key, fields.pop(key, None))
        if fields:
            raise TypeError('ChangeEventBatch got unexpected field(s): %s'
                            % ', '.join(sorted(fields)))

    def __repr__(self):
        return 'ChangeEventBatch(%s)' % ', '.join(
            '%s=%r' % (k, getattr(self, k)) for k in self.__slots__)

    def __eq__(self, other):
        if not isinstance(other, ChangeEventBatch):
            return NotImplemented
        return all(getattr(self, k) == getattr(other, k) for k in self.__slots__)


class PcieDevice(object):
    """One device out of the platform's `pcie.yaml`, and whether it is there.

    `PcieUtil.get_pcie_check()` answers the parsed config file with a `result`
    column added, so what comes back is the *expected* inventory annotated with
    what was found -- not a scan of the bus.  A device the yaml does not list
    does not appear here however present it is, which is the point: pcied is
    checking the machine against its own parts list."""

    __slots__ = ('name', 'bus', 'dev', 'fn', 'present', )

    def __init__(self, **fields):
        """Keyword-only, and uniform across every row.

        Spelling the columns out again here would duplicate `__slots__`, which
        is the list the stub already carries -- and a constructor that drifts
        from it is exactly what the generator exists to prevent.
        """
        for key in self.__slots__:
            setattr(self, key, fields.pop(key, None))
        if fields:
            raise TypeError('PcieDevice got unexpected field(s): %s'
                            % ', '.join(sorted(fields)))

    def __repr__(self):
        return 'PcieDevice(%s)' % ', '.join(
            '%s=%r' % (k, getattr(self, k)) for k in self.__slots__)

    def __eq__(self, other):
        if not isinstance(other, PcieDevice):
            return NotImplemented
        return all(getattr(self, k) == getattr(other, k) for k in self.__slots__)


class PcieAerStat(object):
    """One AER counter of one PCIe device.

    `get_pcie_aer_stats` answers `{severity: {field: count}}` for three fixed
    severities.  The nesting carries nothing a row cannot, and pcied itself
    flattens it straight back to `severity|field` before writing (`pcied:133`)."""

    __slots__ = ('severity', 'field', 'value', )

    def __init__(self, **fields):
        """Keyword-only, and uniform across every row.

        Spelling the columns out again here would duplicate `__slots__`, which
        is the list the stub already carries -- and a constructor that drifts
        from it is exactly what the generator exists to prevent.
        """
        for key in self.__slots__:
            setattr(self, key, fields.pop(key, None))
        if fields:
            raise TypeError('PcieAerStat got unexpected field(s): %s'
                            % ', '.join(sorted(fields)))

    def __repr__(self):
        return 'PcieAerStat(%s)' % ', '.join(
            '%s=%r' % (k, getattr(self, k)) for k in self.__slots__)

    def __eq__(self, other):
        if not isinstance(other, PcieAerStat):
            return NotImplemented
        return all(getattr(self, k) == getattr(other, k) for k in self.__slots__)


class StorageDeviceInfo(object):
    """One storage disk of the switch, as stormond publishes it.

    `StorageDevices` walks `/sys/block` and hands each disk to a factory that
    answers an `SsdUtil`, an `EmmcUtil`, a `UsbUtil` -- or `None`, for a disk
    none of them handles.  That `None` is carried here as `available=False`
    rather than dropped: a disk the switch has and cannot read about is a fact,
    and stormond says so (`stormond:309`, `:332`).

    Every reading but the two counters is carried as the string Python would
    have written.  The daemon only ever `str()`s them on the way to STATE_DB,
    and a column that guessed at a number would have to guess again at how to
    print it."""

    __slots__ = ('name', 'available', 'model', 'serial', 'firmware', 'health', 'temperature', 'disk_io_reads', 'disk_io_writes', 'reserved_blocks', 'fs_io_reads', 'fs_io_writes', 'static_error', 'error', )

    def __init__(self, **fields):
        """Keyword-only, and uniform across every row.

        Spelling the columns out again here would duplicate `__slots__`, which
        is the list the stub already carries -- and a constructor that drifts
        from it is exactly what the generator exists to prevent.
        """
        for key in self.__slots__:
            setattr(self, key, fields.pop(key, None))
        if fields:
            raise TypeError('StorageDeviceInfo got unexpected field(s): %s'
                            % ', '.join(sorted(fields)))

    def __repr__(self):
        return 'StorageDeviceInfo(%s)' % ', '.join(
            '%s=%r' % (k, getattr(self, k)) for k in self.__slots__)

    def __eq__(self, other):
        if not isinstance(other, StorageDeviceInfo):
            return NotImplemented
        return all(getattr(self, k) == getattr(other, k) for k in self.__slots__)


class EepromTlv(object):
    """One entry of a system EEPROM.

    The base class answers a mapping whose keys are ONIE TLV codes as hex
    strings on the chassis, and Redfish field names on the BMC.  Neither key
    set is enumerable ahead of time -- which is exactly why this is rows and
    not columns."""

    __slots__ = ('source', 'parent_name', 'code', 'value', )

    def __init__(self, **fields):
        """Keyword-only, and uniform across every row.

        Spelling the columns out again here would duplicate `__slots__`, which
        is the list the stub already carries -- and a constructor that drifts
        from it is exactly what the generator exists to prevent.
        """
        for key in self.__slots__:
            setattr(self, key, fields.pop(key, None))
        if fields:
            raise TypeError('EepromTlv got unexpected field(s): %s'
                            % ', '.join(sorted(fields)))

    def __repr__(self):
        return 'EepromTlv(%s)' % ', '.join(
            '%s=%r' % (k, getattr(self, k)) for k in self.__slots__)

    def __eq__(self, other):
        if not isinstance(other, EepromTlv):
            return NotImplemented
        return all(getattr(self, k) == getattr(other, k) for k in self.__slots__)


class AsicInfo(object):
    """One ASIC on a module, and where it sits on the PCI bus."""

    __slots__ = ('parent_name', 'asic_id', 'pci_address', )

    def __init__(self, **fields):
        """Keyword-only, and uniform across every row.

        Spelling the columns out again here would duplicate `__slots__`, which
        is the list the stub already carries -- and a constructor that drifts
        from it is exactly what the generator exists to prevent.
        """
        for key in self.__slots__:
            setattr(self, key, fields.pop(key, None))
        if fields:
            raise TypeError('AsicInfo got unexpected field(s): %s'
                            % ', '.join(sorted(fields)))

    def __repr__(self):
        return 'AsicInfo(%s)' % ', '.join(
            '%s=%r' % (k, getattr(self, k)) for k in self.__slots__)

    def __eq__(self, other):
        if not isinstance(other, AsicInfo):
            return NotImplemented
        return all(getattr(self, k) == getattr(other, k) for k in self.__slots__)


class BmcInfo(object):
    """The board management controller.  A list of at most one."""

    __slots__ = ('name', 'presence', 'model', 'serial', 'revision', 'status', 'is_replaceable', 'version', )

    def __init__(self, **fields):
        """Keyword-only, and uniform across every row.

        Spelling the columns out again here would duplicate `__slots__`, which
        is the list the stub already carries -- and a constructor that drifts
        from it is exactly what the generator exists to prevent.
        """
        for key in self.__slots__:
            setattr(self, key, fields.pop(key, None))
        if fields:
            raise TypeError('BmcInfo got unexpected field(s): %s'
                            % ', '.join(sorted(fields)))

    def __repr__(self):
        return 'BmcInfo(%s)' % ', '.join(
            '%s=%r' % (k, getattr(self, k)) for k in self.__slots__)

    def __eq__(self, other):
        if not isinstance(other, BmcInfo):
            return NotImplemented
        return all(getattr(self, k) == getattr(other, k) for k in self.__slots__)


class ModuleRebootCause(object):
    """Why a module last restarted: the cause, and the reason behind it.

    `ModuleBase.get_reboot_cause()` answers `(cause, detail)` and chassisd
    publishes both -- the cause to `REBOOT_CAUSE|<module>|<ts>.cause` and the
    detail to its `comment`, which is the half a person reads.  `comment` also
    reaches `/host/reboot-cause/module/<dpu>/history/*.json` and the
    `previous-reboot-cause.json` symlink beside it.

    Declaring the method as `Calls(at=0)` carried only the cause, and the stub
    said so: "nothing consumes the detail".  That was measured false on a
    SmartSwitch -- against the Python daemon on the same switch, in the same
    hour, the records read

        python:  'Non-Hardware' | 'Reset due to Power off'
        rust:    'Non-Hardware' | 'N/A'

    A second method with `at=1` would answer the other half, and would also
    call the vendor getter a second time.  That getter *logs* (`module.py:
    477,482`), which is the reason this stopped being a column at all; asking
    twice would put back half the noise the change removed.  So one call, and
    a row with both slots in it."""

    __slots__ = ('cause', 'detail', )

    def __init__(self, **fields):
        """Keyword-only, and uniform across every row.

        Spelling the columns out again here would duplicate `__slots__`, which
        is the list the stub already carries -- and a constructor that drifts
        from it is exactly what the generator exists to prevent.
        """
        for key in self.__slots__:
            setattr(self, key, fields.pop(key, None))
        if fields:
            raise TypeError('ModuleRebootCause got unexpected field(s): %s'
                            % ', '.join(sorted(fields)))

    def __repr__(self):
        return 'ModuleRebootCause(%s)' % ', '.join(
            '%s=%r' % (k, getattr(self, k)) for k in self.__slots__)

    def __eq__(self, other):
        if not isinstance(other, ModuleRebootCause):
            return NotImplemented
        return all(getattr(self, k) == getattr(other, k) for k in self.__slots__)


class ModuleMidplaneDownReason(object):
    """Why a module's midplane went down: the reason, and the detail behind it.

    `ModuleBase.get_midplane_down_reason()` answers `(reason, detail)`, the
    reason being one of the `REBOOT_CAUSE_*` strings.  chassisd asks when a
    DPU's midplane goes from up to down without a planned transition, joins
    the halves that are not empty and publishes `Unplanned: '<joined>'`.  One
    call fills both slots, for the reason `ModuleRebootCause` gives.

    A platform that answers a bare string instead of the tuple gets the whole
    string as `reason`, which is how chassisd reads it too."""

    __slots__ = ('reason', 'detail', )

    def __init__(self, **fields):
        """Keyword-only, and uniform across every row.

        Spelling the columns out again here would duplicate `__slots__`, which
        is the list the stub already carries -- and a constructor that drifts
        from it is exactly what the generator exists to prevent.
        """
        for key in self.__slots__:
            setattr(self, key, fields.pop(key, None))
        if fields:
            raise TypeError('ModuleMidplaneDownReason got unexpected field(s): %s'
                            % ', '.join(sorted(fields)))

    def __repr__(self):
        return 'ModuleMidplaneDownReason(%s)' % ', '.join(
            '%s=%r' % (k, getattr(self, k)) for k in self.__slots__)

    def __eq__(self, other):
        if not isinstance(other, ModuleMidplaneDownReason):
            return NotImplemented
        return all(getattr(self, k) == getattr(other, k) for k in self.__slots__)


class BmcResult(object):
    """What a BMC command answered.

    Every BMC method returns `(code, message)`, with 0 meaning success. The
    code is carried rather than raised on: the CLI prints the message on a
    non-zero code and carries on, and a facade that raised would turn a
    reported failure into an exception the caller has to translate back."""

    __slots__ = ('code', 'message', 'session_id', 'token', 'task_id', )

    def __init__(self, **fields):
        """Keyword-only, and uniform across every row.

        Spelling the columns out again here would duplicate `__slots__`, which
        is the list the stub already carries -- and a constructor that drifts
        from it is exactly what the generator exists to prevent.
        """
        for key in self.__slots__:
            setattr(self, key, fields.pop(key, None))
        if fields:
            raise TypeError('BmcResult got unexpected field(s): %s'
                            % ', '.join(sorted(fields)))

    def __repr__(self):
        # token: Secret(), so said to be there, not shown.
        secret = ('token',)
        return 'BmcResult(%s)' % ', '.join(
            '%s=%s' % (k, '<redacted>' if k in secret and getattr(self, k) is not None
                       else repr(getattr(self, k))) for k in self.__slots__)

    def __eq__(self, other):
        if not isinstance(other, BmcResult):
            return NotImplemented
        return all(getattr(self, k) == getattr(other, k) for k in self.__slots__)



class ThermalInfoCols(object):
    """Which columns of `ThermalInfo` a caller wants read.

    One bit per declinable column, numbered by `generate.py` from the same
    declaration that numbers `ThermalInfoCol` on the Rust side -- they are
    written by one pass and cannot disagree.  Columns outside the set are left
    at their absent value rather than read.
    """
    POSITION_IN_PARENT = 1 << 0
    TEMPERATURE = 1 << 1
    IS_REPLACEABLE = 1 << 2
    MIN_RECORDED = 1 << 3
    MAX_RECORDED = 1 << 4
    HIGH_THRESHOLD = 1 << 5
    LOW_THRESHOLD = 1 << 6
    HIGH_CRITICAL_THRESHOLD = 1 << 7
    LOW_CRITICAL_THRESHOLD = 1 << 8

    NONE = 0
    ALL = 511


class FanInfoCols(object):
    """Which columns of `FanInfo` a caller wants read.

    One bit per declinable column, numbered by `generate.py` from the same
    declaration that numbers `FanInfoCol` on the Rust side -- they are
    written by one pass and cannot disagree.  Columns outside the set are left
    at their absent value rather than read.
    """
    POSITION_IN_PARENT = 1 << 0
    IS_REPLACEABLE = 1 << 1
    PRESENCE = 1 << 2
    SPEED_PCT = 1 << 3
    TARGET_SPEED_PCT = 1 << 4
    IS_UNDER_SPEED = 1 << 5
    IS_OVER_SPEED = 1 << 6
    STATUS = 1 << 7
    DIRECTION = 1 << 8
    MODEL = 1 << 9
    SERIAL = 1 << 10
    STATUS_LED = 1 << 11

    NONE = 0
    ALL = 4095


class FanDrawerInfoCols(object):
    """Which columns of `FanDrawerInfo` a caller wants read.

    One bit per declinable column, numbered by `generate.py` from the same
    declaration that numbers `FanDrawerInfoCol` on the Rust side -- they are
    written by one pass and cannot disagree.  Columns outside the set are left
    at their absent value rather than read.
    """
    POSITION_IN_PARENT = 1 << 0
    PRESENCE = 1 << 1
    STATUS = 1 << 2
    IS_REPLACEABLE = 1 << 3
    MODEL = 1 << 4
    SERIAL = 1 << 5
    STATUS_LED = 1 << 6
    MAXIMUM_CONSUMED_POWER = 1 << 7
    NAME_TEXT = 1 << 8

    NONE = 0
    ALL = 511


class ChassisInfoCols(object):
    """Which columns of `ChassisInfo` a caller wants read.

    One bit per declinable column, numbered by `generate.py` from the same
    declaration that numbers `ChassisInfoCol` on the Rust side -- they are
    written by one pass and cannot disagree.  Columns outside the set are left
    at their absent value rather than read.
    """
    NAME = 1 << 0
    PRESENCE = 1 << 1
    MODEL = 1 << 2
    SERIAL = 1 << 3
    REVISION = 1 << 4
    STATUS = 1 << 5
    BASE_MAC = 1 << 6
    IS_MODULAR_CHASSIS = 1 << 7
    IS_SMARTSWITCH = 1 << 8
    IS_DPU = 1 << 9
    IS_BMC = 1 << 10
    IS_LIQUID_COOLED = 1 << 11
    REBOOT_CAUSE = 1 << 12
    REBOOT_CAUSE_DETAIL = 1 << 13
    MY_SLOT = 1 << 14
    SUPERVISOR_SLOT = 1 << 15
    DPU_ID = 1 << 16
    DATAPLANE_STATE = 1 << 17
    CONTROLPLANE_STATE = 1 << 18
    STATUS_LED = 1 << 19

    NONE = 0
    ALL = 1048575


class ModuleInfoCols(object):
    """Which columns of `ModuleInfo` a caller wants read.

    One bit per declinable column, numbered by `generate.py` from the same
    declaration that numbers `ModuleInfoCol` on the Rust side -- they are
    written by one pass and cannot disagree.  Columns outside the set are left
    at their absent value rather than read.
    """
    POSITION_IN_PARENT = 1 << 0
    PRESENCE = 1 << 1
    STATUS = 1 << 2
    IS_REPLACEABLE = 1 << 3
    MODEL = 1 << 4
    SERIAL = 1 << 5
    DESCRIPTION = 1 << 6
    SLOT = 1 << 7
    TYPE = 1 << 8
    OPER_STATUS = 1 << 9
    BASE_MAC = 1 << 10
    DPU_ID = 1 << 11
    MAXIMUM_CONSUMED_POWER = 1 << 12
    MIDPLANE_IP = 1 << 13
    IS_MIDPLANE_REACHABLE = 1 << 14
    STATE_TRANSITION = 1 << 15
    NAME_TEXT = 1 << 16
    PRESENCE_TEXT = 1 << 17
    REPLACEABLE_TEXT = 1 << 18
    SLOT_TEXT = 1 << 19
    OPER_STATUS_TEXT = 1 << 20
    SHUTDOWN_ALLOWED = 1 << 21

    NONE = 0
    ALL = 4194303


class PlatformApi(object):
    """Rows and actions over a vendor's `ChassisBase`."""

    def __init__(self, chassis):
        self._chassis = chassis
        self._hatch = _escape_hatch.EscapeHatches(chassis)

    def _row_thermal_info(self, dev, parent, i, fixed, cols, skip):
        if fixed['key'] in skip:
            cols &= 1
        row = ThermalInfo(
            name=_fmt(_text(_call(_get(dev, 'get_name'))), '{parent} Thermal {i}', parent, i),
            kind=fixed['kind'],
            parent_name=parent,
            key=fixed['key'],
            parent_key=fixed['parent_key'],
            position_in_parent=(_call(_get(dev, 'get_position_in_parent'))) if cols & (1 << 0) else None,
            temperature=None,
            is_replaceable=False,
            min_recorded=None,
            max_recorded=None,
            high_threshold=None,
            low_threshold=None,
            high_critical_threshold=None,
            low_critical_threshold=None,
            error=None,
            error_repr=None,
            error_column=None,
        )
        try:
            _column = 'temperature'
            row.temperature = (_scalar(_call(_get(dev, 'get_temperature')), ('N/A',), ('int', 'str'))) if cols & (1 << 1) else None
            _column = 'is_replaceable'
            row.is_replaceable = (_default(_call(_get(dev, 'is_replaceable')), False)) if cols & (1 << 2) else False
            _column = 'min_recorded'
            row.min_recorded = ((_scalar(_call(_get(dev, 'get_minimum_recorded')), ('N/A',), ('int', 'str'))) if cols & (1 << 3) else None) if row.temperature is not None else None
            _column = 'max_recorded'
            row.max_recorded = ((_scalar(_call(_get(dev, 'get_maximum_recorded')), ('N/A',), ('int', 'str'))) if cols & (1 << 4) else None) if row.temperature is not None else None
            _column = 'high_threshold'
            row.high_threshold = ((_scalar(_call(_get(dev, 'get_high_threshold')), ('N/A',), ('int', 'str'))) if cols & (1 << 5) else None) if row.temperature is not None else None
            _column = 'low_threshold'
            row.low_threshold = ((_scalar(_call(_get(dev, 'get_low_threshold')), ('N/A',), ('int', 'str'))) if cols & (1 << 6) else None) if row.temperature is not None else None
            _column = 'high_critical_threshold'
            row.high_critical_threshold = ((_scalar(_call(_get(dev, 'get_high_critical_threshold')), ('N/A',), ('int', 'str'))) if cols & (1 << 7) else None) if row.temperature is not None else None
            _column = 'low_critical_threshold'
            row.low_critical_threshold = ((_scalar(_call(_get(dev, 'get_low_critical_threshold')), ('N/A',), ('int', 'str'))) if cols & (1 << 8) else None) if row.temperature is not None else None
        except Exception as e:
            row.error = str(e)
            row.error_repr = repr(e)
            row.error_column = _column
        return row

    def _walk_thermal_info(self, cols, skip):
        """Every ThermalInfo, in declared order.

        Each row carries its key, the path this walk took to the device; an
        action follows that path back with `_find_thermal_info()`.
        """
        out = []
        # ChassisBase.get_all_thermals
        for i, dev in enumerate(_iter(_call(_get(self._chassis, 'get_all_thermals')))):
            out.append(self._row_thermal_info(dev, 'chassis 1', i, {'key': 'thermals[%d]' % i, 'parent_key': None, 'kind': 'chassis'}, cols, skip))
        # PsuBase.get_all_thermals via ChassisBase.get_all_psus
        for i0, o0 in enumerate(_iter(_call(_get(self._chassis, 'get_all_psus')))):
            if not _call(_get(o0, 'get_presence')):
                continue
            p0 = _fmt(_call(_get(o0, 'get_name')), 'PSU {i}', '', i0)
            k0 = 'psus[%d]' % i0
            for i, dev in enumerate(_iter(_call(_get(o0, 'get_all_thermals')))):
                out.append(self._row_thermal_info(dev, p0, i, {'key': k0 + '/' + 'thermals[%d]' % i, 'parent_key': k0, 'kind': 'psu'}, cols, skip))
        # PdbBase.get_all_thermals via ChassisBase.get_all_pdbs
        try:
            for i0, o0 in enumerate(_iter(_call(_get(self._chassis, 'get_all_pdbs')))):
                if not _call(_get(o0, 'get_presence'), True):
                    continue
                p0 = _fmt(_call(_get(o0, 'get_name')), 'PDB {i}', '', i0)
                k0 = 'pdbs[%d]' % i0
                for i, dev in enumerate(_iter(_call(_get(o0, 'get_all_thermals')))):
                    out.append(self._row_thermal_info(dev, p0, i, {'key': k0 + '/' + 'thermals[%d]' % i, 'parent_key': k0, 'kind': 'pdb'}, cols, skip))
        except NotImplementedError:
            pass
        # ModuleBase.get_all_thermals via ChassisBase.get_all_modules
        if _call(_get(self._chassis, 'is_modular_chassis')):
            for i0, o0 in enumerate(_iter(_call(_get(self._chassis, 'get_all_modules')))):
                p0 = _fmt(_call(_get(o0, 'get_name')), 'Module {i}', '', i0)
                k0 = 'modules[%d]' % i0
                for i, dev in enumerate(_iter(_call(_get(o0, 'get_all_thermals')))):
                    out.append(self._row_thermal_info(dev, p0, i, {'key': k0 + '/' + 'thermals[%d]' % i, 'parent_key': k0, 'kind': 'module'}, cols, skip))
        # PsuBase.get_all_thermals via ChassisBase.get_all_modules -> ModuleBase.get_all_psus
        if _call(_get(self._chassis, 'is_modular_chassis')):
            for i0, o0 in enumerate(_iter(_call(_get(self._chassis, 'get_all_modules')))):
                p0 = _fmt(_call(_get(o0, 'get_name')), 'Module {i}', '', i0)
                k0 = 'modules[%d]' % i0
                for i1, o1 in enumerate(_iter(_call(_get(o0, 'get_all_psus')))):
                    if not _call(_get(o1, 'get_presence')):
                        continue
                    p1 = _fmt(_call(_get(o1, 'get_name')), '{parent} PSU {i}', p0, i1)
                    k1 = k0 + '/' + 'psus[%d]' % i1
                    for i, dev in enumerate(_iter(_call(_get(o1, 'get_all_thermals')))):
                        out.append(self._row_thermal_info(dev, p1, i, {'key': k1 + '/' + 'thermals[%d]' % i, 'parent_key': k1, 'kind': 'module_psu'}, cols, skip))
        return out


    def _row_fan_info(self, dev, parent, i, fixed, cols, absorb):
        row = FanInfo(
            name=_fmt(None, '{parent} fan {i}', parent, i),
            kind=fixed['kind'],
            parent_name=parent,
            key=fixed['key'],
            parent_key=fixed['parent_key'],
            drawer_name=fixed['drawer_name'],
            position_in_parent=None,
            is_replaceable=False,
            presence=False,
            speed_pct=None,
            target_speed_pct=None,
            is_under_speed=None,
            is_over_speed=None,
            status=False,
            direction=None,
            model=None,
            serial=None,
            status_led=None,
            error=None,
            error_repr=None,
            error_column=None,
        )
        if absorb:
            try:
                row.name = _fmt(_text(_call(_get(dev, 'get_name'))), '{parent} fan {i}', parent, i)
            except Exception:
                row.name = _fmt(None, '{parent} fan {i}', parent, i)
            try:
                row.position_in_parent = (_call(_get(dev, 'get_position_in_parent'))) if cols & (1 << 0) else None
            except Exception:
                row.position_in_parent = None
            try:
                row.is_replaceable = (_default(_call(_get(dev, 'is_replaceable')), False)) if cols & (1 << 1) else False
            except Exception:
                row.is_replaceable = False
            try:
                row.presence = (_default(_call(_get(dev, 'get_presence')), False)) if cols & (1 << 2) else False
            except Exception:
                row.presence = False
            try:
                row.speed_pct = (_scalar(_call(_get(dev, 'get_speed')), ('N/A',), ('int', 'str'))) if cols & (1 << 3) else None
            except Exception:
                row.speed_pct = None
            try:
                row.target_speed_pct = (_scalar(_call(_get(dev, 'get_target_speed')), ('N/A',), ('int', 'str'))) if cols & (1 << 4) else None
            except Exception:
                row.target_speed_pct = None
            try:
                row.is_under_speed = (_call(_get(dev, 'is_under_speed'))) if cols & (1 << 5) else None
            except Exception:
                row.is_under_speed = None
            try:
                row.is_over_speed = (_call(_get(dev, 'is_over_speed'))) if cols & (1 << 6) else None
            except Exception:
                row.is_over_speed = None
            try:
                row.status = (_default(_call(_get(dev, 'get_status')), False)) if cols & (1 << 7) else False
            except Exception:
                row.status = False
            try:
                row.direction = (_text(_call(_get(dev, 'get_direction')))) if cols & (1 << 8) else None
            except Exception:
                row.direction = None
            try:
                row.model = (_text(_call(_get(dev, 'get_model')))) if cols & (1 << 9) else None
            except Exception:
                row.model = None
            try:
                row.serial = (_text(_call(_get(dev, 'get_serial')))) if cols & (1 << 10) else None
            except Exception:
                row.serial = None
            try:
                row.status_led = (_text(_call(_get(dev, 'get_status_led')))) if cols & (1 << 11) else None
            except Exception:
                row.status_led = None
        else:
            try:
                _column = 'name'
                row.name = _fmt(_text(_call(_get(dev, 'get_name'))), '{parent} fan {i}', parent, i)
                _column = 'position_in_parent'
                row.position_in_parent = (_call(_get(dev, 'get_position_in_parent'))) if cols & (1 << 0) else None
                _column = 'is_replaceable'
                row.is_replaceable = (_default(_call(_get(dev, 'is_replaceable')), False)) if cols & (1 << 1) else False
                _column = 'presence'
                row.presence = (_default(_call(_get(dev, 'get_presence')), False)) if cols & (1 << 2) else False
                _column = 'speed_pct'
                row.speed_pct = ((_scalar(_call(_get(dev, 'get_speed')), ('N/A',), ('int', 'str'))) if cols & (1 << 3) else None) if row.presence else None
                _column = 'target_speed_pct'
                row.target_speed_pct = ((_scalar(_call(_get(dev, 'get_target_speed')), ('N/A',), ('int', 'str'))) if cols & (1 << 4) else None) if row.presence else None
                _column = 'is_under_speed'
                row.is_under_speed = ((_call(_get(dev, 'is_under_speed'))) if cols & (1 << 5) else None) if row.presence else None
                _column = 'is_over_speed'
                row.is_over_speed = ((_call(_get(dev, 'is_over_speed'))) if cols & (1 << 6) else None) if row.presence else None
                _column = 'status'
                row.status = ((_default(_call(_get(dev, 'get_status')), False)) if cols & (1 << 7) else False) if row.presence else False
                _column = 'direction'
                row.direction = ((_text(_call(_get(dev, 'get_direction')))) if cols & (1 << 8) else None) if row.presence else None
                _column = 'model'
                row.model = (_text(_call(_get(dev, 'get_model')))) if cols & (1 << 9) else None
                _column = 'serial'
                row.serial = (_text(_call(_get(dev, 'get_serial')))) if cols & (1 << 10) else None
                _column = 'status_led'
                row.status_led = (_text(_call(_get(dev, 'get_status_led')))) if cols & (1 << 11) else None
            except Exception as e:
                row.error = str(e)
                row.error_repr = repr(e)
                row.error_column = _column
        return row

    def _walk_fan_info(self, cols, absorb):
        """Every FanInfo, in declared order.

        Each row carries its key, the path this walk took to the device; an
        action follows that path back with `_find_fan_info()`.
        """
        out = []
        # FanDrawerBase.get_all_fans via ChassisBase.get_all_fan_drawers
        for i0, o0 in enumerate(_iter(_call(_get(self._chassis, 'get_all_fan_drawers')))):
            r0 = _call(_get(o0, 'get_name'))
            p0 = _fmt(_present(r0, ('N/A',)), 'chassis 1', '', i0)
            k0 = 'fan_drawers[%d]' % i0
            for i, dev in enumerate(_iter(_call(_get(o0, 'get_all_fans')))):
                out.append(self._row_fan_info(dev, p0, i, {'key': k0 + '/' + 'fans[%d]' % i, 'parent_key': k0, 'kind': 'drawer', 'drawer_name': _raw(r0)}, cols, absorb))
        # ModuleBase.get_all_fans via ChassisBase.get_all_modules
        for i0, o0 in enumerate(_iter(_call(_get(self._chassis, 'get_all_modules')))):
            p0 = _fmt(_call(_get(o0, 'get_name')), 'Module {i}', '', i0)
            k0 = 'modules[%d]' % i0
            for i, dev in enumerate(_iter(_call(_get(o0, 'get_all_fans')))):
                out.append(self._row_fan_info(dev, p0, i, {'key': k0 + '/' + 'fans[%d]' % i, 'parent_key': k0, 'kind': 'module', 'drawer_name': 'N/A'}, cols, absorb))
        # PsuBase.get_all_fans via ChassisBase.get_all_psus
        for i0, o0 in enumerate(_iter(_call(_get(self._chassis, 'get_all_psus')))):
            p0 = _fmt(_call(_get(o0, 'get_name')), 'PSU {i}', '', i0)
            k0 = 'psus[%d]' % i0
            for i, dev in enumerate(_iter(_call(_get(o0, 'get_all_fans')))):
                out.append(self._row_fan_info(dev, p0, i, {'key': k0 + '/' + 'fans[%d]' % i, 'parent_key': k0, 'kind': 'psu', 'drawer_name': 'N/A'}, cols, absorb))
        # PsuBase.get_all_fans via ChassisBase.get_all_pdbs
        for i0, o0 in enumerate(_iter(_call(_get(self._chassis, 'get_all_pdbs')))):
            p0 = _fmt(_call(_get(o0, 'get_name')), 'PDB {i}', '', i0)
            k0 = 'pdbs[%d]' % i0
            for i, dev in enumerate(_iter(_call(_get(o0, 'get_all_fans')))):
                out.append(self._row_fan_info(dev, p0, i, {'key': k0 + '/' + 'fans[%d]' % i, 'parent_key': k0, 'kind': 'pdb', 'drawer_name': 'N/A'}, cols, absorb))
        return out

    def _find_fan_info(self, key):
        """The device at a published FanInfo key.

        One getter per step of the key, not a walk: an action costs what
        reaching the device costs, and reads nothing else on the way.
        """
        path = _parse_key(key)
        # FanDrawerBase.get_all_fans via ChassisBase.get_all_fan_drawers
        if _shape(path) == (('fan_drawers', True), ('fans', True)):
            o0 = _nth(_call(_get(self._chassis, 'get_all_fan_drawers')), path[0][1])
            if o0 is not None:
                dev = _nth(_call(_get(o0, 'get_all_fans')), path[1][1])
                if dev is not None:
                    return dev
        # ModuleBase.get_all_fans via ChassisBase.get_all_modules
        if _shape(path) == (('modules', True), ('fans', True)):
            o0 = _nth(_call(_get(self._chassis, 'get_all_modules')), path[0][1])
            if o0 is not None:
                dev = _nth(_call(_get(o0, 'get_all_fans')), path[1][1])
                if dev is not None:
                    return dev
        # PsuBase.get_all_fans via ChassisBase.get_all_psus
        if _shape(path) == (('psus', True), ('fans', True)):
            o0 = _nth(_call(_get(self._chassis, 'get_all_psus')), path[0][1])
            if o0 is not None:
                dev = _nth(_call(_get(o0, 'get_all_fans')), path[1][1])
                if dev is not None:
                    return dev
        # PsuBase.get_all_fans via ChassisBase.get_all_pdbs
        if _shape(path) == (('pdbs', True), ('fans', True)):
            o0 = _nth(_call(_get(self._chassis, 'get_all_pdbs')), path[0][1])
            if o0 is not None:
                dev = _nth(_call(_get(o0, 'get_all_fans')), path[1][1])
                if dev is not None:
                    return dev
        raise DeviceNotFound('no FanInfo at %r' % key)


    def _row_fan_drawer_info(self, dev, parent, i, fixed, cols):
        _reads = {}
        row = FanDrawerInfo(
            name=_default(_text(_cached_call(_reads, 'get_name', _get(dev, 'get_name'))), 'N/A'),
            key=fixed['key'],
            position_in_parent=(_call(_get(dev, 'get_position_in_parent'))) if cols & (1 << 0) else None,
            presence=(_default(_call(_get(dev, 'get_presence')), False)) if cols & (1 << 1) else False,
            status=(_call(_get(dev, 'get_status'))) if cols & (1 << 2) else None,
            is_replaceable=(_default(_call(_get(dev, 'is_replaceable')), False)) if cols & (1 << 3) else False,
            model=(_text(_call(_get(dev, 'get_model')))) if cols & (1 << 4) else None,
            serial=(_text(_call(_get(dev, 'get_serial')))) if cols & (1 << 5) else None,
            status_led=None,
            maximum_consumed_power=(_scalar(_call_unsupported_default(_get(dev, 'get_maximum_consumed_power'), 0.0), ('N/A',), ('int', 'str'))) if cols & (1 << 7) else None,
            name_text=(_text(_cached_call(_reads, 'get_name', _get(dev, 'get_name')))) if cols & (1 << 8) else None,
            error=None,
            error_repr=None,
            error_column=None,
        )
        try:
            _column = 'status_led'
            row.status_led = (_text(_call(_get(dev, 'get_status_led')))) if cols & (1 << 6) else None
        except Exception as e:
            row.error = str(e)
            row.error_repr = repr(e)
            row.error_column = _column
        _reads.clear()
        return row

    def _walk_fan_drawer_info(self, cols):
        """Every FanDrawerInfo, in declared order.

        Each row carries its key, the path this walk took to the device; an
        action follows that path back with `_find_fan_drawer_info()`.
        """
        out = []
        # ChassisBase.get_all_fan_drawers
        for i, dev in enumerate(_iter(_call(_get(self._chassis, 'get_all_fan_drawers')))):
            out.append(self._row_fan_drawer_info(dev, 'chassis 1', i, {'key': 'fan_drawers[%d]' % i, 'parent_key': None}, cols))
        return out

    def _find_fan_drawer_info(self, key):
        """The device at a published FanDrawerInfo key.

        One getter per step of the key, not a walk: an action costs what
        reaching the device costs, and reads nothing else on the way.
        """
        path = _parse_key(key)
        # ChassisBase.get_all_fan_drawers
        if _shape(path) == (('fan_drawers', True),):
            dev = _nth(_call(_get(self._chassis, 'get_all_fan_drawers')), path[0][1])
            if dev is not None:
                return dev
        raise DeviceNotFound('no FanDrawerInfo at %r' % key)


    def _row_psu_info(self, dev, parent, i, fixed):
        _reads = {}
        row = PsuInfo(
            name=_fmt(None, '{parent}', parent, i),
            kind=fixed['kind'],
            key=fixed['key'],
            position_in_parent=None,
            presence=False,
            is_replaceable=False,
            model=None,
            serial=None,
            revision=None,
            power_good=False,
            status_led=None,
            voltage=None,
            current=None,
            power=None,
            input_voltage=None,
            input_current=None,
            input_power=None,
            temperature=None,
            temperature_high_threshold=None,
            voltage_high_threshold=None,
            voltage_low_threshold=None,
            maximum_supplied_power=None,
            maximum_supplied_power_for_budget=None,
            power_warning_suppress_threshold=None,
            power_critical_threshold=None,
        )
        try:
            row.name = _fmt(_text(_call(_get(dev, 'get_name'))), '{parent}', parent, i)
        except Exception:
            row.name = _fmt(None, '{parent}', parent, i)
        try:
            row.position_in_parent = _call(_get(dev, 'get_position_in_parent'))
        except Exception:
            row.position_in_parent = None
        try:
            row.presence = _default(_call(_get(dev, 'get_presence')), False)
        except Exception:
            row.presence = False
        try:
            row.is_replaceable = _default(_call(_get(dev, 'is_replaceable')), False)
        except Exception:
            row.is_replaceable = False
        try:
            row.model = _text(_call(_get(dev, 'get_model')))
        except Exception:
            row.model = None
        try:
            row.serial = _text(_call(_get(dev, 'get_serial')))
        except Exception:
            row.serial = None
        try:
            row.revision = _text(_call(_get(dev, 'get_revision')))
        except Exception:
            row.revision = None
        try:
            row.power_good = (_default(_call(_get(dev, 'get_powergood_status')), False)) if row.presence else False
        except Exception:
            row.power_good = False
        try:
            row.status_led = _text(_call(_get(dev, 'get_status_led')))
        except Exception:
            row.status_led = None
        try:
            row.voltage = (_scalar(_call(_get(dev, 'get_voltage')), ('N/A',), ('int', 'str'))) if row.presence else None
        except Exception:
            row.voltage = None
        try:
            row.current = (_scalar(_call(_get(dev, 'get_current')), ('N/A',), ('int', 'str'))) if row.presence else None
        except Exception:
            row.current = None
        try:
            row.power = (_scalar(_call(_get(dev, 'get_power')), ('N/A',), ('int', 'str'))) if row.presence else None
        except Exception:
            row.power = None
        try:
            row.input_voltage = (_scalar(_call(_get(dev, 'get_input_voltage')), ('N/A',), ('int', 'str'))) if row.presence else None
        except Exception:
            row.input_voltage = None
        try:
            row.input_current = (_scalar(_call(_get(dev, 'get_input_current')), ('N/A',), ('int', 'str'))) if row.presence else None
        except Exception:
            row.input_current = None
        try:
            row.input_power = (_scalar(_call(_get(dev, 'get_input_power')), ('N/A',), ('int', 'str'))) if row.presence else None
        except Exception:
            row.input_power = None
        try:
            row.temperature = (_scalar(_call(_get(dev, 'get_temperature')), ('N/A',), ('int', 'str'))) if row.presence else None
        except Exception:
            row.temperature = None
        try:
            row.temperature_high_threshold = (_scalar(_call(_get(dev, 'get_temperature_high_threshold')), ('N/A',), ('int', 'str'))) if row.presence else None
        except Exception:
            row.temperature_high_threshold = None
        try:
            row.voltage_high_threshold = (_scalar(_call(_get(dev, 'get_voltage_high_threshold')), ('N/A',), ('int', 'str'))) if row.presence else None
        except Exception:
            row.voltage_high_threshold = None
        try:
            row.voltage_low_threshold = (_scalar(_call(_get(dev, 'get_voltage_low_threshold')), ('N/A',), ('int', 'str'))) if row.presence else None
        except Exception:
            row.voltage_low_threshold = None
        try:
            row.maximum_supplied_power = (_scalar(_cached_call(_reads, 'get_maximum_supplied_power', _get(dev, 'get_maximum_supplied_power')), ('N/A',), ('int', 'str'))) if row.presence else None
        except Exception:
            row.maximum_supplied_power = None
        try:
            row.maximum_supplied_power_for_budget = (_scalar(_cached_call(_reads, 'get_maximum_supplied_power', _get(dev, 'get_maximum_supplied_power'), unsupported=0.0), ('N/A',), ('int', 'str'))) if row.presence else None
        except Exception:
            row.maximum_supplied_power_for_budget = None
        try:
            row.power_warning_suppress_threshold = _scalar(_call(_get(dev, 'get_psu_power_warning_suppress_threshold')), ('N/A',), ('int', 'str'))
        except Exception:
            row.power_warning_suppress_threshold = None
        try:
            row.power_critical_threshold = _scalar(_call(_get(dev, 'get_psu_power_critical_threshold')), ('N/A',), ('int', 'str'))
        except Exception:
            row.power_critical_threshold = None
        _reads.clear()
        return row

    def _walk_psu_info(self):
        """Every PsuInfo, in declared order.

        Each row carries its key, the path this walk took to the device; an
        action follows that path back with `_find_psu_info()`.
        """
        out = []
        # ChassisBase.get_all_psus
        for i, dev in enumerate(_iter(_call(_get(self._chassis, 'get_all_psus')))):
            out.append(self._row_psu_info(dev, 'PSU {i}'.format(i=i + 1), i, {'key': 'psus[%d]' % i, 'parent_key': None, 'kind': 'psu'}))
        # ChassisBase.get_all_pdbs
        try:
            for i, dev in enumerate(_iter(_call(_get(self._chassis, 'get_all_pdbs')))):
                out.append(self._row_psu_info(dev, 'PDB {i}'.format(i=i + 1), i, {'key': 'pdbs[%d]' % i, 'parent_key': None, 'kind': 'pdb'}))
        except NotImplementedError:
            pass
        return out

    def _find_psu_info(self, key):
        """The device at a published PsuInfo key.

        One getter per step of the key, not a walk: an action costs what
        reaching the device costs, and reads nothing else on the way.
        """
        path = _parse_key(key)
        # ChassisBase.get_all_psus
        if _shape(path) == (('psus', True),):
            dev = _nth(_call(_get(self._chassis, 'get_all_psus')), path[0][1])
            if dev is not None:
                return dev
        # ChassisBase.get_all_pdbs
        try:
            if _shape(path) == (('pdbs', True),):
                dev = _nth(_call(_get(self._chassis, 'get_all_pdbs')), path[0][1])
                if dev is not None:
                    return dev
        except NotImplementedError:
            pass
        raise DeviceNotFound('no PsuInfo at %r' % key)


    def _row_chassis_info(self, dev, parent, i, fixed, cols):
        # One call, sliced by every column that wants a piece of it: the
        # platform need not answer the same thing twice, and some of these
        # getters block and log.  See `_share_calls`.
        _shared0 = _call(_get(dev, 'get_reboot_cause')) if cols & 12288 else None
        return ChassisInfo(
            name=(_default(_text(_call(_get(dev, 'get_name'))), 'chassis 1')) if cols & (1 << 0) else 'chassis 1',
            presence=(_default(_call(_get(dev, 'get_presence')), True)) if cols & (1 << 1) else True,
            model=(_text(_call(_get(dev, 'get_model')))) if cols & (1 << 2) else None,
            serial=(_text(_call(_get(dev, 'get_serial')))) if cols & (1 << 3) else None,
            revision=(_text(_call(_get(dev, 'get_revision')))) if cols & (1 << 4) else None,
            status=(_call(_get(dev, 'get_status'))) if cols & (1 << 5) else None,
            base_mac=(_text(_call(_get(dev, 'get_base_mac')))) if cols & (1 << 6) else None,
            is_modular_chassis=(_default(_call(_get(dev, 'is_modular_chassis')), False)) if cols & (1 << 7) else False,
            is_smartswitch=(_default(_call(_get(dev, 'is_smartswitch')), False)) if cols & (1 << 8) else False,
            is_dpu=(_default(_call(_get(dev, 'is_dpu')), False)) if cols & (1 << 9) else False,
            is_bmc=(_default(_call(_get(dev, 'is_bmc')), False)) if cols & (1 << 10) else False,
            is_liquid_cooled=(_default(_call(_get(dev, 'is_liquid_cooled')), False)) if cols & (1 << 11) else False,
            reboot_cause=(_text(_at(_shared0, 0))) if cols & (1 << 12) else None,
            reboot_cause_detail=(_text(_at(_shared0, 1))) if cols & (1 << 13) else None,
            my_slot=(_scalar(_call(_get(dev, 'get_my_slot')), ('N/A',), ('int', 'str'))) if cols & (1 << 14) else None,
            supervisor_slot=(_scalar(_call(_get(dev, 'get_supervisor_slot')), ('N/A',), ('int', 'str'))) if cols & (1 << 15) else None,
            dpu_id=(_scalar(_call_narrowed(_get(dev, 'get_dpu_id')), ('N/A',), ('int', 'str'))) if cols & (1 << 16) else None,
            dataplane_state=(_call(_get(dev, 'get_dataplane_state'))) if cols & (1 << 17) else None,
            controlplane_state=(_call(_get(dev, 'get_controlplane_state'))) if cols & (1 << 18) else None,
            status_led=(_text(_call(_get(dev, 'get_status_led')))) if cols & (1 << 19) else None,
        )

    def _walk_chassis_info(self, cols):
        """Every ChassisInfo, in declared order.

        Each row carries its key, the path this walk took to the device; an
        action follows that path back with `_find_chassis_info()`.
        """
        out = []
        out.append(self._row_chassis_info(self._chassis, 'chassis 1', 0, {}, cols))
        return out


    def _row_module_info(self, dev, parent, i, fixed, cols):
        # One call, sliced by every column that wants a piece of it: the
        # platform need not answer the same thing twice, and some of these
        # getters block and log.  See `_share_calls`.
        _shared0 = _call(_get(dev, 'get_name'))
        _shared1 = _call(_get(dev, 'get_presence')) if cols & 131074 else None
        _shared2 = _call(_get(dev, 'is_replaceable')) if cols & 262152 else None
        _shared3 = _call(_get(dev, 'get_slot')) if cols & 524416 else None
        _shared4 = _call(_get(dev, 'get_oper_status')) if cols & 1049088 else None
        return ModuleInfo(
            name=_fmt(_text(_shared0), 'Module {i}', parent, i),
            parent_name=parent,
            key=fixed['key'],
            parent_key=fixed['parent_key'],
            position_in_parent=(_call(_get(dev, 'get_position_in_parent'))) if cols & (1 << 0) else None,
            presence=(_default(_shared1, False)) if cols & (1 << 1) else False,
            status=(_call(_get(dev, 'get_status'))) if cols & (1 << 2) else None,
            is_replaceable=(_default(_shared2, False)) if cols & (1 << 3) else False,
            model=(_text(_call(_get(dev, 'get_model')))) if cols & (1 << 4) else None,
            serial=(_text(_call(_get(dev, 'get_serial')))) if cols & (1 << 5) else None,
            description=(_text(_call(_get(dev, 'get_description')))) if cols & (1 << 6) else None,
            slot=(_scalar(_shared3, ('N/A',), ('int', 'str'))) if cols & (1 << 7) else None,
            type=(_text(_call(_get(dev, 'get_type')))) if cols & (1 << 8) else None,
            oper_status=(_text(_shared4)) if cols & (1 << 9) else None,
            base_mac=(_text(_call(_get(dev, 'get_base_mac')))) if cols & (1 << 10) else None,
            dpu_id=(_scalar(_call(_get(dev, 'get_dpu_id')), ('N/A',), ('int', 'str'))) if cols & (1 << 11) else None,
            maximum_consumed_power=(_scalar(_call_unsupported_default(_get(dev, 'get_maximum_consumed_power'), 0.0), ('N/A',), ('int', 'str'))) if cols & (1 << 12) else None,
            midplane_ip=(_text(_call(_get(dev, 'get_midplane_ip')))) if cols & (1 << 13) else None,
            is_midplane_reachable=(_call(_get(dev, 'is_midplane_reachable'))) if cols & (1 << 14) else None,
            state_transition=(_call_with_name(_get(dev, 'get_name'), _get(dev, 'get_module_state_transition'))) if cols & (1 << 15) else None,
            name_text=(_text(_shared0)) if cols & (1 << 16) else None,
            presence_text=(_text(_shared1)) if cols & (1 << 17) else None,
            replaceable_text=(_text(_shared2)) if cols & (1 << 18) else None,
            slot_text=(_text(_shared3)) if cols & (1 << 19) else None,
            oper_status_text=(_text(_shared4)) if cols & (1 << 20) else None,
            shutdown_allowed=(_call(_get(dev, 'is_shutdown_allowed'), as_text=True)) if cols & (1 << 21) else None,
        )

    def _walk_module_info(self, cols):
        """Every ModuleInfo, in declared order.

        Each row carries its key, the path this walk took to the device; an
        action follows that path back with `_find_module_info()`.
        """
        out = []
        # ChassisBase.get_all_modules
        for i, dev in enumerate(_iter(_call(_get(self._chassis, 'get_all_modules')))):
            out.append(self._row_module_info(dev, 'chassis 1', i, {'key': 'modules[%d]' % i, 'parent_key': None}, cols))
        return out

    def _find_module_info(self, key):
        """The device at a published ModuleInfo key.

        One getter per step of the key, not a walk: an action costs what
        reaching the device costs, and reads nothing else on the way.
        """
        path = _parse_key(key)
        # ChassisBase.get_all_modules
        if _shape(path) == (('modules', True),):
            dev = _nth(_call(_get(self._chassis, 'get_all_modules')), path[0][1])
            if dev is not None:
                return dev
        raise DeviceNotFound('no ModuleInfo at %r' % key)


    def _row_component_info(self, dev, parent, i, fixed):
        return ComponentInfo(
            name=_fmt(_text(_call(_get(dev, 'get_name'))), '{parent} component {i}', parent, i),
            parent_name=parent,
            key=fixed['key'],
            parent_key=fixed['parent_key'],
            description=_text(_call(_get(dev, 'get_description'))),
            firmware_version=_text(_call(_get(dev, 'get_firmware_version'))),
        )

    def _walk_component_info(self):
        """Every ComponentInfo, in declared order.

        Each row carries its key, the path this walk took to the device; an
        action follows that path back with `_find_component_info()`.
        """
        out = []
        # ChassisBase.get_all_components
        for i, dev in enumerate(_iter(_call(_get(self._chassis, 'get_all_components')))):
            out.append(self._row_component_info(dev, 'chassis 1', i, {'key': 'components[%d]' % i, 'parent_key': None}))
        # ModuleBase.get_all_components via ChassisBase.get_all_modules
        if _call(_get(self._chassis, 'is_modular_chassis')):
            for i0, o0 in enumerate(_iter(_call(_get(self._chassis, 'get_all_modules')))):
                p0 = _fmt(_call(_get(o0, 'get_name')), 'Module {i}', '', i0)
                k0 = 'modules[%d]' % i0
                for i, dev in enumerate(_iter(_call(_get(o0, 'get_all_components')))):
                    out.append(self._row_component_info(dev, p0, i, {'key': k0 + '/' + 'components[%d]' % i, 'parent_key': k0}))
        return out

    def _find_component_info(self, key):
        """The device at a published ComponentInfo key.

        One getter per step of the key, not a walk: an action costs what
        reaching the device costs, and reads nothing else on the way.
        """
        path = _parse_key(key)
        # ChassisBase.get_all_components
        if _shape(path) == (('components', True),):
            dev = _nth(_call(_get(self._chassis, 'get_all_components')), path[0][1])
            if dev is not None:
                return dev
        # ModuleBase.get_all_components via ChassisBase.get_all_modules
        if _shape(path) == (('modules', True), ('components', True)):
            if _call(_get(self._chassis, 'is_modular_chassis')):
                o0 = _nth(_call(_get(self._chassis, 'get_all_modules')), path[0][1])
                if o0 is not None:
                    dev = _nth(_call(_get(o0, 'get_all_components')), path[1][1])
                    if dev is not None:
                        return dev
        raise DeviceNotFound('no ComponentInfo at %r' % key)


    def _row_sensor_info(self, dev, parent, i, fixed):
        row = SensorInfo(
            name=_fmt(None, '{parent} {kind}_sensor {i}', parent, i, kind=fixed['kind']),
            kind=fixed['kind'],
            parent_name=parent,
            key=fixed['key'],
            parent_key=fixed['parent_key'],
            position_in_parent=None,
            value=None,
            is_replaceable=False,
            unit=None,
            min_recorded=None,
            max_recorded=None,
            high_threshold=None,
            low_threshold=None,
            high_critical_threshold=None,
            low_critical_threshold=None,
            error=None,
            error_repr=None,
            error_column=None,
        )
        try:
            _column = 'name'
            row.name = _fmt(_text(_call(_get(dev, 'get_name'))), '{parent} {kind}_sensor {i}', parent, i, kind=fixed['kind'])
            _column = 'position_in_parent'
            row.position_in_parent = _call(_get(dev, 'get_position_in_parent'))
            _column = 'value'
            row.value = _scalar(_call(_get(dev, 'get_value')), ('N/A',), ('int', 'str'))
            _column = 'is_replaceable'
            row.is_replaceable = _default(_call(_get(dev, 'is_replaceable')), False)
            _column = 'unit'
            row.unit = (_text(_call(_get(dev, 'get_unit')))) if row.value is not None else None
            _column = 'min_recorded'
            row.min_recorded = (_scalar(_call(_get(dev, 'get_minimum_recorded')), ('N/A',), ('int', 'str'))) if row.value is not None else None
            _column = 'max_recorded'
            row.max_recorded = (_scalar(_call(_get(dev, 'get_maximum_recorded')), ('N/A',), ('int', 'str'))) if row.value is not None else None
            _column = 'high_threshold'
            row.high_threshold = (_scalar(_call(_get(dev, 'get_high_threshold')), ('N/A',), ('int', 'str'))) if row.value is not None else None
            _column = 'low_threshold'
            row.low_threshold = (_scalar(_call(_get(dev, 'get_low_threshold')), ('N/A',), ('int', 'str'))) if row.value is not None else None
            _column = 'high_critical_threshold'
            row.high_critical_threshold = (_scalar(_call(_get(dev, 'get_high_critical_threshold')), ('N/A',), ('int', 'str'))) if row.value is not None else None
            _column = 'low_critical_threshold'
            row.low_critical_threshold = (_scalar(_call(_get(dev, 'get_low_critical_threshold')), ('N/A',), ('int', 'str'))) if row.value is not None else None
        except Exception as e:
            row.error = str(e)
            row.error_repr = repr(e)
            row.error_column = _column
        return row

    def _walk_sensor_info(self):
        """Every SensorInfo, in declared order.

        Each row carries its key, the path this walk took to the device; an
        action follows that path back with `_find_sensor_info()`.
        """
        out = []
        # EscapeHatches.voltage_sensors_from_yaml
        s0 = len(out)
        for i, dev in enumerate(_iter(self._hatch.voltage_sensors_from_yaml())):
            out.append(self._row_sensor_info(dev, 'chassis 1', i, {'key': 'voltage_sensors_from_yaml[%d]' % i, 'parent_key': None, 'kind': 'voltage'}))
        # ChassisBase.get_all_voltage_sensors
        n = len(out) - s0
        for i, dev in enumerate(_iter(_call(_get(self._chassis, 'get_all_voltage_sensors')))):
            out.append(self._row_sensor_info(dev, 'chassis 1', n + i, {'key': 'voltage_sensors[%d]' % i, 'parent_key': None, 'kind': 'voltage'}))
        # ModuleBase.get_all_voltage_sensors via ChassisBase.get_all_modules
        if _call(_get(self._chassis, 'is_modular_chassis')):
            for i0, o0 in enumerate(_iter(_call(_get(self._chassis, 'get_all_modules')))):
                p0 = _fmt(_call(_get(o0, 'get_name')), 'Module {i}', '', i0)
                k0 = 'modules[%d]' % i0
                for i, dev in enumerate(_iter(_call(_get(o0, 'get_all_voltage_sensors')))):
                    out.append(self._row_sensor_info(dev, p0, i, {'key': k0 + '/' + 'voltage_sensors[%d]' % i, 'parent_key': k0, 'kind': 'voltage'}))
        # EscapeHatches.current_sensors_from_yaml
        s3 = len(out)
        for i, dev in enumerate(_iter(self._hatch.current_sensors_from_yaml())):
            out.append(self._row_sensor_info(dev, 'chassis 1', i, {'key': 'current_sensors_from_yaml[%d]' % i, 'parent_key': None, 'kind': 'current'}))
        # ChassisBase.get_all_current_sensors
        n = len(out) - s3
        for i, dev in enumerate(_iter(_call(_get(self._chassis, 'get_all_current_sensors')))):
            out.append(self._row_sensor_info(dev, 'chassis 1', n + i, {'key': 'current_sensors[%d]' % i, 'parent_key': None, 'kind': 'current'}))
        # ModuleBase.get_all_current_sensors via ChassisBase.get_all_modules
        if _call(_get(self._chassis, 'is_modular_chassis')):
            for i0, o0 in enumerate(_iter(_call(_get(self._chassis, 'get_all_modules')))):
                p0 = _fmt(_call(_get(o0, 'get_name')), 'Module {i}', '', i0)
                k0 = 'modules[%d]' % i0
                for i, dev in enumerate(_iter(_call(_get(o0, 'get_all_current_sensors')))):
                    out.append(self._row_sensor_info(dev, p0, i, {'key': k0 + '/' + 'current_sensors[%d]' % i, 'parent_key': k0, 'kind': 'current'}))
        return out

    def _find_sensor_info(self, key):
        """The device at a published SensorInfo key.

        One getter per step of the key, not a walk: an action costs what
        reaching the device costs, and reads nothing else on the way.
        """
        path = _parse_key(key)
        # EscapeHatches.voltage_sensors_from_yaml
        if _shape(path) == (('voltage_sensors_from_yaml', True),):
            dev = _nth(self._hatch.voltage_sensors_from_yaml(), path[0][1])
            if dev is not None:
                return dev
        # ChassisBase.get_all_voltage_sensors
        if _shape(path) == (('voltage_sensors', True),):
            dev = _nth(_call(_get(self._chassis, 'get_all_voltage_sensors')), path[0][1])
            if dev is not None:
                return dev
        # ModuleBase.get_all_voltage_sensors via ChassisBase.get_all_modules
        if _shape(path) == (('modules', True), ('voltage_sensors', True)):
            if _call(_get(self._chassis, 'is_modular_chassis')):
                o0 = _nth(_call(_get(self._chassis, 'get_all_modules')), path[0][1])
                if o0 is not None:
                    dev = _nth(_call(_get(o0, 'get_all_voltage_sensors')), path[1][1])
                    if dev is not None:
                        return dev
        # EscapeHatches.current_sensors_from_yaml
        if _shape(path) == (('current_sensors_from_yaml', True),):
            dev = _nth(self._hatch.current_sensors_from_yaml(), path[0][1])
            if dev is not None:
                return dev
        # ChassisBase.get_all_current_sensors
        if _shape(path) == (('current_sensors', True),):
            dev = _nth(_call(_get(self._chassis, 'get_all_current_sensors')), path[0][1])
            if dev is not None:
                return dev
        # ModuleBase.get_all_current_sensors via ChassisBase.get_all_modules
        if _shape(path) == (('modules', True), ('current_sensors', True)):
            if _call(_get(self._chassis, 'is_modular_chassis')):
                o0 = _nth(_call(_get(self._chassis, 'get_all_modules')), path[0][1])
                if o0 is not None:
                    dev = _nth(_call(_get(o0, 'get_all_current_sensors')), path[1][1])
                    if dev is not None:
                        return dev
        raise DeviceNotFound('no SensorInfo at %r' % key)


    def _row_leak_profile(self, dev, parent, i, fixed):
        return LeakProfile(
            type=_fmt(_text(_call(_get(dev, 'get_type'))), 'profile {i}', parent, i),
            max_minor_duration_sec=_scalar(_call(_get(dev, 'get_leak_max_minor_duration_sec')), ('N/A',), ('int', 'str')),
        )

    def _walk_leak_profile(self):
        """Every LeakProfile, in declared order.

        Each row carries its key, the path this walk took to the device; an
        action follows that path back with `_find_leak_profile()`.
        """
        out = []
        # LiquidCoolingBase.get_all_profiles via ChassisBase.get_liquid_cooling
        try:
            o0 = _call(_get(self._chassis, 'get_liquid_cooling'))
            i0 = 0
            if o0 is not None:
                p0 = _fmt(None, 'chassis 1', '', i0)
                for i, dev in enumerate(_iter(_call(_get(o0, 'get_all_profiles')))):
                    out.append(self._row_leak_profile(dev, p0, i, {}))
        except NotImplementedError:
            pass
        return out


    def _row_leak_sensor_info(self, dev, parent, i, fixed):
        _reads = {}
        row = LeakSensorInfo(
            name=_fmt(_text(_call(_get(dev, 'get_name'))), 'leakage{i}', parent, i),
            parent_name=parent,
            sensor_type=_text(_call(_get(dev, 'get_leak_sensor_type'))),
            location=_text(_call(_get(dev, 'get_leak_sensor_location'))),
            is_leak=_truthy(_call(_get(dev, 'is_leak'))),
            is_ok=_call(_get(dev, 'is_leak_sensor_ok')),
            severity=_text(_call(_get(dev, 'get_leak_severity'))),
            profile_type=None,
            profile_max_minor_duration_sec=None,
            is_test=_call(_get(dev, 'is_test_leak')),
        )
        row.profile_type = (_text(_call(_get(_cached_call(_reads, 'get_leak_profile', _get(dev, 'get_leak_profile')), 'get_type')))) if row.is_ok and row.is_leak is True and row.severity == 'MINOR' else None
        row.profile_max_minor_duration_sec = (_scalar(_call(_get(_cached_call(_reads, 'get_leak_profile', _get(dev, 'get_leak_profile')), 'get_leak_max_minor_duration_sec')), ('N/A',), ('int', 'str'))) if row.is_ok and row.is_leak is True and row.severity == 'MINOR' else None
        _reads.clear()
        return row

    def _walk_leak_sensor_info(self):
        """Every LeakSensorInfo, in declared order.

        Each row carries its key, the path this walk took to the device; an
        action follows that path back with `_find_leak_sensor_info()`.
        """
        out = []
        # LiquidCoolingBase.get_all_leak_sensors via ChassisBase.get_liquid_cooling
        try:
            o0 = _call(_get(self._chassis, 'get_liquid_cooling'))
            i0 = 0
            if o0 is not None:
                p0 = _fmt(None, 'chassis 1', '', i0)
                for i, dev in enumerate(_iter(_leak_snapshot_sensors(_call(_get(o0, 'get_all_leak_sensors'))))):
                    out.append(self._row_leak_sensor_info(dev, p0, i, {}))
        except NotImplementedError:
            pass
        return out


    def _row_watchdog_info(self, dev, parent, i, fixed):
        return WatchdogInfo(
            is_armed=_call(_get(dev, 'is_armed')),
            remaining_time=_scalar(_call(_get(dev, 'get_remaining_time')), ('N/A',), ('int', 'str')),
        )

    def _walk_watchdog_info(self):
        """Every WatchdogInfo, in declared order.

        Each row carries its key, the path this walk took to the device; an
        action follows that path back with `_find_watchdog_info()`.
        """
        out = []
        # ChassisBase.get_watchdog
        try:
            for i, dev in enumerate(_one(_call(_get(self._chassis, 'get_watchdog')))):
                out.append(self._row_watchdog_info(dev, 'chassis 1', i, {}))
        except NotImplementedError:
            pass
        return out


    def _row_sfp_info(self, dev, parent, i, fixed):
        return SfpInfo(
            key=fixed['key'],
            index=fixed['index'],
        )

    def _walk_sfp_info(self, indices):
        """Every SfpInfo, in declared order.

        Each row carries its key, the path this walk took to the device; an
        action follows that path back with `_find_sfp_info()`.
        """
        out = []
        # ChassisBase.get_sfp
        for i in _indices(indices):
            dev = _indexed(self._chassis, 'get_sfp', i)
            if dev is None:
                continue
            out.append(self._row_sfp_info(dev, 'chassis 1', i, {'key': 'sfp[%d]' % i, 'parent_key': None, 'index': i}))
        return out

    def _find_sfp_info(self, key):
        """The device at a published SfpInfo key.

        One getter per step of the key, not a walk: an action costs what
        reaching the device costs, and reads nothing else on the way.
        """
        path = _parse_key(key)
        # ChassisBase.get_sfp
        if _shape(path) == (('sfp', True),):
            dev = _indexed(self._chassis, 'get_sfp', path[0][1])
            if dev is not None:
                return dev
        raise DeviceNotFound('no SfpInfo at %r' % key)







    def _row_eeprom_tlv(self, dev, parent, i, fixed):
        return EepromTlv(
            source=fixed['source'],
            parent_name=parent,
            code=fixed['code'],
            value=fixed['value'],
        )

    def _walk_eeprom_tlv(self):
        """Every EepromTlv, in declared order.

        Each row carries its key, the path this walk took to the device; an
        action follows that path back with `_find_eeprom_tlv()`.
        """
        out = []
        # ChassisBase.get_system_eeprom_info (mapping)
        try:
            for i, (k, v) in enumerate(_pairs(_call(_get(self._chassis, 'get_system_eeprom_info')))):
                out.append(self._row_eeprom_tlv(None, 'chassis 1', i, {'source': 'chassis', 'code': str(k), 'value': None if v is None else str(v)}))
        except NotImplementedError:
            pass
        # ModuleBase.get_system_eeprom_info (mapping) via ChassisBase.get_all_modules
        try:
            if _call(_get(self._chassis, 'is_modular_chassis')):
                for i0, o0 in enumerate(_iter(_call(_get(self._chassis, 'get_all_modules')))):
                    p0 = _fmt(_call(_get(o0, 'get_name')), 'Module {i}', '', i0)
                    for i, (k, v) in enumerate(_pairs(_call(_get(o0, 'get_system_eeprom_info')))):
                        out.append(self._row_eeprom_tlv(None, p0, i, {'source': 'module', 'code': str(k), 'value': None if v is None else str(v)}))
        except NotImplementedError:
            pass
        # BMCBase.get_eeprom (mapping) via ChassisBase.get_bmc
        try:
            o0 = _call(_get(self._chassis, 'get_bmc'))
            i0 = 0
            if o0 is not None:
                p0 = _fmt(None, 'BMC', '', i0)
                for i, (k, v) in enumerate(_pairs(_call(_get(o0, 'get_eeprom')))):
                    out.append(self._row_eeprom_tlv(None, p0, i, {'source': 'bmc', 'code': str(k), 'value': None if v is None else str(v)}))
        except NotImplementedError:
            pass
        return out



    def _row_bmc_info(self, dev, parent, i, fixed):
        return BmcInfo(
            name=_default(_text(_call(_get(dev, 'get_name'))), 'BMC'),
            presence=_default(_call(_get(dev, 'get_presence')), False),
            model=_text(_call(_get(dev, 'get_model'))),
            serial=_text(_call(_get(dev, 'get_serial'))),
            revision=_text(_call(_get(dev, 'get_revision'))),
            status=_call(_get(dev, 'get_status')),
            is_replaceable=_default(_call(_get(dev, 'is_replaceable')), False),
            version=_text(_call(_get(dev, 'get_version'))),
        )

    def _walk_bmc_info(self):
        """Every BmcInfo, in declared order.

        Each row carries its key, the path this walk took to the device; an
        action follows that path back with `_find_bmc_info()`.
        """
        out = []
        # ChassisBase.get_bmc
        try:
            for i, dev in enumerate(_one(_call(_get(self._chassis, 'get_bmc')))):
                out.append(self._row_bmc_info(dev, 'chassis 1', i, {}))
        except NotImplementedError:
            pass
        return out





    def get_sfps(self, indices):
        """Slots at port_config's physical indices, in the requested order.

        Reach each slot through get_sfp(index), never get_all_sfps(). Missing
        indices are skipped without shifting any other slot's key or index.
        Empty cages still have rows. No EEPROM or latched flags are read.
        """
        return self._walk_sfp_info(indices)

    def get_chassis_info(self, cols=1048575):
        """The chassis.

        A singleton, so it is not a `list`: there is one chassis and the
        traversal that would flatten it has nothing to walk.

        `cols` is a bit per declinable column (see `ChassisInfoCols` on the Rust
        side, and `Snapshot(projected=True)`).  Columns outside it are left at
        their absent value rather than read.  The default is every column, so a
        caller that does not care reads what it always read.
        """
        return self._walk_chassis_info(cols)[0]

    def get_modules(self, cols=4194303):
        """Every ModuleInfo, in declared order.

        `cols` is a bit per declinable column (see `ModuleInfoCols` on the Rust
        side, and `Snapshot(projected=True)`).  Columns outside it are left at
        their absent value rather than read.  The default is every column, so a
        caller that does not care reads what it always read.
        """
        return self._walk_module_info(cols)

    def get_thermals(self, cols=511, skip=()):
        """Every ThermalInfo, in declared order.

        `cols` is a bit per declinable column (see `ThermalInfoCols` on the Rust
        side, and `Snapshot(projected=True)`).  Columns outside it are left at
        their absent value rather than read.  The default is every column, so a
        caller that does not care reads what it always read.

        `skip` is the keys of rows to read only in part: their `Unguarded()`
        columns, and nothing else (`Snapshot(skippable=True)`).

        A device whose getter raised is still a row, read up to that getter,
        with `error`, `error_repr` and `error_column` set
        (`Snapshot(per_row_errors=True)`).
        """
        return self._walk_thermal_info(cols, frozenset(skip or ()))

    def get_fans(self, cols=4095, absorb=False):
        """Every FanInfo, in declared order.

        `cols` is a bit per declinable column (see `FanInfoCols` on the Rust
        side, and `Snapshot(projected=True)`).  Columns outside it are left at
        their absent value rather than read.  The default is every column, so a
        caller that does not care reads what it always read.

        A device whose getter raised is still a row, read up to that getter,
        with `error`, `error_repr` and `error_column` set
        (`Snapshot(per_row_errors=True)`).

        `absorb` reads each column on its own instead, an exception leaving
        that one absent and no error set (`Snapshot(absorbable=True)`).
        """
        return self._walk_fan_info(cols, bool(absorb))

    def get_psu_fans(self, key, include_details):
        """Hand-written: psud reads only one PSU's fans, with details on insertion and LEDs on steady passes."""
        return self._hatch.get_psu_fans(self, key, include_details, 2048, 264)

    def get_fan_drawers(self, cols=511):
        """Every FanDrawerInfo, in declared order.

        `cols` is a bit per declinable column (see `FanDrawerInfoCols` on the Rust
        side, and `Snapshot(projected=True)`).  Columns outside it are left at
        their absent value rather than read.  The default is every column, so a
        caller that does not care reads what it always read.

        A device whose getter raised is still a row, read up to that getter,
        with `error`, `error_repr` and `error_column` set
        (`Snapshot(per_row_errors=True)`).
        """
        return self._walk_fan_drawer_info(cols)

    def get_psus(self):
        """Every PsuInfo, in declared order.

        Each column is read on its own: a getter that raises leaves that one
        absent, and the rest of the row is read (`Snapshot(absorbs=True)`).
        """
        return self._walk_psu_info()

    def get_components(self):
        """Every ComponentInfo, in declared order.
        """
        return self._walk_component_info()

    def get_sensors(self):
        """Every SensorInfo, in declared order.

        A device whose getter raised is still a row, read up to that getter,
        with `error`, `error_repr` and `error_column` set
        (`Snapshot(per_row_errors=True)`).
        """
        return self._walk_sensor_info()

    def get_leak_profiles(self):
        """The leak policies, which thermalctld publishes once at start-up.
        """
        return self._walk_leak_profile()

    def get_major_leak_num_min_sensors(self):
        """Hand-written: A system-wide liquid-cooling policy value, not a sensor column."""
        return self._hatch.get_major_leak_num_min_sensors()

    def get_leak_sensors(self):
        """Every LeakSensorInfo, in declared order.
        """
        return self._walk_leak_sensor_info()

    def get_eeprom(self):
        """Every system EEPROM entry the platform exposes, chassis and BMC.
        """
        return self._walk_eeprom_tlv()

    def get_bmcs(self):
        """A list of at most one, for the same reason as `get_watchdogs`.
        """
        return self._walk_bmc_info()

    def get_watchdogs(self):
        """A list of at most one.

        Not a singleton: a platform without a watchdog has none, and a
        singleton accessor would have to invent a row to say so.
        """
        return self._walk_watchdog_info()

    def sfp_get_presence(self, sfp):
        """Calls `DeviceBase.get_presence()` on the SfpInfo at `sfp`."""
        dev = self._find_sfp_info(sfp)
        with self._hatch.device_lock(dev):
            fn = _get(dev, 'get_presence')
            if fn is None:
                raise NotImplementedError('DeviceBase.get_presence is not implemented')
            return _truthy(fn())

    def sfp_is_replaceable(self, sfp):
        """Calls `DeviceBase.is_replaceable()` on the SfpInfo at `sfp`."""
        dev = self._find_sfp_info(sfp)
        with self._hatch.device_lock(dev):
            fn = _get(dev, 'is_replaceable')
            if fn is None:
                raise NotImplementedError('DeviceBase.is_replaceable is not implemented')
            return _truthy(fn())

    def sfp_get_reset_status(self, sfp):
        """Calls `SfpBase.get_reset_status()` on the SfpInfo at `sfp`."""
        dev = self._find_sfp_info(sfp)
        with self._hatch.device_lock(dev):
            fn = _get(dev, 'get_reset_status')
            if fn is None:
                raise NotImplementedError('SfpBase.get_reset_status is not implemented')
            return _truthy(fn())

    def sfp_get_lpmode(self, sfp):
        """Calls `SfpBase.get_lpmode()` on the SfpInfo at `sfp`."""
        dev = self._find_sfp_info(sfp)
        with self._hatch.device_lock(dev):
            fn = _get(dev, 'get_lpmode')
            if fn is None:
                raise NotImplementedError('SfpBase.get_lpmode is not implemented')
            return _truthy(fn())

    def sfp_get_error_description(self, sfp):
        """Calls `SfpBase.get_error_description()` on the SfpInfo at `sfp`."""
        dev = self._find_sfp_info(sfp)
        with self._hatch.device_lock(dev):
            fn = _get(dev, 'get_error_description')
            if fn is None:
                raise NotImplementedError('SfpBase.get_error_description is not implemented')
            return fn()

    def sfp_get_type(self, sfp):
        """Hand-written: sfp_type is a vendor attribute, not a base-class getter."""
        dev = self._find_sfp_info(sfp)
        with self._hatch.device_lock(dev):
            return self._hatch.sfp_get_type(dev)

    def sfp_uses_legacy_pm(self, sfp):
        """Hand-written: Legacy PM capability probing must not invoke a getter or consume latched flags; hasattr is not a base-class call."""
        dev = self._find_sfp_info(sfp)
        with self._hatch.device_lock(dev):
            return self._hatch.sfp_uses_legacy_pm(dev)

    def sfp_get_transceiver_info(self, sfp):
        """Calls `SfpBase.get_transceiver_info()` on the SfpInfo at `sfp`."""
        dev = self._find_sfp_info(sfp)
        with self._hatch.device_lock(dev):
            fn = _get(dev, 'get_transceiver_info')
            if fn is None:
                raise NotImplementedError('SfpBase.get_transceiver_info is not implemented')
            return _escape_hatch.json_dumps(fn())

    def sfp_get_transceiver_info_firmware_versions(self, sfp):
        """Calls `SfpOptoeBase.get_transceiver_info_firmware_versions()` on the SfpInfo at `sfp`."""
        dev = self._find_sfp_info(sfp)
        with self._hatch.device_lock(dev):
            fn = _get(dev, 'get_transceiver_info_firmware_versions')
            if fn is None:
                raise NotImplementedError('SfpOptoeBase.get_transceiver_info_firmware_versions is not implemented')
            return _escape_hatch.json_dumps(fn())

    def sfp_get_transceiver_status(self, sfp):
        """Calls `SfpOptoeBase.get_transceiver_status()` on the SfpInfo at `sfp`."""
        dev = self._find_sfp_info(sfp)
        with self._hatch.device_lock(dev):
            fn = _get(dev, 'get_transceiver_status')
            if fn is None:
                raise NotImplementedError('SfpOptoeBase.get_transceiver_status is not implemented')
            return _escape_hatch.json_dumps(fn())

    def sfp_get_transceiver_status_flags(self, sfp):
        """Calls `SfpOptoeBase.get_transceiver_status_flags()` on the SfpInfo at `sfp`."""
        dev = self._find_sfp_info(sfp)
        with self._hatch.device_lock(dev):
            fn = _get(dev, 'get_transceiver_status_flags')
            if fn is None:
                raise NotImplementedError('SfpOptoeBase.get_transceiver_status_flags is not implemented')
            return _escape_hatch.json_dumps(fn())

    def sfp_get_transceiver_dom_real_value(self, sfp):
        """Hand-written: Use bulk status only when the modern DOM method is absent, not when it returns None or raises."""
        dev = self._find_sfp_info(sfp)
        with self._hatch.device_lock(dev):
            return self._hatch.sfp_get_transceiver_dom_real_value(dev)

    def sfp_get_transceiver_dom_flags(self, sfp):
        """Calls `SfpOptoeBase.get_transceiver_dom_flags()` on the SfpInfo at `sfp`."""
        dev = self._find_sfp_info(sfp)
        with self._hatch.device_lock(dev):
            fn = _get(dev, 'get_transceiver_dom_flags')
            if fn is None:
                raise NotImplementedError('SfpOptoeBase.get_transceiver_dom_flags is not implemented')
            return _escape_hatch.json_dumps(fn())

    def sfp_get_transceiver_threshold_info(self, sfp):
        """Calls `SfpBase.get_transceiver_threshold_info()` on the SfpInfo at `sfp`."""
        dev = self._find_sfp_info(sfp)
        with self._hatch.device_lock(dev):
            fn = _get(dev, 'get_transceiver_threshold_info')
            if fn is None:
                raise NotImplementedError('SfpBase.get_transceiver_threshold_info is not implemented')
            return _escape_hatch.json_dumps(fn())

    def sfp_get_temperature(self, sfp):
        """Calls `SfpBase.get_temperature()` on the SfpInfo at `sfp`."""
        dev = self._find_sfp_info(sfp)
        with self._hatch.device_lock(dev):
            fn = _get(dev, 'get_temperature')
            if fn is None:
                raise NotImplementedError('SfpBase.get_temperature is not implemented')
            return fn()

    def sfp_get_transceiver_pm(self, sfp):
        """Calls `SfpOptoeBase.get_transceiver_pm()` on the SfpInfo at `sfp`."""
        dev = self._find_sfp_info(sfp)
        with self._hatch.device_lock(dev):
            fn = _get(dev, 'get_transceiver_pm')
            if fn is None:
                raise NotImplementedError('SfpOptoeBase.get_transceiver_pm is not implemented')
            return _escape_hatch.json_dumps(fn())

    def sfp_is_transceiver_vdm_supported(self, sfp):
        """Calls `SfpOptoeBase.is_transceiver_vdm_supported()` on the SfpInfo at `sfp`."""
        dev = self._find_sfp_info(sfp)
        with self._hatch.device_lock(dev):
            fn = _get(dev, 'is_transceiver_vdm_supported')
            if fn is None:
                raise NotImplementedError('SfpOptoeBase.is_transceiver_vdm_supported is not implemented')
            return _truthy(fn())

    def sfp_is_vdm_statistic_supported(self, sfp):
        """Calls `SfpOptoeBase.is_vdm_statistic_supported()` on the SfpInfo at `sfp`."""
        dev = self._find_sfp_info(sfp)
        with self._hatch.device_lock(dev):
            fn = _get(dev, 'is_vdm_statistic_supported')
            if fn is None:
                raise NotImplementedError('SfpOptoeBase.is_vdm_statistic_supported is not implemented')
            return _truthy(fn())

    def sfp_get_transceiver_vdm_real_value_basic(self, sfp):
        """Calls `SfpOptoeBase.get_transceiver_vdm_real_value_basic()` on the SfpInfo at `sfp`."""
        dev = self._find_sfp_info(sfp)
        with self._hatch.device_lock(dev):
            fn = _get(dev, 'get_transceiver_vdm_real_value_basic')
            if fn is None:
                raise NotImplementedError('SfpOptoeBase.get_transceiver_vdm_real_value_basic is not implemented')
            return _escape_hatch.json_dumps(fn())

    def sfp_get_transceiver_vdm_real_value_statistic(self, sfp):
        """Calls `SfpOptoeBase.get_transceiver_vdm_real_value_statistic()` on the SfpInfo at `sfp`."""
        dev = self._find_sfp_info(sfp)
        with self._hatch.device_lock(dev):
            fn = _get(dev, 'get_transceiver_vdm_real_value_statistic')
            if fn is None:
                raise NotImplementedError('SfpOptoeBase.get_transceiver_vdm_real_value_statistic is not implemented')
            return _escape_hatch.json_dumps(fn())

    def sfp_get_transceiver_vdm_flags(self, sfp):
        """Calls `SfpOptoeBase.get_transceiver_vdm_flags()` on the SfpInfo at `sfp`."""
        dev = self._find_sfp_info(sfp)
        with self._hatch.device_lock(dev):
            fn = _get(dev, 'get_transceiver_vdm_flags')
            if fn is None:
                raise NotImplementedError('SfpOptoeBase.get_transceiver_vdm_flags is not implemented')
            return _escape_hatch.json_dumps(fn())

    def sfp_get_transceiver_vdm_thresholds(self, sfp):
        """Calls `SfpOptoeBase.get_transceiver_vdm_thresholds()` on the SfpInfo at `sfp`."""
        dev = self._find_sfp_info(sfp)
        with self._hatch.device_lock(dev):
            fn = _get(dev, 'get_transceiver_vdm_thresholds')
            if fn is None:
                raise NotImplementedError('SfpOptoeBase.get_transceiver_vdm_thresholds is not implemented')
            return _escape_hatch.json_dumps(fn())

    def sfp_get_vdm_freeze_status(self, sfp):
        """Calls `SfpOptoeBase.get_vdm_freeze_status()` on the SfpInfo at `sfp`."""
        dev = self._find_sfp_info(sfp)
        with self._hatch.device_lock(dev):
            fn = _get(dev, 'get_vdm_freeze_status')
            if fn is None:
                raise NotImplementedError('SfpOptoeBase.get_vdm_freeze_status is not implemented')
            return _truthy(fn())

    def sfp_get_vdm_unfreeze_status(self, sfp):
        """Calls `SfpOptoeBase.get_vdm_unfreeze_status()` on the SfpInfo at `sfp`."""
        dev = self._find_sfp_info(sfp)
        with self._hatch.device_lock(dev):
            fn = _get(dev, 'get_vdm_unfreeze_status')
            if fn is None:
                raise NotImplementedError('SfpOptoeBase.get_vdm_unfreeze_status is not implemented')
            return _truthy(fn())

    def sfp_set_lpmode(self, sfp, on):
        """Set low-power mode through the SFP-level vendor hook.

        For SFF-8472 modules (and vendor overrides that manage LPMode at the
        slot level). On CMIS modules, `SfpOptoeBase.set_lpmode` waits for
        `ModuleReady` while holding the slot lock; use `sfp_set_xcvr_lpmode`
        for non-blocking CMIS/SFF-8636 decoder control."""
        dev = self._find_sfp_info(sfp)
        with self._hatch.device_lock(dev):
            fn = _get(dev, 'set_lpmode')
            if fn is None:
                raise NotImplementedError('SfpBase.set_lpmode is not implemented')
            return _truthy(fn(on))

    def sfp_set_xcvr_lpmode(self, sfp, on):
        """Hand-written: Calls the decoder's set_lpmode directly, passing wait_state_change=False on CMIS decoders so bring-up does not block under the slot lock."""
        dev = self._find_sfp_info(sfp)
        with self._hatch.device_lock(dev):
            return self._hatch.sfp_set_xcvr_lpmode(dev, on)

    def sfp_reset(self, sfp):
        """Calls `SfpBase.reset()` on the SfpInfo at `sfp`."""
        dev = self._find_sfp_info(sfp)
        with self._hatch.device_lock(dev):
            fn = _get(dev, 'reset')
            if fn is None:
                raise NotImplementedError('SfpBase.reset is not implemented')
            return _truthy(fn())

    def sfp_remove_xcvr_api(self, sfp):
        """Calls `SfpBase.remove_xcvr_api()` on the SfpInfo at `sfp`."""
        dev = self._find_sfp_info(sfp)
        with self._hatch.device_lock(dev):
            fn = _get(dev, 'remove_xcvr_api')
            if fn is None:
                raise NotImplementedError('SfpBase.remove_xcvr_api is not implemented')
            return fn()

    def sfp_freeze_vdm_stats(self, sfp):
        """Calls `SfpOptoeBase.freeze_vdm_stats()` on the SfpInfo at `sfp`."""
        dev = self._find_sfp_info(sfp)
        with self._hatch.device_lock(dev):
            fn = _get(dev, 'freeze_vdm_stats')
            if fn is None:
                raise NotImplementedError('SfpOptoeBase.freeze_vdm_stats is not implemented')
            return _truthy(fn())

    def sfp_unfreeze_vdm_stats(self, sfp):
        """Calls `SfpOptoeBase.unfreeze_vdm_stats()` on the SfpInfo at `sfp`."""
        dev = self._find_sfp_info(sfp)
        with self._hatch.device_lock(dev):
            fn = _get(dev, 'unfreeze_vdm_stats')
            if fn is None:
                raise NotImplementedError('SfpOptoeBase.unfreeze_vdm_stats is not implemented')
            return _truthy(fn())

    def sfp_read_eeprom(self, sfp, offset, num_bytes):
        """Hand-written: Normalise the inherited EEPROM hook's bytearray to bytes, preserving a None read miss."""
        dev = self._find_sfp_info(sfp)
        with self._hatch.device_lock(dev):
            return self._hatch.sfp_read_eeprom(dev, offset, num_bytes)

    def sfp_write_eeprom(self, sfp, offset, data):
        """Hand-written: The inherited EEPROM hook requires a bytearray buffer and a length derived from the supplied transport bytes."""
        dev = self._find_sfp_info(sfp)
        with self._hatch.device_lock(dev):
            return self._hatch.sfp_write_eeprom(dev, offset, data)

    def sfp_is_flat_memory(self, sfp):
        """Calls `SfpBase.get_xcvr_api().is_flat_memory()` on the SfpInfo at `sfp`."""
        dev = self._find_sfp_info(sfp)
        with self._hatch.device_lock(dev):
            dev = _call(_get(dev, 'get_xcvr_api'))
            if dev is None:
                return _truthy(None)
            fn = _get(dev, 'is_flat_memory')
            if fn is None:
                raise NotImplementedError('SfpBase.get_xcvr_api.is_flat_memory is not implemented')
            return _truthy(fn())

    def sfp_get_module_type_abbreviation(self, sfp):
        """Calls `SfpBase.get_xcvr_api().get_module_type_abbreviation()` on the SfpInfo at `sfp`."""
        dev = self._find_sfp_info(sfp)
        with self._hatch.device_lock(dev):
            dev = _call(_get(dev, 'get_xcvr_api'))
            if dev is None:
                return None
            fn = _get(dev, 'get_module_type_abbreviation')
            if fn is None:
                raise NotImplementedError('SfpBase.get_xcvr_api.get_module_type_abbreviation is not implemented')
            return fn()

    def sfp_is_coherent_module(self, sfp):
        """Calls `SfpBase.get_xcvr_api().is_coherent_module()` on the SfpInfo at `sfp`."""
        dev = self._find_sfp_info(sfp)
        with self._hatch.device_lock(dev):
            dev = _call(_get(dev, 'get_xcvr_api'))
            if dev is None:
                return _truthy(None)
            fn = _get(dev, 'is_coherent_module')
            if fn is None:
                raise NotImplementedError('SfpBase.get_xcvr_api.is_coherent_module is not implemented')
            return _truthy(fn())

    def sfp_get_module_state(self, sfp):
        """Calls `SfpBase.get_xcvr_api().get_module_state()` on the SfpInfo at `sfp`."""
        dev = self._find_sfp_info(sfp)
        with self._hatch.device_lock(dev):
            dev = _call(_get(dev, 'get_xcvr_api'))
            if dev is None:
                return None
            fn = _get(dev, 'get_module_state')
            if fn is None:
                raise NotImplementedError('SfpBase.get_xcvr_api.get_module_state is not implemented')
            return fn()

    def sfp_get_cmis_rev(self, sfp):
        """Calls `SfpBase.get_xcvr_api().get_cmis_rev()` on the SfpInfo at `sfp`."""
        dev = self._find_sfp_info(sfp)
        with self._hatch.device_lock(dev):
            dev = _call(_get(dev, 'get_xcvr_api'))
            if dev is None:
                return None
            fn = _get(dev, 'get_cmis_rev')
            if fn is None:
                raise NotImplementedError('SfpBase.get_xcvr_api.get_cmis_rev is not implemented')
            return fn()

    def sfp_get_application_advertisement(self, sfp):
        """Calls `SfpBase.get_xcvr_api().get_application_advertisement()` on the SfpInfo at `sfp`."""
        dev = self._find_sfp_info(sfp)
        with self._hatch.device_lock(dev):
            dev = _call(_get(dev, 'get_xcvr_api'))
            if dev is None:
                return _escape_hatch.json_dumps(None)
            fn = _get(dev, 'get_application_advertisement')
            if fn is None:
                raise NotImplementedError('SfpBase.get_xcvr_api.get_application_advertisement is not implemented')
            return _escape_hatch.json_dumps(fn())

    def sfp_get_datapath_state(self, sfp):
        """Calls `SfpBase.get_xcvr_api().get_datapath_state()` on the SfpInfo at `sfp`."""
        dev = self._find_sfp_info(sfp)
        with self._hatch.device_lock(dev):
            dev = _call(_get(dev, 'get_xcvr_api'))
            if dev is None:
                return _escape_hatch.json_dumps(None)
            fn = _get(dev, 'get_datapath_state')
            if fn is None:
                raise NotImplementedError('SfpBase.get_xcvr_api.get_datapath_state is not implemented')
            return _escape_hatch.json_dumps(fn())

    def sfp_get_config_datapath_hostlane_status(self, sfp):
        """Calls `SfpBase.get_xcvr_api().get_config_datapath_hostlane_status()` on the SfpInfo at `sfp`."""
        dev = self._find_sfp_info(sfp)
        with self._hatch.device_lock(dev):
            dev = _call(_get(dev, 'get_xcvr_api'))
            if dev is None:
                return _escape_hatch.json_dumps(None)
            fn = _get(dev, 'get_config_datapath_hostlane_status')
            if fn is None:
                raise NotImplementedError('SfpBase.get_xcvr_api.get_config_datapath_hostlane_status is not implemented')
            return _escape_hatch.json_dumps(fn())

    def sfp_get_dpinit_pending(self, sfp):
        """Calls `SfpBase.get_xcvr_api().get_dpinit_pending()` on the SfpInfo at `sfp`."""
        dev = self._find_sfp_info(sfp)
        with self._hatch.device_lock(dev):
            dev = _call(_get(dev, 'get_xcvr_api'))
            if dev is None:
                return _escape_hatch.json_dumps(None)
            fn = _get(dev, 'get_dpinit_pending')
            if fn is None:
                raise NotImplementedError('SfpBase.get_xcvr_api.get_dpinit_pending is not implemented')
            return _escape_hatch.json_dumps(fn())

    def set_fan_led(self, fan, color):
        """Set the LED on one fan.

        Separate from `set_fan_drawer_led` on purpose.  thermalctld sets the
        fan's LED and then its drawer's with the same colour, tolerating
        either being unimplemented (thermalctld:547-550); folding the two into
        one call would hide which of them a platform refused."""
        dev = self._find_fan_info(fan)
        fn = _get(dev, 'set_status_led')
        if fn is None:
            raise NotImplementedError('FanBase.set_status_led is not implemented')
        return _truthy(fn(color))

    def set_fan_drawer_led(self, drawer, color):
        """Calls `FanDrawerBase.set_status_led()` on the FanDrawerInfo at `drawer`."""
        dev = self._find_fan_drawer_info(drawer)
        fn = _get(dev, 'set_status_led')
        if fn is None:
            raise NotImplementedError('FanDrawerBase.set_status_led is not implemented')
        return _truthy(fn(color))

    def set_fan_speed(self, fan, speed):
        """Calls `FanBase.set_speed()` on the FanInfo at `fan`."""
        dev = self._find_fan_info(fan)
        fn = _get(dev, 'set_speed')
        if fn is None:
            raise NotImplementedError('FanBase.set_speed is not implemented')
        return _truthy(fn(speed))

    def set_psu_led(self, psu, color):
        """Calls `PsuBase.set_status_led()` on the PsuInfo at `psu`."""
        dev = self._find_psu_info(psu)
        fn = _get(dev, 'set_status_led')
        if fn is None:
            raise NotImplementedError('PsuBase.set_status_led is not implemented')
        return _truthy(fn(color))

    def get_module_reboot_cause(self, module):
        """Why a module last restarted, asked when it restarts.

        Deliberately not a column of `ModuleInfo`.  A row is built eagerly, so
        a column here would be read once per polling cycle -- and on Mellanox
        this getter *logs*: `module.py:477,482` emits a NOTICE naming the
        reason every time it is called.  As a column it produced 84 identical
        NOTICE lines per DPU in a fourteen-minute window on a SmartSwitch, 358
        lines where the Python daemon wrote 20, because Python asks only at the
        moment a module changes state (`chassisd:896,904`).

        That is not merely noise.  pmon's rsyslog is rate limited, and a flood
        of redundant NOTICE spends the budget that a real alarm needs.

        The rule this establishes: a getter with a side effect, or one whose
        answer is meaningful per event rather than per cycle, is a method the
        caller invokes, not a column the row carries.

        `get_reboot_cause()` answers `(cause, detail)` and both halves are
        published; see `ModuleRebootCause` for what taking only the first one
        cost, and why the fix is a row rather than a second method."""
        dev = self._find_module_info(module)
        fn = _get(dev, 'get_reboot_cause')
        if fn is None:
            raise NotImplementedError('ModuleBase.get_reboot_cause is not implemented')
        answer = fn()
        return ModuleRebootCause(cause=_at(answer, 0), detail=_at(answer, 1))

    def get_module_midplane_down_reason(self, module):
        """Why a module's midplane went down, asked when it goes down.

        A method rather than a column of `ModuleInfo`, by the rule
        `get_module_reboot_cause` states: the answer means something at the
        moment of the transition, not on every polling cycle."""
        dev = self._find_module_info(module)
        fn = _get(dev, 'get_midplane_down_reason')
        if fn is None:
            raise NotImplementedError('ModuleBase.get_midplane_down_reason is not implemented')
        answer = fn()
        return ModuleMidplaneDownReason(reason=_at(answer, 0), detail=_at(answer, 1))

    def get_psu_master_led(self, psu):
        """The colour of the LED every hot-swappable PSU shares.

        `PsuBase.get_status_master_led` is a `@classmethod` over a class
        attribute, so any PSU answers for all of them; a PSU row's key is how
        the facade reaches an instance to ask."""
        dev = self._find_psu_info(psu)
        fn = _get(dev, 'get_status_master_led')
        if fn is None:
            raise NotImplementedError('PsuBase.get_status_master_led is not implemented')
        return fn()

    def set_psu_master_led(self, psu, color):
        """One LED shared by every hot-swappable PSU.

        Addressed through a PSU row like the getter, and for the same reason:
        `set_status_master_led` is a `@classmethod` on `PsuBase`, so any PSU
        sets it for all of them -- but it is not on the chassis, and reaching
        for it there would fail on every platform."""
        dev = self._find_psu_info(psu)
        fn = _get(dev, 'set_status_master_led')
        if fn is None:
            raise NotImplementedError('PsuBase.set_status_master_led is not implemented')
        return _truthy(fn(color))

    def reboot_module(self, module, reboot_type):
        """Calls `ModuleBase.reboot()` on the ModuleInfo at `module`."""
        dev = self._find_module_info(module)
        fn = _get(dev, 'reboot')
        if fn is None:
            raise NotImplementedError('ModuleBase.reboot is not implemented')
        return _truthy(fn(reboot_type))

    def set_module_admin_state(self, module, up):
        """Calls `ModuleBase.set_admin_state()` on the ModuleInfo at `module`."""
        dev = self._find_module_info(module)
        fn = _get(dev, 'set_admin_state')
        if fn is None:
            raise NotImplementedError('ModuleBase.set_admin_state is not implemented')
        return _truthy(fn((1 if up else 0)))

    def set_module_admin_state_gracefully(self, module, up):
        """Admin-down that lets the module's services stop first.

        Separate from `set_module_admin_state` because it blocks for as long
        as the halt takes, and a caller polling on a timer needs to know which
        of the two it asked for."""
        dev = self._find_module_info(module)
        fn = _get(dev, 'set_admin_state_gracefully')
        if fn is None:
            raise NotImplementedError('ModuleBase.set_admin_state_gracefully is not implemented')
        return _truthy(fn((1 if up else 0)))

    def power_cycle_module(self, module):
        """Calls `ModuleBase.do_power_cycle()` on the ModuleInfo at `module`."""
        dev = self._find_module_info(module)
        fn = _get(dev, 'do_power_cycle')
        if fn is None:
            raise NotImplementedError('ModuleBase.do_power_cycle is not implemented')
        return _truthy(fn())

    def module_pre_shutdown(self, module):
        """Calls `ModuleBase.module_pre_shutdown()` on the ModuleInfo at `module`."""
        dev = self._find_module_info(module)
        fn = _get(dev, 'module_pre_shutdown')
        if fn is None:
            raise NotImplementedError('ModuleBase.module_pre_shutdown is not implemented')
        return _truthy(fn())

    def module_post_startup(self, module):
        """Calls `ModuleBase.module_post_startup()` on the ModuleInfo at `module`."""
        dev = self._find_module_info(module)
        fn = _get(dev, 'module_post_startup')
        if fn is None:
            raise NotImplementedError('ModuleBase.module_post_startup is not implemented')
        return _truthy(fn())

    def get_module_state_transition(self, module):
        """Read one module's live transition flag without polling its peers.

        chassisd must check the lock immediately before recovery, using the
        module's own name, rather than a cached all-module snapshot."""
        dev = self._find_module_info(module)
        name = _text(_call(_get(dev, 'get_name')))
        if name is None:
            return None
        fn = _get(dev, 'get_module_state_transition')
        if fn is None:
            raise NotImplementedError('ModuleBase.get_module_state_transition is not implemented')
        return _truthy(fn(name))

    def set_module_state_transition(self, module, transition_type):
        """`pass_key`: the base class takes the module's own name as well.

        Only True confirms that the transition lock was acquired. False
        means another operation holds it; None means the module name or lock
        result is unavailable. Both False and None must be treated as lock
        not acquired: the caller must not proceed with recovery."""
        dev = self._find_module_info(module)
        name = _text(_call(_get(dev, 'get_name')))
        if name is None:
            return None
        fn = _get(dev, 'set_module_state_transition')
        if fn is None:
            raise NotImplementedError('ModuleBase.set_module_state_transition is not implemented')
        return _truthy(fn(name, transition_type))

    def clear_module_state_transition(self, module):
        """Calls `ModuleBase.clear_module_state_transition()` on the ModuleInfo at `module`."""
        dev = self._find_module_info(module)
        name = _text(_call(_get(dev, 'get_name')))
        if name is None:
            return None
        fn = _get(dev, 'clear_module_state_transition')
        if fn is None:
            raise NotImplementedError('ModuleBase.clear_module_state_transition is not implemented')
        return _truthy(fn(name))

    def clear_module_gnoi_halt(self, module):
        """Calls `ModuleBase.clear_module_gnoi_halt_in_progress()` on the ModuleInfo at `module`."""
        dev = self._find_module_info(module)
        fn = _get(dev, 'clear_module_gnoi_halt_in_progress')
        if fn is None:
            raise NotImplementedError('ModuleBase.clear_module_gnoi_halt_in_progress is not implemented')
        return _truthy(fn())

    def set_sensor_high_threshold(self, sensor, value):
        """Calls `SensorBase.set_high_threshold()` on the SensorInfo at `sensor`."""
        dev = self._find_sensor_info(sensor)
        fn = _get(dev, 'set_high_threshold')
        if fn is None:
            raise NotImplementedError('SensorBase.set_high_threshold is not implemented')
        return _truthy(fn(value))

    def set_sensor_low_threshold(self, sensor, value):
        """Calls `SensorBase.set_low_threshold()` on the SensorInfo at `sensor`."""
        dev = self._find_sensor_info(sensor)
        fn = _get(dev, 'set_low_threshold')
        if fn is None:
            raise NotImplementedError('SensorBase.set_low_threshold is not implemented')
        return _truthy(fn(value))

    def get_module_key(self, name):
        """Hand-written: answers the key the index leads to, not the index"""
        return self._hatch.get_module_key(name)

    def get_component_key(self, name):
        """Hand-written: a name is resolved within one parent, and a duplicate is refused"""
        return self._hatch.get_component_key(name)

    def get_module_component_key(self, module, name):
        """Hand-written: see get_component_key"""
        return self._hatch.get_module_component_key(module, name)

    def get_available_firmware_version(self, component, image_path):
        """Calls `ComponentBase.get_available_firmware_version()` on the ComponentInfo at `component`."""
        dev = self._find_component_info(component)
        fn = _get(dev, 'get_available_firmware_version')
        if fn is None:
            raise NotImplementedError('ComponentBase.get_available_firmware_version is not implemented')
        return fn(image_path)

    def get_firmware_update_notification(self, component, image_path):
        """Calls `ComponentBase.get_firmware_update_notification()` on the ComponentInfo at `component`."""
        dev = self._find_component_info(component)
        fn = _get(dev, 'get_firmware_update_notification')
        if fn is None:
            raise NotImplementedError('ComponentBase.get_firmware_update_notification is not implemented')
        return fn(image_path)

    def install_firmware(self, component, image_path):
        """Calls `ComponentBase.install_firmware()` on the ComponentInfo at `component`."""
        dev = self._find_component_info(component)
        fn = _get(dev, 'install_firmware')
        if fn is None:
            raise NotImplementedError('ComponentBase.install_firmware is not implemented')
        return _truthy(fn(image_path))

    def update_firmware(self, component, image_path):
        """`ComponentBase.update_firmware` returns False on a missing path and
        nothing at all on success, so only a False says anything."""
        dev = self._find_component_info(component)
        fn = _get(dev, 'update_firmware')
        if fn is None:
            raise NotImplementedError('ComponentBase.update_firmware is not implemented')
        return _truthy(fn(image_path))

    def auto_update_firmware(self, component, image_path, boot_type):
        """Returns one of `ComponentBase.FW_AUTO_*`."""
        dev = self._find_component_info(component)
        fn = _get(dev, 'auto_update_firmware')
        if fn is None:
            raise NotImplementedError('ComponentBase.auto_update_firmware is not implemented')
        return fn(image_path, boot_type)

    def arm_watchdog(self, seconds):
        """Arm, and say for how long it actually armed.

        `WatchdogBase.arm` answers the seconds it settled on, which need not
        be the seconds asked for, and -1 on failure."""
        target = _call(_get(self._chassis, 'get_watchdog'))
        if target is None:
            return None
        fn = _get(target, 'arm')
        if fn is None:
            raise NotImplementedError('ChassisBase.get_watchdog.arm is not implemented')
        return fn(seconds)

    def disarm_watchdog(self):
        """Calls `ChassisBase.get_watchdog().disarm()`."""
        target = _call(_get(self._chassis, 'get_watchdog'))
        if target is None:
            return _truthy(None)
        fn = _get(target, 'disarm')
        if fn is None:
            raise NotImplementedError('ChassisBase.get_watchdog.disarm is not implemented')
        return _truthy(fn())

    def initialize_system_led(self):
        """The base class spells this `initizalize_system_led`.

        The typo is part of the shipped API, so `Calls` carries it; the facade
        does not have to repeat it."""
        fn = _get(self._chassis, 'initizalize_system_led')
        if fn is None:
            raise NotImplementedError('ChassisBase.initizalize_system_led is not implemented')
        return _truthy(fn())

    def init_midplane_switch(self):
        """Calls `ChassisBase.init_midplane_switch()`."""
        fn = _get(self._chassis, 'init_midplane_switch')
        if fn is None:
            raise NotImplementedError('ChassisBase.init_midplane_switch is not implemented')
        return _truthy(fn())

    def set_chassis_led(self, color):
        """The whole platform API surface healthd reaches.

        `health_checker/manager.py:77`.  It is not a pmon daemon -- it runs on
        the host -- which is why this one method is worth naming.

        The colour is a `str`, not a `LedColor`: healthd takes it from the
        platform's `system_health_monitoring_config.json`, where vendors use
        their own ("amber_blink", "orange_blink", "yellow").  The answer is
        `set_status_led`'s bool, so a caller can log a set that failed."""
        fn = _get(self._chassis, 'set_status_led')
        if fn is None:
            raise NotImplementedError('ChassisBase.set_status_led is not implemented')
        return _truthy(fn(color))

    def change_sed_password(self, new_password):
        """Calls `ChassisBase.get_sed_mgmt().change_sed_password()`."""
        target = _call(_get(self._chassis, 'get_sed_mgmt'))
        if target is None:
            return _truthy(None)
        fn = _get(target, 'change_sed_password')
        if fn is None:
            raise NotImplementedError('ChassisBase.get_sed_mgmt.change_sed_password is not implemented')
        return _truthy(fn(new_password))

    def reset_sed_password(self):
        """Calls `ChassisBase.get_sed_mgmt().reset_sed_password()`."""
        target = _call(_get(self._chassis, 'get_sed_mgmt'))
        if target is None:
            return _truthy(None)
        fn = _get(target, 'reset_sed_password')
        if fn is None:
            raise NotImplementedError('ChassisBase.get_sed_mgmt.reset_sed_password is not implemented')
        return _truthy(fn())

    def bmc_open_session(self):
        """Hand-written: every BMC command answers a tuple, and not the same tuple: (code, message), (code, (message, (session_id, token))) and (code, (task_id, message)) all appear. Unpacking each into one row shape is a decision per method rather than a rule."""
        return self._hatch.bmc_open_session()

    def bmc_close_session(self, session_id):
        """Hand-written: see bmc_open_session"""
        return self._hatch.bmc_close_session(session_id)

    def bmc_reset_root_password(self):
        """Hand-written: see bmc_open_session"""
        return self._hatch.bmc_reset_root_password()

    def bmc_reset(self, graceful):
        """Hand-written: see bmc_open_session"""
        return self._hatch.bmc_reset(graceful)

    def bmc_update_firmware(self, image_path):
        """Hand-written: see bmc_open_session"""
        return self._hatch.bmc_update_firmware(image_path)

    def bmc_trigger_debug_log_dump(self):
        """Hand-written: see bmc_open_session"""
        return self._hatch.bmc_trigger_debug_log_dump()

    def bmc_get_debug_log_dump(self, task_id, filename, path):
        """Hand-written: see bmc_open_session"""
        return self._hatch.bmc_get_debug_log_dump(task_id, filename, path)

    def get_asics(self):
        """Hand-written: get_all_asics answers a list of (asic_id, pci_address) tuples rather than a list of device objects, so there is nothing for a flatten plan to call a getter on."""
        return self._hatch.get_asics()

    def tm_initialize(self):
        """Hand-written: get_thermal_manager() returns a class, not an instance; its twelve methods are all @classmethod over process-global state, and run_policy takes the chassis back as an argument. The facade holds the chassis and passes it, so these four calls take no arguments and the bridge never re-enters Python from Rust from Python."""
        return self._hatch.tm_initialize()

    def tm_run_policy(self):
        """Hand-written: see tm_initialize"""
        return self._hatch.tm_run_policy()

    def tm_get_interval(self):
        """Hand-written: see tm_initialize"""
        return self._hatch.tm_get_interval()

    def tm_deinitialize(self):
        """Hand-written: see tm_initialize"""
        return self._hatch.tm_deinitialize()

    def tm_stop(self):
        """Hand-written: see tm_initialize"""
        return self._hatch.tm_stop()

    def notify_shutdown(self):
        """Hand-written: Not a base-class method.  A vendor may install SIGTERM/SIGINT handlers while its chassis is built so that its readiness waits abort on shutdown -- mlnx's utils.watch_shutdown_signals() (chassis.py:151), whose event ends the 300 s wait in ThermalUpdater.start() on SPC1.  In a Rust daemon the daemon owns the signals, so the bridge keeps those handlers when the chassis is built and this runs them."""
        return self._hatch.notify_shutdown()

    def eeprom_update_db(self):
        """Hand-written: The platform writes this table itself.  `Eeprom.update_eeprom_db()` (sonic_platform_base/sonic_eeprom/eeprom_tlvinfo.py, which every vendor Eeprom subclasses) decodes the raw EEPROM and hmsets EEPROM_INFO through an EepromRedisVisitor: a TlvHeader row, a Checksum row, a State row, and one row per TLV carrying Name, Len and Value. `get_system_eeprom_info()` -- the source get_eeprom() rows come from -- answers only code->value, so rebuilding that table from the rows would publish a strictly poorer one and `show platform syseeprom` would lose the names and lengths. Calling the platform's own writer keeps the table byte-identical to the Python daemon's; the alternative is reimplementing ONIE TLV decoding in Rust. A platform API that writes a database is a layering fault, and phase 2 cannot carry this method across as-is -- it is declared here so that is a decision someone makes rather than discovers."""
        return self._hatch.eeprom_update_db()

    def get_storage_devices(self):
        """Hand-written: stormond does not reach the platform through the chassis either: `StorageDevices()` walks /sys/block and picks a utility class per disk, and the object it picks may be None.  The readings are only valid after `fetch_parse_info(/dev/<disk>)` has been called for that disk -- an ordering no column annotation expresses, and the reason this is one method rather than eleven."""
        return self._hatch.get_storage_devices()

    def get_pcie_devices(self):
        """Hand-written: pcied does not reach the platform through the chassis at all: it constructs `sonic_platform.pcie.Pcie(platform_path)`, or `sonic_platform_base.sonic_pcie.pcie_common.PcieUtil` when the vendor ships none, and that two-step import with a fallback is a decision rather than a call.  The rows are the yaml's own columns with hex strings parsed; nothing else is reshaped."""
        return self._hatch.get_pcie_devices()

    def get_pcie_aer_stats(self, bus, dev, func):
        """Hand-written: Same object as get_pcie_devices, so the same two-step construction; and the answer is a mapping of mappings whose keys are whatever the kernel printed in aer_dev_correctable and its two siblings, which no column list can enumerate."""
        return self._hatch.get_pcie_aer_stats(bus, dev, func)

    def get_change_event(self, timeout_ms):
        """Hand-written: get_change_event returns a two-level mapping whose leaf is a stringly-typed enumeration documented only in prose, and whose outer keys vary by platform. Flattening it into rows is mechanical, but deciding that `ok` is data rather than an error is not: ok=False is how a platform reports a system-level event, not how it reports a failed call."""
        return self._hatch.get_change_event(timeout_ms)


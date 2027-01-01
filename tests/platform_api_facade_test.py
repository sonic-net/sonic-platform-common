"""The generated facade, against a chassis that misbehaves the way real ones do.

Every mock below reproduces something a shipped platform actually does: a PSU
that is not present, a platform with no PDBs at all, a sensor that reports
'N/A' where a float is declared, a device with no name.  A facade that only
works against a well-behaved chassis would not survive first contact -- the
whole reason the daemons each grew a `try_get()` is that none of this is rare.
"""

import contextlib
import enum
import errno
import functools
import json
import math
import signal
import sys
import threading
from unittest import mock

import pytest

try:
    import sonic_py_common  # noqa: F401
except ImportError:
    # Reaching sonic_platform_base.sensor_fs runs the package __init__, which
    # imports sfp_base -> sonic_xcvr -> sonic_py_common.  Same stub the
    # repository's own tests use (tests/bmc_watchdog_test.py:13).
    sys.modules['sonic_py_common'] = mock.MagicMock()
    sys.modules['sonic_py_common.logger'] = mock.MagicMock()
    sys.modules['sonic_py_common.syslogger'] = mock.MagicMock()

from sonic_platform_api.facade import (ChassisInfoCols, FanDrawerInfoCols,
                                       FanInfoCols, ModuleInfoCols, PlatformApi)


class Thermal(object):
    def __init__(self, name=None, temp=None, high=None):
        self._name, self._temp, self._high = name, temp, high

    def get_name(self):
        if self._name is None:
            raise NotImplementedError
        return self._name

    def get_temperature(self):
        return self._temp

    def get_high_threshold(self):
        return self._high

    def is_replaceable(self):
        raise NotImplementedError


class Fan(object):
    def __init__(self, name, speed=None, direction=None, present=True):
        self._name, self._speed, self._direction = name, speed, direction
        self._present = present
        self.led = None

    def get_name(self):
        return self._name

    def get_presence(self):
        # A fan that is there: thermalctld reads a fan's speeds and direction
        # only then (thermalctld:471-478).
        return self._present

    def get_speed(self):
        return self._speed

    def get_direction(self):
        return self._direction

    def set_status_led(self, color):
        self.led = color
        return True


class Drawer(object):
    def __init__(self, name, fans):
        self._name, self._fans = name, fans

    def get_name(self):
        return self._name

    def get_all_fans(self):
        return self._fans


class Psu(object):
    def __init__(self, name=None, present=True, thermals=(), fans=()):
        self._name, self._present = name, present
        self._thermals, self._fans = list(thermals), list(fans)

    def get_name(self):
        if self._name is None:
            raise NotImplementedError
        return self._name

    def get_presence(self):
        return self._present

    def get_all_thermals(self):
        return self._thermals

    def get_all_fans(self):
        return self._fans


class Module(object):
    def __init__(self, name, thermals=(), psus=(), fans=()):
        self._name = name
        self._thermals, self._psus, self._fans = list(thermals), list(psus), list(fans)

    def get_name(self):
        return self._name

    def get_all_thermals(self):
        return self._thermals

    def get_all_psus(self):
        return self._psus

    def get_all_fans(self):
        return self._fans


class Chassis(object):
    def __init__(self, thermals=(), psus=(), modules=(), drawers=(), modular=False,
                 eeprom=None):
        self._thermals, self._psus = list(thermals), list(psus)
        self._modules, self._drawers = list(modules), list(drawers)
        self._modular = modular
        self.led = None
        # None means the platform has no get_eeprom at all, which is one of the
        # three ways not to have one that the hatch has to survive.
        self._eeprom = eeprom

    def get_eeprom(self):
        if self._eeprom is None:
            raise NotImplementedError
        return self._eeprom

    def get_all_thermals(self):
        return self._thermals

    def get_all_psus(self):
        return self._psus

    def get_all_pdbs(self):
        # A PSU-based platform: the source is absent, not empty.
        raise NotImplementedError

    def get_all_modules(self):
        return self._modules

    def get_all_fan_drawers(self):
        return self._drawers

    def is_modular_chassis(self):
        return self._modular

    def set_status_led(self, color):
        self.led = color
        return True


def names(rows):
    return [(r.name, r.parent_name) for r in rows]


# -- traversal -------------------------------------------------------------

def test_chassis_thermals_are_published_under_chassis_1():
    api = PlatformApi(Chassis(thermals=[Thermal('ASIC', 42.5)]))
    assert names(api.get_thermals()) == [('ASIC', 'chassis 1')]


def test_absent_psu_contributes_no_thermals():
    api = PlatformApi(Chassis(psus=[
        Psu('PSU-1', present=True, thermals=[Thermal('t1', 40.0)]),
        Psu('PSU-2', present=False, thermals=[Thermal('t2', 41.0)]),
    ]))
    assert names(api.get_thermals()) == [('t1', 'PSU-1')]


def test_psu_without_a_name_falls_back_to_its_index():
    api = PlatformApi(Chassis(psus=[Psu(None, thermals=[Thermal('t', 1.0)])]))
    assert names(api.get_thermals()) == [('t', 'PSU 1')]


def test_a_platform_with_no_pdbs_is_not_an_error():
    # Chassis.get_all_pdbs raises; the source is declared optional.
    api = PlatformApi(Chassis(thermals=[Thermal('ASIC', 1.0)]))
    assert len(api.get_thermals()) == 1


def test_module_thermals_only_on_a_modular_chassis():
    mod = Module('LC1', thermals=[Thermal('m', 30.0)])
    assert api_thermal_count(Chassis(modules=[mod], modular=False)) == 0
    assert api_thermal_count(Chassis(modules=[mod], modular=True)) == 1


def api_thermal_count(chassis):
    return len(PlatformApi(chassis).get_thermals())


def test_four_hop_traversal_nests_the_parent_name():
    # chassis -> module -> psu -> thermal, the deepest chain any consumer walks.
    mod = Module('LC1', psus=[Psu(None, thermals=[Thermal('t', 50.0)])])
    api = PlatformApi(Chassis(modules=[mod], modular=True))
    assert names(api.get_thermals()) == [('t', 'LC1 PSU 1')]


def test_declared_source_order_is_preserved():
    api = PlatformApi(Chassis(
        thermals=[Thermal('c', 1.0)],
        psus=[Psu('P', thermals=[Thermal('p', 2.0)])],
        modules=[Module('M', thermals=[Thermal('m', 3.0)])],
        modular=True,
    ))
    assert [n for n, _p in names(api.get_thermals())] == ['c', 'p', 'm']


# -- values ----------------------------------------------------------------

def test_na_is_a_missing_reading_not_a_value():
    api = PlatformApi(Chassis(thermals=[Thermal('t', 'N/A')]))
    assert api.get_thermals()[0].temperature is None


def test_a_number_returned_as_a_string_is_coerced():
    api = PlatformApi(Chassis(thermals=[Thermal('t', '51')]))
    assert api.get_thermals()[0].temperature == 51.0


def test_an_unimplemented_getter_reads_as_absent():
    api = PlatformApi(Chassis(thermals=[Thermal('t', 20.0, high=None)]))
    assert api.get_thermals()[0].high_threshold is None


def test_a_nameless_thermal_takes_the_key_its_consumers_publish():
    api = PlatformApi(Chassis(psus=[Psu('PSU-1', thermals=[Thermal(None, 1.0)])]))
    assert api.get_thermals()[0].name == 'PSU-1 Thermal 1'


def test_is_replaceable_defaults_rather_than_vanishing():
    # Thermal.is_replaceable raises; the field is declared with a default.
    api = PlatformApi(Chassis(thermals=[Thermal('t', 1.0)]))
    assert api.get_thermals()[0].is_replaceable is False


def test_a_getter_that_takes_the_device_name_is_called_with_it():
    """`WithName()`: `ModuleBase.get_module_state_transition(module_name)` takes
    the name, and Python passes it (`chassisd:1271`).

    A zero-argument call raises, and the row is built eagerly, so that one
    column would take the whole row with it -- on a SmartSwitch NPU that left
    chassisd logging "Failed to read the modules" every cycle with
    CHASSIS_MIDPLANE_TABLE empty.
    """
    class M(Module):
        def __init__(self, name):
            super(M, self).__init__(name)
            self.seen = None

        def get_module_state_transition(self, module_name):
            self.seen = module_name
            return True

    m = M('DPU0')
    row, = PlatformApi(Chassis(modules=[m])).get_modules()
    assert row.state_transition is True
    assert m.seen == 'DPU0', 'the getter was not given the device name'


def test_a_name_getter_that_answers_nothing_leaves_the_column_absent():
    """No name, no call: the name is read through the same `get_name()` the
    row's own `name` column uses, so the two cannot drift apart."""
    class M(Module):
        def __init__(self):
            super(M, self).__init__('unused')
            self.called = False

        def get_name(self):
            return None

        def get_module_state_transition(self, module_name):
            self.called = True
            return True

    m = M()
    row, = PlatformApi(Chassis(modules=[m])).get_modules()
    assert row.state_transition is None
    assert not m.called


def test_a_name_getter_that_declines_leaves_the_column_absent():
    """NotImplementedError from the named getter is an absent column, not a
    dead row."""
    class M(Module):
        def get_module_state_transition(self, module_name):
            raise NotImplementedError

    row, = PlatformApi(Chassis(modules=[M('DPU0')])).get_modules()
    assert row.state_transition is None


def test_a_with_name_column_is_declinable_like_any_other():
    """`WithName` used to return before the projection gate, so the bit
    existed and turned nothing off.  psud declines this column."""
    class M(Module):
        def __init__(self, name):
            super(M, self).__init__(name)
            self.called = False

        def get_module_state_transition(self, module_name):
            self.called = True
            return True

    m = M('DPU0')
    row, = PlatformApi(Chassis(modules=[m])).get_modules(ModuleInfoCols.PRESENCE)
    assert not m.called, 'a declined WithName column was read'
    assert row.state_transition is None


def test_a_vendor_that_narrowed_a_signature_loses_only_that_column():
    """`Narrowed()`: `ChassisBase.get_dpu_id` is `(self, **kwargs)` in the base
    class and `(self, name)` on Mellanox, so the row's zero-argument call
    raises TypeError on a SmartSwitch NPU.

    The row is built eagerly, so without this that one column would take the
    whole `ChassisInfo` with it, and a caller that only wanted `is_smartswitch`
    would read None and conclude the platform is a fixed switch.
    """
    class C(object):
        def get_name(self):
            return 'chassis 1'

        def is_smartswitch(self):
            return True

        def get_dpu_id(self, name):        # narrowed: no zero-arg call
            return 3

    row = PlatformApi(C()).get_chassis_info()
    assert row.dpu_id is None, 'a narrowed getter should read as absent'
    assert row.is_smartswitch is True, 'and must not take the row with it'


def test_a_type_error_anywhere_else_is_not_swallowed():
    """`_call` deliberately does not catch TypeError: everywhere but a
    `Narrowed()` column it means the generator emitted the wrong call."""
    class C(object):
        def get_name(self):
            return 'chassis 1'

        def get_serial(self, required):    # not declared Narrowed
            return 'x'

    with pytest.raises(TypeError):
        PlatformApi(C()).get_chassis_info()


def test_every_projected_row_declines_the_columns_it_was_not_asked_for():
    """The three rows psud narrows, each checked the same way.

    Statement coverage cannot answer this: the per-column gates all live inside
    one multi-line `return <Row>(...)`, so coverage.py attributes them to the
    `return` and reports them covered whichever way each gate went.  Only a
    test that watches the getters can tell a declined column from a read one.
    """
    def watched(obj, getters):
        obj.asked = []
        for g in getters:
            def record(_g=g):
                obj.asked.append(_g)
                return None
            setattr(obj, g, record)
        return obj

    # --- FanDrawerInfo: psud wants presence and power draw, not the serial.
    drawer = watched(Drawer('D1', []), ['get_serial', 'get_model', 'get_status',
                                        'get_status_led', 'get_presence'])
    api = PlatformApi(Chassis(drawers=[drawer]))
    row, = api.get_fan_drawers(
        FanDrawerInfoCols.PRESENCE | FanDrawerInfoCols.MAXIMUM_CONSUMED_POWER)
    assert 'get_presence' in drawer.asked
    assert 'get_serial' not in drawer.asked and 'get_model' not in drawer.asked
    assert row.serial is None and row.model is None
    assert row.name == 'D1'

    # --- ModuleInfo: the same, and not the midplane chassisd cares about.
    module = watched(Module('DPU0'), ['get_presence', 'get_serial',
                                      'is_midplane_reachable', 'get_midplane_ip'])
    api = PlatformApi(Chassis(modules=[module]))
    row, = api.get_modules(
        ModuleInfoCols.PRESENCE | ModuleInfoCols.MAXIMUM_CONSUMED_POWER)
    assert 'get_presence' in module.asked
    assert 'is_midplane_reachable' not in module.asked
    assert 'get_midplane_ip' not in module.asked
    assert row.is_midplane_reachable is None and row.midplane_ip is None

    # --- And asking for nothing declinable still yields a named row, which is
    # what `_find_<row>()` walks these for.
    module2 = watched(Module('DPU1'), ['get_presence', 'get_serial'])
    row, = PlatformApi(Chassis(modules=[module2])).get_modules(ModuleInfoCols.NONE)
    assert module2.asked == []
    assert row.name == 'DPU1'


def test_a_shared_call_is_declined_with_the_columns_that_slice_it():
    """`_share_calls` hoists one call for the columns that slice it; a
    projection has to be able to decline that call too.

    `ChassisBase.get_reboot_cause` is the case that matters: it is shared by
    `reboot_cause` and `reboot_cause_detail`, and mlnx's implementation has a
    `_wait_reboot_cause_ready()` sleep loop.  pcied asks for one column of
    twenty (`is_smartswitch`) and should not wait for a reboot cause nobody
    wanted.
    """
    class Chassis1(object):
        def __init__(self):
            self.asked = []

        def get_name(self):
            return 'chassis 1'

        def is_smartswitch(self):
            return True

        def get_reboot_cause(self):
            self.asked.append('get_reboot_cause')
            return ('cause', '')

    chassis = Chassis1()
    api = PlatformApi(chassis)

    row = api.get_chassis_info(ChassisInfoCols.IS_SMARTSWITCH)
    assert row.is_smartswitch is True
    assert chassis.asked == [], 'a shared call ran for columns nobody asked for'
    assert row.reboot_cause is None

    # And it does run when a column that slices it is asked for.
    row = api.get_chassis_info(ChassisInfoCols.REBOOT_CAUSE)
    assert chassis.asked == ['get_reboot_cause']
    assert row.reboot_cause == 'cause'


def test_the_chassis_name_is_read_only_when_asked_for():
    """A list row's `name` is what a caller publishes it under, so it is
    always read; the chassis is a singleton walked under a fixed name, and its
    own is a column like any other.

    The one that matters: mlnx's `Chassis.get_name()` builds the `Eeprom`
    object, which waits up to 60s for hw-management's EEPROM link.  A caller
    that asked for the status LED alone -- healthd's CLI -- would wait for it,
    where the Python CLI it replaces calls only `get_status_led()`.
    """
    class Chassis1(object):
        def __init__(self):
            self.asked = []

        def get_name(self):
            self.asked.append('get_name')
            return 'Chassis X'

        def get_status_led(self):
            self.asked.append('get_status_led')
            return 'green'

    chassis = Chassis1()
    api = PlatformApi(chassis)

    row = api.get_chassis_info(ChassisInfoCols.STATUS_LED)
    assert chassis.asked == ['get_status_led']
    assert row.status_led == 'green'
    assert row.name == 'chassis 1', 'a declined name holds its declared default'

    chassis.asked = []
    row = api.get_chassis_info(ChassisInfoCols.NAME)
    assert chassis.asked == ['get_name']
    assert row.name == 'Chassis X'

    chassis.asked = []
    assert api.get_chassis_info().name == 'Chassis X'
    assert 'get_name' in chassis.asked


def test_a_declined_column_is_not_read_at_all():
    """`Snapshot(projected=True)`: the getter behind a column the caller did
    not ask for does not run.

    Not an optimisation.  Mellanox's `PsuFan.is_under_speed` reads
    `psu{n}_fan_min`, which a switched-off PSU leaves readable and empty, and
    `read_from_file` logs that at ERR before raising the exception the caller
    swallows.  psud discards the column and polls at 3s; thermalctld uses it
    and polls at 60s.  Whoever asks pays, under their own syslog identifier.
    """
    fan = Fan('f1', 50, 'intake')
    fan.asked = []
    for getter in ('get_speed', 'get_target_speed', 'get_direction',
                   'is_under_speed', 'is_over_speed', 'get_status',
                   'get_model', 'get_serial'):
        def record(_g=getter):
            fan.asked.append(_g)
            return None
        setattr(fan, getter, record)
    api = PlatformApi(Chassis(drawers=[Drawer('D1', [fan])]))

    # What psud asks for, absorbing: direction, speed and LED.
    cols = FanInfoCols.DIRECTION | FanInfoCols.SPEED_PCT | FanInfoCols.STATUS_LED
    row, = api.get_fans(cols, absorb=True)

    assert 'is_under_speed' not in fan.asked, 'a declined column was read'
    assert 'is_over_speed' not in fan.asked
    assert sorted(fan.asked) == ['get_direction', 'get_speed']
    assert row.is_under_speed is None and row.is_over_speed is None
    # Always read: `_find_fan_info()` resolves an action's target by walking
    # these same rows, so a row that could not name itself would be useless.
    assert row.name == 'f1'


def test_the_default_projection_reads_every_column():
    """A caller that has not thought about columns reads what it always read."""
    fan = Fan('f1', 50, 'intake')
    row, = PlatformApi(Chassis(drawers=[Drawer('D1', [fan])])).get_fans()
    assert row.speed_pct == 50 and row.direction == 'intake'


def test_resolving_a_key_does_not_read_the_other_columns():
    """`_find_fan_info` follows the key to one fan.  Reading its speed and
    thresholds on the way is work no action asked for."""
    fan = Fan('f1', 50, 'intake')
    fan.asked = []
    for getter in ('get_speed', 'is_under_speed'):
        def record(_g=getter):
            fan.asked.append(_g)
            return None
        setattr(fan, getter, record)
    api = PlatformApi(Chassis(drawers=[Drawer('D1', [fan])]))

    assert api._find_fan_info('fan_drawers[0]/fans[0]') is fan
    assert fan.asked == [], 'a key lookup read columns it had no use for'


def test_fan_direction_na_is_a_value_and_survives():
    # FanBase.FAN_DIRECTION_NOT_APPLICABLE is the string 'N/A'.  Treating it
    # as a sentinel here would delete the only answer the platform gave.
    drawer = Drawer('D1', [Fan('f1', 50, 'N/A')])
    api = PlatformApi(Chassis(drawers=[drawer]))
    assert api.get_fans()[0].direction == 'N/A'


class _Eeprom(object):
    """What `chassis.get_eeprom()` hands back.  `update_eeprom_db` returns 0 for
    success, which is the convention syseepromd:91 checks."""

    def __init__(self, data=b'raw', rc=0):
        self._data, self._rc, self.wrote = data, rc, None

    def read_eeprom(self):
        if self._data is None:
            raise NotImplementedError
        return self._data

    def update_eeprom_db(self, data):
        self.wrote = data
        return self._rc


def test_the_platform_writes_its_own_eeprom_table():
    # The row surface cannot carry Name/Len/TlvHeader, so this hatch exists to
    # let the platform's own writer publish EEPROM_INFO.  What it must not do is
    # lose the vendor's success convention on the way across.
    eeprom = _Eeprom()
    api = PlatformApi(Chassis(eeprom=eeprom))
    assert api.eeprom_update_db() == 'updated'
    assert eeprom.wrote == b'raw', 'the bytes read must be the bytes written'


def test_a_failed_eeprom_write_says_so_and_does_not_raise():
    # syseepromd logs "Failed to update EEPROM info in database" and leaves
    # the table alone (syseepromd:91-94); a raise here would kill the daemon on
    # a platform whose EEPROM is briefly unwritable.
    api = PlatformApi(Chassis(eeprom=_Eeprom(rc=-1)))
    assert api.eeprom_update_db() == 'update_failed'


def test_an_unreadable_or_absent_eeprom_says_the_read_failed():
    # syseepromd logs "Failed to read EEPROM" for this one (syseepromd:86-88),
    # and only for this one.
    assert PlatformApi(Chassis(eeprom=_Eeprom(data=None))).eeprom_update_db() == 'read_failed'
    assert PlatformApi(Chassis()).eeprom_update_db() == 'read_failed', 'no get_eeprom at all'


def test_a_vendor_enum_crosses_as_the_string_the_stub_declares():
    # Every text column is declared `str` or `Literal[...]`, and the Rust
    # bridge downcasts to str.  A vendor is free to answer with an
    # `enum.Enum` whose value is that string instead -- mlnx's
    # get_leak_severity() does, and on hardware that failed the whole row read
    # and left LIQUID_COOLING_INFO empty, silently, because the daemon treats
    # a failed read as "no sensors".
    class Direction(enum.Enum):
        INTAKE = 'intake'

    drawer = Drawer('D1', [Fan('f1', 50, Direction.INTAKE)])
    api = PlatformApi(Chassis(drawers=[drawer]))
    fan = api.get_fans()[0]
    assert fan.direction == 'intake'
    assert isinstance(fan.direction, str), 'an enum member would not cross'


def test_source_fixes_the_fields_that_say_where_a_row_came_from():
    api = PlatformApi(Chassis(
        drawers=[Drawer('D1', [Fan('df', 30)])],
        psus=[Psu('P1', fans=[Fan('pf', 40)])],
    ))
    by_name = {f.name: f for f in api.get_fans()}
    assert (by_name['df'].kind, by_name['df'].drawer_name) == ('drawer', 'D1')
    assert (by_name['pf'].kind, by_name['pf'].drawer_name) == ('psu', 'N/A')


def test_a_pdb_fan_is_a_row_and_says_which_it_is():
    """psud publishes PDB fans (`psud:942`, which runs over PSUs and PDBs
    alike); thermalctld's FanUpdater walks drawers, modules and PSUs and stops
    (`thermalctld:396-407`).  One row list serves both daemons, so the source
    they disagree about has to be nameable -- and has to come last, or adding it
    would reorder what thermalctld publishes."""
    class WithPdb(Chassis):
        def get_all_pdbs(self):
            return [Psu('PDB-1', fans=[Fan('pdbf', 20)])]

    api = WithPdb(psus=[Psu('P1', fans=[Fan('pf', 40)])])
    assert [(f.name, f.kind, f.parent_name) for f in PlatformApi(api).get_fans()] == [
        ('pf', 'psu', 'P1'),
        ('pdbf', 'pdb', 'PDB-1'),
    ]


# -- actions ---------------------------------------------------------------

def test_an_action_addresses_the_row_by_the_key_the_snapshot_published():
    fan = Fan('f1', 50)
    api = PlatformApi(Chassis(drawers=[Drawer('D1', [fan])]))
    published = api.get_fans()[0].key
    api.set_fan_led(published, 'amber')
    assert fan.led == 'amber'


def test_a_text_column_crosses_as_str_of_what_the_vendor_answered():
    # The Python daemons publish these with str(): accton's PDDF fan answers
    # get_direction() with False when the read fails, and thermalctld writes
    # "False".  The bridge downcasts to str, so a bool failed the whole row.
    drawer = Drawer('D1', [Fan('f1', 50, False), Fan('f2', 50, 'INTAKE'),
                           Fan('f3', 50, None)])
    fans = PlatformApi(Chassis(drawers=[drawer])).get_fans()
    assert [f.direction for f in fans] == ['False', 'INTAKE', None]


@pytest.mark.parametrize('answer, read', [
    (True, True), (False, False), (None, None), (0, False), ('Executed', True),
])
def test_an_action_answers_the_way_python_reads_the_answer(answer, read):
    # A caller reads it as `if not answer:` (chassisd:1405), and a vendor
    # answers with whatever its helper returned -- pddf's ledutil says
    # "Executed".  The bridge extracts a bool strictly.
    class Answering(Fan):
        def set_status_led(self, color):
            return answer

    api = PlatformApi(Chassis(drawers=[Drawer('D1', [Answering('f1', 50)])]))
    assert api.set_fan_led('fan_drawers[0]/fans[0]', 'red') is read


def test_an_unknown_row_name_is_a_key_error():
    api = PlatformApi(Chassis(drawers=[Drawer('D1', [Fan('f1', 50)])]))
    with pytest.raises(KeyError):
        api.set_fan_led('nope', 'red')


def test_a_chassis_level_action_needs_no_row():
    chassis = Chassis()
    PlatformApi(chassis).set_chassis_led('green')
    assert chassis.led == 'green'


def test_the_chassis_led_takes_a_vendor_colour_and_answers_whether_it_took():
    # healthd's colours come from system_health_monitoring_config.json, where
    # vendors write their own; set_status_led's bool comes back to the caller.
    chassis = Chassis()
    assert PlatformApi(chassis).set_chassis_led('amber_blink') is True
    assert chassis.led == 'amber_blink'


def test_an_action_a_platform_does_not_implement_says_so():
    class Bare(Chassis):
        set_status_led = None

    with pytest.raises(NotImplementedError):
        PlatformApi(Bare()).set_chassis_led('green')


# -- escape hatch ----------------------------------------------------------

class Manager(object):
    calls = []

    @classmethod
    def initialize(cls):
        cls.calls.append('initialize')

    @classmethod
    def load(cls, path):
        cls.calls.append('load')

    @classmethod
    def init_thermal_algorithm(cls, chassis):
        cls.calls.append('init_thermal_algorithm')

    @classmethod
    def run_policy(cls, chassis):
        cls.calls.append('run_policy')

    @classmethod
    def get_interval(cls):
        return 60.0

    @classmethod
    def stop(cls):
        cls.calls.append('stop')

    @classmethod
    def deinitialize(cls):
        cls.calls.append('deinitialize')


def test_thermal_manager_lifecycle_takes_no_arguments_across_the_boundary():
    Manager.calls = []

    class WithManager(Chassis):
        def get_thermal_manager(self):
            return Manager

    api = PlatformApi(WithManager())
    api.tm_initialize()
    api.tm_run_policy()
    assert api.tm_get_interval() == 60.0
    api.tm_deinitialize()
    assert Manager.calls == ['initialize', 'load', 'init_thermal_algorithm',
                             'run_policy', 'stop', 'deinitialize']


def test_a_platform_without_a_thermal_manager_is_quiet():
    api = PlatformApi(Chassis())
    api.tm_initialize()
    api.tm_run_policy()
    api.tm_deinitialize()
    assert api.tm_get_interval() is None


def test_a_platform_whose_manager_is_none_starts_quietly():
    class NoManager(Chassis):
        def get_thermal_manager(self):
            return None

    api = PlatformApi(NoManager())
    api.tm_initialize()
    api.tm_run_policy()
    assert api.tm_get_interval() is None


def test_run_policy_without_a_successful_load_does_nothing():
    Manager.calls = []

    class WithManager(Chassis):
        def get_thermal_manager(self):
            return Manager

    PlatformApi(WithManager()).tm_run_policy()
    assert Manager.calls == []


def test_tm_stop_stops_the_manager_and_leaves_it_initialised():
    # thermalctld's signal handler calls stop() alone (thermalctld:1610-1612);
    # deinitialize() comes later, from deinit().
    Manager.calls = []

    class WithManager(Chassis):
        def get_thermal_manager(self):
            return Manager

    api = PlatformApi(WithManager())
    api.tm_initialize()
    api.tm_stop()
    assert Manager.calls[-1] == 'stop'
    api.tm_deinitialize()
    assert Manager.calls[-2:] == ['stop', 'deinitialize']


def test_tm_stop_is_quiet_without_a_manager_or_a_stop():
    class Unstoppable(object):
        @classmethod
        def stop(cls):
            raise NotImplementedError

    class WithUnstoppable(Chassis):
        def get_thermal_manager(self):
            return Unstoppable

    PlatformApi(Chassis()).tm_stop()
    PlatformApi(WithUnstoppable()).tm_stop()


# -- shutdown delivery -------------------------------------------------------
#
# What the pyo3 bridge does around building the vendor's chassis, step by
# step: arm, build, capture, reset the table, disarm.  pytest runs these on the
# main thread, which is where the bridge does it too.

@pytest.fixture
def shutdown_state(monkeypatch):
    from sonic_platform_api import _escape_hatch
    saved = {sig: signal.getsignal(sig) for sig in (signal.SIGTERM, signal.SIGINT)}
    monkeypatch.setattr(_escape_hatch, '_shutdown_handlers', {})
    monkeypatch.setattr(_escape_hatch, '_shutdown_notified', threading.Lock())
    monkeypatch.setattr(_escape_hatch, '_capturing', False)
    monkeypatch.setattr(_escape_hatch, '_deferred_signals', [])
    yield _escape_hatch
    for sig, handler in saved.items():
        signal.signal(sig, handler)


class LikeMlnx(object):
    """mlnx's utils.watch_shutdown_signals() and _handle_shutdown_signal, with
    os.kill() recorded instead of sent."""

    def __init__(self):
        self.event = threading.Event()
        self.killed = []
        self.runs = 0

    def _handle(self, previous, signum, frame):
        self.runs += 1
        self.event.set()
        if callable(previous):
            previous(signum, frame)
        elif previous == signal.SIG_DFL:
            signal.signal(signum, signal.SIG_DFL)
            self.killed.append(signum)

    def watch(self):
        for sig in (signal.SIGTERM, signal.SIGINT):
            signal.signal(sig, functools.partial(self._handle, signal.getsignal(sig)))


def _build(hatch, vendor):
    """The bridge's sequence, with `vendor.watch()` as the chassis build."""
    assert hatch.arm_shutdown_capture()
    vendor.watch()
    hatch.capture_shutdown_handlers()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, signal.SIG_DFL)
    return hatch.disarm_shutdown_capture()


def test_notify_shutdown_runs_the_vendors_handler_once_and_kills_nothing(shutdown_state):
    vendor = LikeMlnx()
    assert _build(shutdown_state, vendor) == []
    assert not vendor.event.is_set()

    api = PlatformApi(Chassis())
    api.notify_shutdown()
    api.notify_shutdown()
    PlatformApi(Chassis()).notify_shutdown()   # any handle: the state is the process's

    assert vendor.event.is_set()
    assert vendor.runs == 1
    assert vendor.killed == []
    # The table is the daemon's again, and nothing of the vendor's is in it.
    assert signal.getsignal(signal.SIGTERM) == signal.SIG_DFL


def test_notify_shutdown_from_another_thread(shutdown_state):
    vendor = LikeMlnx()
    _build(shutdown_state, vendor)
    t = threading.Thread(target=PlatformApi(Chassis()).notify_shutdown)
    t.start()
    t.join()
    assert vendor.event.is_set() and vendor.killed == []


def test_notify_shutdown_without_a_vendor_handler_does_nothing(shutdown_state):
    class Quiet(object):
        def watch(self):
            pass

    assert _build(shutdown_state, Quiet()) == []
    PlatformApi(Chassis()).notify_shutdown()
    assert shutdown_state._shutdown_handlers == {}


def test_a_vendor_handler_that_raises_does_not_stop_the_shutdown(shutdown_state, capsys):
    class Exits(object):
        def watch(self):
            def handler(signum, frame):
                raise SystemExit(1)
            signal.signal(signal.SIGTERM, handler)

    _build(shutdown_state, Exits())
    PlatformApi(Chassis()).notify_shutdown()
    assert 'vendor shutdown handler for SIGTERM failed: SystemExit(1)' in capsys.readouterr().err


def test_the_first_handler_kept_stays(shutdown_state):
    first, second = LikeMlnx(), LikeMlnx()
    _build(shutdown_state, first)
    _build(shutdown_state, second)
    PlatformApi(Chassis()).notify_shutdown()
    assert first.runs == 1 and second.runs == 0


def test_a_signal_sent_while_the_chassis_is_built_is_kept_for_the_daemon(shutdown_state):
    class SignalledDuringBuild(LikeMlnx):
        def watch(self):
            super(SignalledDuringBuild, self).watch()
            signal.raise_signal(signal.SIGTERM)

    vendor = SignalledDuringBuild()
    assert _build(shutdown_state, vendor) == [signal.SIGTERM]
    # The vendor saw it as a Python daemon's would, and chained to the no-op.
    assert vendor.event.is_set() and vendor.killed == []
    assert shutdown_state.disarm_shutdown_capture() == []


def test_the_shutdown_notify_hands_on_is_not_kept_as_a_signal(shutdown_state):
    # Another thread notifies while a bridge is being built: the vendor's chain
    # ends in the no-op, which must not take it for a signal the daemon missed.
    vendor = LikeMlnx()
    assert shutdown_state.arm_shutdown_capture()
    vendor.watch()
    shutdown_state.capture_shutdown_handlers()
    PlatformApi(Chassis()).notify_shutdown()
    assert vendor.event.is_set()
    assert shutdown_state.disarm_shutdown_capture() == []


def test_off_the_main_thread_nothing_is_armed(shutdown_state):
    before = signal.getsignal(signal.SIGTERM)
    armed = []
    t = threading.Thread(target=lambda: armed.append(shutdown_state.arm_shutdown_capture()))
    t.start()
    t.join()
    assert armed == [False]
    assert signal.getsignal(signal.SIGTERM) is before
    assert shutdown_state.disarm_shutdown_capture() == []


# -- chassis and modules ---------------------------------------------------

class RichChassis(Chassis):
    """A chassis that answers the things ChassisInfo asks for."""

    def __init__(self, **kw):
        Chassis.__init__(self, **kw)
        self.inited_led = False

    def get_name(self):
        raise NotImplementedError

    def get_reboot_cause(self):
        return ('Watchdog', 'counted down')

    def get_my_slot(self):
        # Five base-class methods return the exception class instead of
        # raising it.  That is truthy, and a caller that trusted it would
        # publish a slot number of <class NotImplementedError>.
        return NotImplementedError

    def get_supervisor_slot(self):
        return '2'

    def initizalize_system_led(self):
        self.inited_led = True
        return True


class FullModule(Module):
    def __init__(self, name, **kw):
        Module.__init__(self, name, **kw)
        self.rebooted = None
        self.transition = None

    def get_type(self):
        return 'LINE-CARD'

    def get_oper_status(self):
        return 'Online'

    def get_slot(self):
        return 3

    def get_reboot_cause(self):
        return ('Software', 'requested')

    def get_midplane_down_reason(self):
        return ('Power Loss', 'DPU power rail dropped')

    def reboot(self, reboot_type):
        self.rebooted = reboot_type
        return True

    def set_module_state_transition(self, module_name, transition_type):
        self.transition = (module_name, transition_type)
        return True


def test_the_chassis_is_one_row_not_a_list():
    info = PlatformApi(RichChassis()).get_chassis_info()
    assert not isinstance(info, list)
    assert info.name == 'chassis 1'


def test_a_predicate_a_platform_does_not_answer_is_a_no():
    info = PlatformApi(RichChassis()).get_chassis_info()
    assert info.is_modular_chassis is False
    assert info.is_smartswitch is False
    assert info.is_liquid_cooled is False


def test_a_tuple_return_becomes_two_columns():
    info = PlatformApi(RichChassis()).get_chassis_info()
    assert (info.reboot_cause, info.reboot_cause_detail) == ('Watchdog', 'counted down')


def test_returning_the_exception_class_reads_as_absent():
    info = PlatformApi(RichChassis()).get_chassis_info()
    assert info.my_slot is None, 'NotImplementedError is truthy; it is not a slot'


def test_a_slot_reported_as_a_string_is_a_number():
    assert PlatformApi(RichChassis()).get_chassis_info().supervisor_slot == 2


def test_modules_carry_the_strings_the_base_class_defines():
    api = PlatformApi(RichChassis(modules=[FullModule('LC1')], modular=True))
    mod = api.get_modules()[0]
    assert (mod.name, mod.type, mod.oper_status, mod.slot) == \
        ('LC1', 'LINE-CARD', 'Online', 3)
    # The reboot cause is not a column.  `ModuleBase.get_reboot_cause` logs on
    # Mellanox (`module.py:477,482`), and as a column the eagerly built row
    # asked it once per polling cycle -- 358 syslog lines against Python's 20
    # on a SmartSwitch.  It is a method now, asked when a module moves.
    assert not hasattr(mod, 'reboot_cause')
    # And it carries both halves of what the base class answers.  Taking only
    # the cause is bug 14: the detail is what chassisd publishes as the
    # record's `comment`, and dropping it wrote `N/A` on a SmartSwitch where the
    # Python daemon wrote 'Reset due to Power off'.
    rc = api.get_module_reboot_cause('modules[0]')
    assert (rc.cause, rc.detail) == ('Software', 'requested')


def test_a_module_that_cannot_say_why_it_rebooted_says_so():
    """An action is not a column: a platform without the getter gets a
    NotImplementedError the caller can see, not a row with an absent field.

    The distinction matters because chassisd asks this when a module moves,
    and a silent None there would be published as a reboot record with no
    cause -- indistinguishable from a module that rebooted for no reason.
    """
    api = PlatformApi(Chassis(modules=[Module('LC1')]))
    with pytest.raises(NotImplementedError, match='ModuleBase.get_reboot_cause'):
        api.get_module_reboot_cause('modules[0]')


def test_a_module_says_why_its_midplane_went_down():
    """chassisd asks when a DPU's midplane goes down without a planned
    transition, and publishes both halves joined.  One call, both slots."""
    api = PlatformApi(RichChassis(modules=[FullModule('LC1')], modular=True))
    reason = api.get_module_midplane_down_reason('modules[0]')
    assert (reason.reason, reason.detail) == ('Power Loss', 'DPU power rail dropped')
    assert not hasattr(api.get_modules()[0], 'midplane_down_reason')


def test_a_midplane_down_reason_given_as_a_string_is_the_whole_reason():
    """chassisd takes a bare string as the reason itself.  Indexing it the
    way the tuple is indexed would publish its first character."""
    class StringModule(FullModule):
        def get_midplane_down_reason(self):
            return 'Power Loss'
    api = PlatformApi(RichChassis(modules=[StringModule('LC1')], modular=True))
    reason = api.get_module_midplane_down_reason('modules[0]')
    assert (reason.reason, reason.detail) == ('Power Loss', None)


def test_a_module_that_cannot_say_why_its_midplane_went_down_says_so():
    """Like the reboot cause, an action the platform lacks is an error the
    caller sees; chassisd then publishes the reason as 'Unknown'."""
    api = PlatformApi(Chassis(modules=[Module('LC1')]))
    with pytest.raises(NotImplementedError, match='ModuleBase.get_midplane_down_reason'):
        api.get_module_midplane_down_reason('modules[0]')


def test_two_columns_of_one_getter_share_one_call():
    """Bug 15: `reboot_cause` and `reboot_cause_detail` are `at=0` and `at=1`
    of one `get_reboot_cause()`, and each column used to expand its own call.

    The two answers need not agree.  mlnx's `Chassis.get_reboot_cause`
    (chassis.py:1421) returns from whichever sysfs flag matches, and its two
    branches mean different things -- `(cause, '')` from the major one,
    `(HARDWARE_OTHER, cause)` from the minor.  A flag cleared between the two
    calls pastes one slot of each answer into a row that was never produced.

    The chassis here answers differently every time it is asked, so a row
    built from two calls cannot come out consistent; one built from a single
    call can only be one of the pairs.
    """
    answers = [('Watchdog', ''), ('Hardware - Other', 'reset_from_asic')]

    class Flapping(object):
        def __init__(self):
            self.calls = 0

        def get_reboot_cause(self):
            self.calls += 1
            return answers[min(self.calls - 1, len(answers) - 1)]

    chassis = Flapping()
    info = PlatformApi(chassis).get_chassis_info()

    assert chassis.calls == 1, 'the row must ask once, not once per column'
    assert (info.reboot_cause, info.reboot_cause_detail) == answers[0], \
        'both halves must come from the same reading'


def test_a_module_action_reaches_the_module():
    mod = FullModule('LC1')
    PlatformApi(RichChassis(modules=[mod])).reboot_module('modules[0]', 'DPU')
    assert mod.rebooted == 'DPU'


def test_live_transition_read_calls_only_the_addressed_module():
    calls = []

    class Transition(Module):
        def get_module_state_transition(self, module_name):
            calls.append(module_name)
            return module_name == 'DPU2'

    modules = [Transition('DPU%d' % index) for index in range(4)]
    api = PlatformApi(Chassis(modules=modules))
    assert api.get_module_state_transition('modules[2]') is True
    assert calls == ['DPU2']
    assert api.get_module_state_transition('modules[0]') is False
    assert calls == ['DPU2', 'DPU0']


@pytest.mark.parametrize('value', [None, False, True])
def test_live_transition_read_preserves_optional_bool(value):
    class Transition(Module):
        def get_module_state_transition(self, module_name):
            assert module_name == 'DPU0'
            return value

    api = PlatformApi(Chassis(modules=[Transition('DPU0')]))
    assert api.get_module_state_transition('modules[0]') is value


@pytest.mark.parametrize('unsupported', [False, True])
@pytest.mark.parametrize('method,args', [
    ('get_module_state_transition', ()),
    ('set_module_state_transition', ('recovery',)),
    ('clear_module_state_transition', ()),
])
def test_named_module_actions_do_not_call_vendor_with_unavailable_name(unsupported, method, args):
    class Nameless(Module):
        def get_name(self):
            if unsupported:
                raise NotImplementedError
            return None

        def get_module_state_transition(self, *args):
            pytest.fail('must not read a transition without its module name')

        def set_module_state_transition(self, *args):
            pytest.fail('must not set a transition without its module name')

        def clear_module_state_transition(self, *args):
            pytest.fail('must not clear a transition without its module name')

    api = PlatformApi(Chassis(modules=[Nameless('DPU0')]))
    assert getattr(api, method)('modules[0]', *args) is None


def test_pass_key_hands_the_module_its_own_name():
    # The action takes the key; the base class takes the module's name.
    mod = FullModule('LC1')
    PlatformApi(RichChassis(modules=[mod])).set_module_state_transition('modules[0]', 'recovery')
    assert mod.transition == ('LC1', 'recovery')


def test_the_base_class_typo_stays_in_the_base_class():
    chassis = RichChassis()
    PlatformApi(chassis).initialize_system_led()
    assert chassis.inited_led


# -- components and sensors ------------------------------------------------

class Component(object):
    def __init__(self, name, version=None):
        self._name, self._version = name, version
        self.installed = None

    def get_name(self):
        return self._name

    def get_firmware_version(self):
        return self._version

    def get_available_firmware_version(self, image_path):
        return 'from ' + image_path

    def install_firmware(self, image_path):
        self.installed = image_path
        return True


class Sensor(object):
    def __init__(self, name, value=None, unit=None):
        self._name, self._value, self._unit = name, value, unit
        self.high = None

    def get_name(self):
        return self._name

    def get_value(self):
        return self._value

    def get_unit(self):
        return self._unit

    def set_high_threshold(self, value):
        self.high = value
        return True


class SensorChassis(Chassis):
    def __init__(self, voltage=(), current=(), components=(), **kw):
        Chassis.__init__(self, **kw)
        self._v, self._c, self._comp = list(voltage), list(current), list(components)

    def get_all_voltage_sensors(self):
        return self._v

    def get_all_current_sensors(self):
        return self._c

    def get_all_components(self):
        return self._comp


def test_components_come_from_the_chassis_and_from_modules():
    mod = Module('LC1')
    mod.get_all_components = lambda: [Component('LC1-CPLD')]
    api = PlatformApi(SensorChassis(components=[Component('BIOS', '1.2')],
                                    modules=[mod], modular=True))
    rows = api.get_components()
    assert [(r.name, r.parent_name) for r in rows] == \
        [('BIOS', 'chassis 1'), ('LC1-CPLD', 'LC1')]
    assert rows[0].firmware_version == '1.2'


def test_a_firmware_query_takes_an_argument_and_is_not_a_column():
    api = PlatformApi(SensorChassis(components=[Component('BIOS')]))
    assert api.get_available_firmware_version('components[0]', '/tmp/fw.bin') == 'from /tmp/fw.bin'


def test_a_component_action_reaches_the_component():
    comp = Component('BIOS')
    PlatformApi(SensorChassis(components=[comp])).install_firmware('components[0]', '/tmp/fw.bin')
    assert comp.installed == '/tmp/fw.bin'


def test_voltage_then_current_in_the_order_the_daemon_publishes():
    api = PlatformApi(SensorChassis(
        voltage=[Sensor('v1', 3300, 'mV')],
        current=[Sensor('c1', 1200, 'mA')],
    ))
    rows = api.get_sensors()
    assert [(r.name, r.kind, r.unit) for r in rows] == \
        [('v1', 'voltage', 'mV'), ('c1', 'current', 'mA')]


def test_a_platform_with_no_sensors_yaml_is_the_common_case():
    # The provider swallows a missing file; the row list is just the chassis'.
    api = PlatformApi(SensorChassis(voltage=[Sensor('v1', 1.0)]))
    assert len(api.get_sensors()) == 1


def test_a_sensor_threshold_is_set_on_the_sensor_the_snapshot_keyed():
    sensor = Sensor('v1', 3300)
    api = PlatformApi(SensorChassis(voltage=[sensor]))
    api.set_sensor_high_threshold(api.get_sensors()[0].key, 3600)
    assert sensor.high == 3600


# -- liquid cooling and watchdog -------------------------------------------

class Profile(object):
    def __init__(self, type_, secs):
        self._type, self._secs = type_, secs

    def get_type(self):
        return self._type

    def get_leak_max_minor_duration_sec(self):
        return self._secs


class LeakSensor(object):
    def __init__(self, name=None, leak=False, ok=True, severity=None, profile=None):
        self._name, self._leak, self._ok = name, leak, ok
        self._severity, self._profile = severity, profile

    def get_name(self):
        if self._name is None:
            raise NotImplementedError
        return self._name

    def is_leak(self):
        return self._leak

    def is_leak_sensor_ok(self):
        return self._ok

    def get_leak_severity(self):
        return self._severity

    def get_leak_profile(self):
        if self._profile is None:
            raise NotImplementedError
        return self._profile


class LiquidCooling(object):
    def __init__(self, sensors=(), profiles=()):
        self._sensors, self._profiles = list(sensors), list(profiles)

    def get_all_leak_sensors(self):
        return self._sensors

    def get_all_profiles(self):
        return self._profiles


class Watchdog(object):
    def __init__(self, armed=False, remaining=-1):
        self._armed, self._remaining = armed, remaining
        self.armed_for = None

    def is_armed(self):
        return self._armed

    def get_remaining_time(self):
        return self._remaining

    def arm(self, seconds):
        self.armed_for = seconds
        return seconds


class CooledChassis(Chassis):
    def __init__(self, liquid=None, watchdog=None, **kw):
        Chassis.__init__(self, **kw)
        self._liquid, self._watchdog = liquid, watchdog

    def get_liquid_cooling(self):
        if self._liquid is None:
            raise NotImplementedError
        return self._liquid

    def get_watchdog(self):
        if self._watchdog is None:
            raise NotImplementedError
        return self._watchdog


def test_a_singular_hop_is_not_iterated():
    # get_liquid_cooling() answers one object; iterating it would be a
    # TypeError, and the traversal has to reach through it instead.
    lc = LiquidCooling(sensors=[LeakSensor('leak-a')])
    rows = PlatformApi(CooledChassis(liquid=lc)).get_leak_sensors()
    assert [r.name for r in rows] == ['leak-a']


def test_a_platform_without_liquid_cooling_has_no_leak_rows():
    assert PlatformApi(CooledChassis()).get_leak_sensors() == []
    assert PlatformApi(CooledChassis()).get_leak_profiles() == []


def test_a_nameless_leak_sensor_gets_the_daemons_own_fallback():
    lc = LiquidCooling(sensors=[LeakSensor(None)])
    assert PlatformApi(CooledChassis(liquid=lc)).get_leak_sensors()[0].name == 'leakage1'


def test_a_two_hop_field_reaches_through_the_profile():
    profile = Profile('rack', 30)
    lc = LiquidCooling(sensors=[LeakSensor('leak-a', leak=True, severity='MINOR', profile=profile)])
    row = PlatformApi(CooledChassis(liquid=lc)).get_leak_sensors()[0]
    assert (row.profile_type, row.profile_max_minor_duration_sec) == ('rack', 30)


def test_a_sensor_with_no_profile_leaves_the_profile_columns_absent():
    lc = LiquidCooling(sensors=[LeakSensor('leak-a', leak=True, severity='MINOR')])
    row = PlatformApi(CooledChassis(liquid=lc)).get_leak_sensors()[0]
    assert row.profile_type is None
    assert row.profile_max_minor_duration_sec is None


def test_profiles_are_their_own_row():
    lc = LiquidCooling(profiles=[Profile('rack', 30), Profile('row', 0)])
    rows = PlatformApi(CooledChassis(liquid=lc)).get_leak_profiles()
    assert [(r.type, r.max_minor_duration_sec) for r in rows] == [('rack', 30), ('row', 0)]


def test_a_singular_leaf_yields_at_most_one_row():
    assert PlatformApi(CooledChassis()).get_watchdogs() == []
    rows = PlatformApi(CooledChassis(watchdog=Watchdog(True, 42))).get_watchdogs()
    assert len(rows) == 1
    assert (rows[0].is_armed, rows[0].remaining_time) == (True, 42)


def test_a_chained_action_reaches_through_the_chassis():
    wd = Watchdog()
    assert PlatformApi(CooledChassis(watchdog=wd)).arm_watchdog(60) == 60
    assert wd.armed_for == 60


# -- change events ---------------------------------------------------------

class EventChassis(Chassis):
    def __init__(self, answer, **kw):
        Chassis.__init__(self, **kw)
        self._answer = answer
        self.timeout = None

    def get_change_event(self, timeout=0):
        self.timeout = timeout
        if self._answer is None:
            raise NotImplementedError
        return self._answer


def test_a_two_level_mapping_becomes_rows():
    api = PlatformApi(EventChassis((True, {'fan': {'0': '0', '2': '1'},
                                           'sfp': {'11': '0'}})))
    batch = api.get_change_event(1000)
    assert batch.ok is True
    assert sorted((e.device_type, e.device_id, e.status) for e in batch.events) == \
        [('fan', '0', '0'), ('fan', '2', '1'), ('sfp', '11', '0')]


def test_the_documented_statuses_are_named_and_the_rest_pass_through():
    api = PlatformApi(EventChassis((True, {'sfp': {'1': '2', '2': '9'}})))
    by_id = {e.device_id: e for e in api.get_change_event(0).events}
    assert (by_id['1'].status, by_id['1'].kind) == ('2', 'i2c_stuck')
    # A vendor is not limited to the seven; the raw value survives.
    assert (by_id['2'].status, by_id['2'].kind) == ('9', None)


def test_ok_false_is_data_not_an_error():
    # A platform reports a system-level event this way; raising here would
    # delete the path xcvrd:301-323 depends on.
    # xcvrd:68-72: EVENT_ON_ALL_SFP is the device id '-1' inside the 'sfp'
    # mapping, and the status is the system event.
    api = PlatformApi(EventChassis((False, {'sfp': {'-1': 'system_not_ready'}})))
    batch = api.get_change_event(0)
    assert batch.ok is False
    assert [(e.device_type, e.device_id, e.status) for e in batch.events] == \
        [('sfp', '-1', 'system_not_ready')]
    assert batch.events[0].kind is None, 'a system event is not one of the seven'


def test_a_malformed_inner_value_does_not_take_the_others_with_it():
    api = PlatformApi(EventChassis((True, {'sfp': 'nonsense', 'fan': {'0': '1'}})))
    batch = api.get_change_event(0)
    assert [(e.device_type, e.device_id) for e in batch.events] == [('fan', '0')]


def test_a_quiet_timeout_is_ok_with_no_events():
    batch = PlatformApi(EventChassis((True, {}))).get_change_event(500)
    assert (batch.ok, batch.events) == (True, [])


def test_the_timeout_reaches_the_platform():
    chassis = EventChassis((True, {}))
    PlatformApi(chassis).get_change_event(250)
    assert chassis.timeout == 250


def test_a_platform_without_change_events_says_so():
    with pytest.raises(NotImplementedError):
        PlatformApi(EventChassis(None)).get_change_event(0)


def test_an_answer_that_is_not_a_pair_is_not_a_crash_in_a_polling_loop():
    with pytest.raises(NotImplementedError):
        PlatformApi(EventChassis('nonsense')).get_change_event(0)


# -- eeprom, asics, bmc ----------------------------------------------------

class Bmc(object):
    def __init__(self, eeprom=None, version=None):
        self._eeprom, self._version = eeprom, version
        self.closed = None

    def get_name(self):
        return 'BMC'

    def get_version(self):
        return self._version

    def get_eeprom(self):
        return self._eeprom if self._eeprom is not None else {}

    def open_session(self):
        return (0, ('ok', ('sess-1', 'tok-1')))

    def close_session(self, session_id):
        self.closed = session_id
        return (0, 'closed')

    def reset_root_password(self):
        return (7, 'denied')

    def trigger_bmc_debug_log_dump(self):
        return (0, ('task-9', None))


class AsicModule(Module):
    def __init__(self, name, asics):
        Module.__init__(self, name)
        self._asics = asics

    def get_all_asics(self):
        return self._asics


class BigChassis(Chassis):
    def __init__(self, eeprom=None, bmc=None, **kw):
        Chassis.__init__(self, **kw)
        self._eeprom, self._bmc = eeprom, bmc

    def get_system_eeprom_info(self):
        if self._eeprom is None:
            raise NotImplementedError
        return self._eeprom

    def get_bmc(self):
        if self._bmc is None:
            raise NotImplementedError
        return self._bmc


def test_a_mapping_becomes_one_row_per_entry():
    api = PlatformApi(BigChassis(eeprom={'0x21': 'MSN4700', '0x23': 'MT2035'}))
    rows = api.get_eeprom()
    assert [(r.source, r.code, r.value) for r in rows] == \
        [('chassis', '0x21', 'MSN4700'), ('chassis', '0x23', 'MT2035')]


def test_mapping_rows_come_from_chassis_and_bmc_alike():
    api = PlatformApi(BigChassis(eeprom={'0x21': 'X'},
                                 bmc=Bmc(eeprom={'Model': 'BF3'})))
    assert [(r.source, r.code) for r in api.get_eeprom()] == \
        [('chassis', '0x21'), ('bmc', 'Model')]


def test_a_platform_with_no_system_eeprom_is_not_an_error():
    assert PlatformApi(BigChassis()).get_eeprom() == []


def test_asics_are_tuples_and_a_short_one_loses_only_its_address():
    mod = AsicModule('LC1', [('4', '0000:05:00.0'), ('5',)])
    rows = PlatformApi(BigChassis(modules=[mod])).get_asics()
    assert [(r.parent_name, r.asic_id, r.pci_address) for r in rows] == \
        [('LC1', '4', '0000:05:00.0'), ('LC1', '5', None)]


def test_the_bmc_is_a_list_of_at_most_one():
    assert PlatformApi(BigChassis()).get_bmcs() == []
    rows = PlatformApi(BigChassis(bmc=Bmc(version='1.4'))).get_bmcs()
    assert len(rows) == 1 and rows[0].version == '1.4'


def test_a_bmc_command_carries_its_code_rather_than_raising():
    # config/bmc.py prints the message on a non-zero code and carries on.
    res = PlatformApi(BigChassis(bmc=Bmc())).bmc_reset_root_password()
    assert (res.code, res.message) == (7, 'denied')


def test_open_session_unpacks_two_levels_of_tuple():
    res = PlatformApi(BigChassis(bmc=Bmc())).bmc_open_session()
    assert (res.code, res.session_id, res.token) == (0, 'sess-1', 'tok-1')


def test_a_debug_dump_puts_the_task_id_where_the_message_usually_is():
    res = PlatformApi(BigChassis(bmc=Bmc())).bmc_trigger_debug_log_dump()
    assert (res.code, res.task_id, res.message) == (0, 'task-9', None)


def test_a_bmc_command_reaches_the_bmc():
    bmc = Bmc()
    PlatformApi(BigChassis(bmc=bmc)).bmc_close_session('sess-1')
    assert bmc.closed == 'sess-1'


def test_a_platform_without_a_bmc_says_so():
    with pytest.raises(NotImplementedError):
        PlatformApi(BigChassis()).bmc_open_session()


# -- every action, against a device that records what it was asked ---------
#
# The generated action bodies are five lines each and they all look alike, so
# a spot check of two of them proves nothing about the other twenty.  What can
# go wrong is the declaration, not the template: a `Calls()` naming a method
# the device does not have, or an `On()` pointing at the wrong row -- which is
# how `set_psu_master_led` came to reach for a PsuBase classmethod on the
# chassis, where no platform has it.

class Recorder(object):
    """A device that answers any of the methods it is told to, recording each."""

    def __init__(self, name, answers=()):
        self._name = name
        self.calls = []
        for method in answers:
            setattr(self, method, self._record(method))

    def _record(self, method):
        def call(*args):
            self.calls.append((method, args))
            return True
        return call

    def get_name(self):
        return self._name

    def get_presence(self):
        return True


class RecordingChassis(object):
    """A chassis holding one device of each kind, each a Recorder."""

    def __init__(self, methods):
        self.chassis = Recorder('chassis 1', methods)
        self.fan = Recorder('fan 1', methods)
        self.drawer = Recorder('D1', methods)
        self.psu = Recorder('P1', methods)
        self.module = Recorder('M1', methods)
        self.component = Recorder('C1', methods)
        self.sensor = Recorder('v1', methods)
        self.watchdog = Recorder('wd', methods)
        self.sed = Recorder('sed', methods)

    # the chassis' own surface
    def __getattr__(self, attr):
        return getattr(self.__dict__['chassis'], attr)

    def get_all_fan_drawers(self):
        self.drawer.get_all_fans = lambda: [self.fan]
        return [self.drawer]

    def get_all_psus(self):
        self.psu.get_all_fans = lambda: []
        self.psu.get_all_thermals = lambda: []
        return [self.psu]

    def get_all_pdbs(self):
        raise NotImplementedError

    def get_all_modules(self):
        for empty in ('get_all_fans', 'get_all_thermals', 'get_all_psus',
                      'get_all_components', 'get_all_voltage_sensors',
                      'get_all_current_sensors'):
            setattr(self.module, empty, lambda: [])
        self.module.get_system_eeprom_info = lambda: {}
        return [self.module]

    def get_all_thermals(self):
        return []

    def get_all_components(self):
        return [self.component]

    def get_all_voltage_sensors(self):
        return [self.sensor]

    def get_all_current_sensors(self):
        return []

    def is_modular_chassis(self):
        return True

    def get_watchdog(self):
        return self.watchdog

    def get_sed_mgmt(self):
        return self.sed

    def get_liquid_cooling(self):
        raise NotImplementedError

    def get_bmc(self):
        raise NotImplementedError

    def get_system_eeprom_info(self):
        raise NotImplementedError


# (facade method, args, which device should have been asked, base-class method)
ACTIONS = [
    ('set_fan_led', ('fan_drawers[0]/fans[0]', 'amber'), 'fan', 'set_status_led'),
    ('set_fan_speed', ('fan_drawers[0]/fans[0]', 30), 'fan', 'set_speed'),
    ('set_fan_drawer_led', ('fan_drawers[0]', 'green'), 'drawer', 'set_status_led'),
    ('set_psu_led', ('psus[0]', 'red'), 'psu', 'set_status_led'),
    ('get_psu_master_led', ('psus[0]',), 'psu', 'get_status_master_led'),
    ('set_psu_master_led', ('psus[0]', 'green'), 'psu', 'set_status_master_led'),
    ('set_sensor_high_threshold', ('voltage_sensors[0]', 10), 'sensor', 'set_high_threshold'),
    ('set_sensor_low_threshold', ('voltage_sensors[0]', 1), 'sensor', 'set_low_threshold'),
    ('install_firmware', ('components[0]', '/i'), 'component', 'install_firmware'),
    ('update_firmware', ('components[0]', '/i'), 'component', 'update_firmware'),
    ('auto_update_firmware', ('components[0]', '/i', 'cold'), 'component', 'auto_update_firmware'),
    ('get_available_firmware_version', ('components[0]', '/i'), 'component',
     'get_available_firmware_version'),
    ('get_firmware_update_notification', ('components[0]', '/i'), 'component',
     'get_firmware_update_notification'),
    ('reboot_module', ('modules[0]', 'DPU'), 'module', 'reboot'),
    ('set_module_admin_state', ('modules[0]', True), 'module', 'set_admin_state'),
    ('set_module_admin_state_gracefully', ('modules[0]', True), 'module',
     'set_admin_state_gracefully'),
    ('power_cycle_module', ('modules[0]',), 'module', 'do_power_cycle'),
    ('module_pre_shutdown', ('modules[0]',), 'module', 'module_pre_shutdown'),
    ('module_post_startup', ('modules[0]',), 'module', 'module_post_startup'),
    ('set_module_state_transition', ('modules[0]', 'rec'), 'module',
     'set_module_state_transition'),
    ('clear_module_state_transition', ('modules[0]',), 'module',
     'clear_module_state_transition'),
    ('clear_module_gnoi_halt', ('modules[0]',), 'module',
     'clear_module_gnoi_halt_in_progress'),
    ('set_chassis_led', ('green',), 'chassis', 'set_status_led'),
    ('initialize_system_led', (), 'chassis', 'initizalize_system_led'),
    ('init_midplane_switch', (), 'chassis', 'init_midplane_switch'),
    ('arm_watchdog', (60,), 'watchdog', 'arm'),
    ('disarm_watchdog', (), 'watchdog', 'disarm'),
    ('change_sed_password', ('pw',), 'sed', 'change_sed_password'),
    ('reset_sed_password', (), 'sed', 'reset_sed_password'),
]


@pytest.mark.parametrize('method,args,device,expected', ACTIONS,
                         ids=[a[0] for a in ACTIONS])
def test_an_action_asks_the_right_device_for_the_right_method(
        method, args, device, expected):
    chassis = RecordingChassis([expected])
    getattr(PlatformApi(chassis), method)(*args)
    recorded = [name for name, _a in getattr(chassis, device).calls]
    assert recorded == [expected], (
        '%s should have called %s.%s' % (method, device, expected))


@pytest.mark.parametrize('method,args,device,expected', ACTIONS,
                         ids=[a[0] for a in ACTIONS])
def test_an_action_a_platform_does_not_implement_names_what_is_missing(
        method, args, device, expected):
    # The device answers nothing, so every action must report which base-class
    # method it wanted -- not AttributeError from somewhere deeper.
    chassis = RecordingChassis([])
    with pytest.raises(NotImplementedError) as caught:
        getattr(PlatformApi(chassis), method)(*args)
    assert expected in str(caught.value)


@pytest.mark.parametrize('method,args,device,expected', ACTIONS,
                         ids=[a[0] for a in ACTIONS])
def test_an_action_passes_its_arguments_through(method, args, device, expected):
    chassis = RecordingChassis([expected])
    getattr(PlatformApi(chassis), method)(*args)
    passed = getattr(chassis, device).calls[0][1]
    # With On(), the first argument is the row's key and is consumed by the
    # lookup -- and where the declaration says pass_key, which only
    # set_module_state_transition and clear_module_state_transition do, the
    # base class gets the module's own name in its place.
    if method.endswith('module_state_transition'):
        assert passed == ('M1',) + args[1:]
    elif device in ('chassis', 'watchdog', 'sed'):
        assert passed == args
    else:
        assert passed == args[1:]


# -- the generated row classes --------------------------------------------
#
# Seventeen row types, each with the same three generated dunders.  Driven off
# whatever the module declares rather than a list written here, so a row added
# to the stub is covered the moment it is generated.

import inspect

from sonic_platform_api import facade as facade_module

ROW_CLASSES = [
    obj for _name, obj in inspect.getmembers(facade_module, inspect.isclass)
    if hasattr(obj, '__slots__') and obj.__module__ == facade_module.__name__
]


def test_the_module_declares_the_rows_the_stub_does():
    assert len(ROW_CLASSES) >= 17, 'rows went missing from the generated module'


@pytest.mark.parametrize('row_cls', ROW_CLASSES, ids=lambda c: c.__name__)
def test_a_row_defaults_every_column_to_absent(row_cls):
    row = row_cls()
    assert all(getattr(row, key) is None for key in row.__slots__)


@pytest.mark.parametrize('row_cls', ROW_CLASSES, ids=lambda c: c.__name__)
def test_a_row_is_equal_to_one_built_the_same_way(row_cls):
    values = {key: 'v-%s' % key for key in row_cls.__slots__}
    assert row_cls(**values) == row_cls(**values)
    if row_cls.__slots__:
        other = dict(values)
        other[row_cls.__slots__[0]] = 'different'
        assert row_cls(**values) != row_cls(**other)


@pytest.mark.parametrize('row_cls', ROW_CLASSES, ids=lambda c: c.__name__)
def test_a_row_is_not_equal_to_something_that_is_not_a_row(row_cls):
    assert row_cls().__eq__(object()) is NotImplemented


@pytest.mark.parametrize('row_cls', ROW_CLASSES, ids=lambda c: c.__name__)
def test_a_row_repr_names_its_class_and_every_column(row_cls):
    text = repr(row_cls())
    assert text.startswith(row_cls.__name__ + '(')
    assert all(key in text for key in row_cls.__slots__)


@pytest.mark.parametrize('row_cls', ROW_CLASSES, ids=lambda c: c.__name__)
def test_a_row_refuses_a_column_it_does_not_have(row_cls):
    # A generated builder that drifted from the stub would pass a field this
    # row has never heard of; silently dropping it is how that goes unnoticed.
    with pytest.raises(TypeError) as caught:
        row_cls(no_such_column=1)
    assert 'no_such_column' in str(caught.value)


# -- the helpers the generated code is made of -----------------------------

def test_call_treats_absent_raising_and_none_alike():
    assert facade_module._call(None) is None
    assert facade_module._call(lambda: None) is None
    assert facade_module._call(_raiser(NotImplementedError)) is None
    # Five base-class methods return the exception class instead of raising.
    assert facade_module._call(lambda: NotImplementedError) is None
    assert facade_module._call(lambda: 0) == 0, 'a falsy answer is still an answer'
    assert facade_module._call(lambda: None, 'fallback') == 'fallback'


def _raiser(exc):
    def f():
        raise exc
    return f


def test_scalar_coerces_from_the_declared_types_only():
    scalar = facade_module._scalar
    assert scalar(1.5, (), ()) == 1.5
    assert scalar('12', ('N/A',), ('int', 'str')) == 12
    assert isinstance(scalar('12', ('N/A',), ('int', 'str')), int)
    # A whole number keeps every digit; a float would round it.
    assert scalar('9007199254740993', ('N/A',), ('int', 'str')) == 9007199254740993
    assert scalar('45.7', ('N/A',), ('int', 'str')) == 45.7
    assert scalar('45.7', ('N/A',), ('int',)) is None
    assert scalar('1.5', ('N/A',), ('str',)) == 1.5
    assert scalar('nonsense', (), ('str',)) is None
    assert scalar(object(), (), ('int',)) is None
    assert scalar(None, (), ()) is None
    # A bool where a number is declared is bad data, not 0 or 1.
    assert scalar(True, (), ()) is None
    # Nothing to coerce from: the value is dropped rather than guessed at.
    assert scalar('12', (), ()) is None


def test_at_reads_one_slot_and_survives_a_short_answer():
    at = facade_module._at
    assert at(('a', 'b'), 1) == 'b'
    assert at(('a',), 1) is None
    assert at(None, 0) is None
    assert at(42, 0) is None, 'an unindexable answer is absent, not a crash'


def test_pairs_and_one_and_iter_answer_emptily():
    assert list(facade_module._pairs(None)) == []
    assert list(facade_module._pairs('not a mapping')) == []
    assert list(facade_module._pairs({'a': 1})) == [('a', 1)]
    assert facade_module._one(None) == ()
    assert facade_module._one('x') == ('x',)
    assert facade_module._iter(None) == ()
    assert facade_module._iter([1]) == [1]


def test_fmt_prefers_what_the_platform_said():
    fmt = facade_module._fmt
    assert fmt('real name', '{parent} thing {i}', 'P', 0) == 'real name'
    assert fmt(None, '{parent} thing {i}', 'P', 0) == 'P thing 1'
    assert fmt(7, 'x', 'P', 0) == '7', 'a non-string name is still a name'


def test_omitted_is_readable_at_runtime():
    # It is in the module so that "why is there no get_num_psus" has an answer
    # where somebody is already looking.
    assert any(path == 'ChassisBase.get_num_psus'
               for path, _reason in facade_module.OMITTED)
    assert all(reason for _path, reason in facade_module.OMITTED)


def test_deferred_is_readable_at_runtime_and_names_its_phase():
    assert any(path == 'SfpBase.get_power_override'
               for path, _reason in facade_module.DEFERRED)
    assert all('phase' in reason for _path, reason in facade_module.DEFERRED)
    assert not {p for p, _r in facade_module.DEFERRED} & {p for p, _r in facade_module.OMITTED}


# -- the hand-written half, against answers that are the wrong shape -------
#
# Everything here is an escape hatch precisely because the answer's shape is
# not something a declaration can pin down. That makes a platform answering
# something unexpected the normal failure, not the exotic one.

class OddBmc(object):
    def __init__(self, **answers):
        self._answers = answers

    def __getattr__(self, attr):
        if attr not in self._answers:
            raise AttributeError(attr)
        return lambda *args: self._answers[attr]


class OddChassis(Chassis):
    def __init__(self, bmc=None, **kw):
        Chassis.__init__(self, **kw)
        self._bmc = bmc

    def get_bmc(self):
        if self._bmc is None:
            raise NotImplementedError
        return self._bmc


def test_a_bmc_command_that_did_not_answer_a_pair_says_so():
    api = PlatformApi(OddChassis(bmc=OddBmc(reset_root_password='not a pair')))
    with pytest.raises(NotImplementedError) as caught:
        api.bmc_reset_root_password()
    assert 'reset_root_password' in str(caught.value)


def test_a_bmc_that_lacks_the_command_says_which_one():
    api = PlatformApi(OddChassis(bmc=OddBmc()))
    with pytest.raises(NotImplementedError) as caught:
        api.bmc_close_session('s')
    assert 'close_session' in str(caught.value)


def test_open_session_without_credentials_still_carries_the_code():
    # config/bmc.py:41 checks for exactly this before reading them.
    api = PlatformApi(OddChassis(bmc=OddBmc(open_session=(4, ('denied', None)))))
    res = api.bmc_open_session()
    assert (res.code, res.message, res.session_id, res.token) == (4, 'denied', None, None)


def test_open_session_whose_payload_is_not_a_pair_degrades_to_a_message():
    api = PlatformApi(OddChassis(bmc=OddBmc(open_session=(1, 'flat message'))))
    res = api.bmc_open_session()
    assert (res.code, res.message, res.session_id) == (1, 'flat message', None)


def test_open_session_with_short_credentials_keeps_neither_half():
    api = PlatformApi(OddChassis(bmc=OddBmc(open_session=(0, ('ok', ('only-one',))))))
    res = api.bmc_open_session()
    assert (res.session_id, res.token) == (None, None)


def test_a_debug_dump_whose_payload_is_flat_degrades_to_a_message():
    api = PlatformApi(OddChassis(
        bmc=OddBmc(trigger_bmc_debug_log_dump=(2, 'busy'))))
    res = api.bmc_trigger_debug_log_dump()
    assert (res.code, res.task_id, res.message) == (2, None, 'busy')


def test_update_firmware_drops_the_component_list_it_does_not_declare():
    api = PlatformApi(OddChassis(
        bmc=OddBmc(update_firmware=(0, ('done', ['bmc', 'cpld'])))))
    assert PlatformApi(OddChassis(bmc=OddBmc(
        update_firmware=(0, ('done', ['bmc']))))).bmc_update_firmware('/i').message == 'done'
    assert api.bmc_update_firmware('/i').code == 0


def test_bmc_reset_passes_the_graceful_flag():
    api = PlatformApi(OddChassis(bmc=OddBmc(request_bmc_reset=(0, 'ok'))))
    assert api.bmc_reset(True).code == 0


def test_get_debug_log_dump_is_an_ordinary_pair():
    api = PlatformApi(OddChassis(bmc=OddBmc(get_bmc_debug_log_dump=(0, '/tmp/d'))))
    assert api.bmc_get_debug_log_dump('t', 'f', '/tmp').message == '/tmp/d'


def test_asics_on_a_platform_with_no_modules_is_empty():
    assert PlatformApi(Chassis()).get_asics() == []


def test_an_asic_entry_that_is_not_indexable_is_skipped():
    mod = Module('LC1')
    mod.get_all_asics = lambda: [42, ('4', '0000:05:00.0')]
    rows = PlatformApi(Chassis(modules=[mod])).get_asics()
    assert [(r.asic_id, r.pci_address) for r in rows] == [('4', '0000:05:00.0')]


def test_a_module_with_no_name_still_parents_its_asics():
    mod = Module('LC1')
    mod.get_name = lambda: None
    mod.get_all_asics = lambda: [('4', 'addr')]
    assert PlatformApi(Chassis(modules=[mod])).get_asics()[0].parent_name == 'Module 1'


def test_the_sensors_yaml_provider_is_quiet_when_there_is_no_file():
    from sonic_platform_api import _escape_hatch
    hatch = _escape_hatch.EscapeHatches(Chassis())
    assert hatch.voltage_sensors_from_yaml() == []
    assert hatch.current_sensors_from_yaml() == []
    # Read once: the second call must not go back to the filesystem.
    assert hatch._sensors_yaml() == {}


def test_the_sensors_yaml_is_read_once_from_the_platform_directory(tmp_path):
    pytest.importorskip('yaml')
    yml = tmp_path / 'sensors.yaml'
    yml.write_text('voltage_sensors:\n- {name: yaml-v, sensor: /sys/x}\n')
    hatch = _hatch()
    with platform_dir(str(tmp_path)):
        assert hatch._sensors_yaml() == {
            'voltage_sensors': [{'name': 'yaml-v', 'sensor': '/sys/x'}]}
        yml.write_text('current_sensors: []\n')
        assert 'voltage_sensors' in hatch._sensors_yaml()


def test_an_empty_sensors_yaml_is_a_platform_with_no_yaml_sensors(tmp_path):
    pytest.importorskip('yaml')
    (tmp_path / 'sensors.yaml').write_text('')
    with platform_dir(str(tmp_path)):
        assert _hatch().voltage_sensors_from_yaml() == []


@pytest.mark.parametrize('root', ['- unexpected-list-root\n', 'voltage_sensors\n', '42\n'])
def test_a_sensors_yaml_whose_root_is_not_a_mapping_costs_only_its_own_sensors(tmp_path, root):
    # sensormond:512-526 finds no key in a list or a scalar, or raises into
    # its `except`; either way the chassis' own sensors are still collected.
    pytest.importorskip('yaml')
    (tmp_path / 'sensors.yaml').write_text(root)
    api = PlatformApi(SensorChassis(voltage=[Sensor('sys-v', 12000, 'mV')]))
    with platform_dir(str(tmp_path)):
        assert [(r.name, r.kind) for r in api.get_sensors()] == [('sys-v', 'voltage')]


def test_a_sensors_yaml_entry_the_factory_cannot_build_is_no_sensors():
    """`SensorFs.factory` indexes each entry as a mapping; a malformed file
    must cost the file's sensors, not the chassis' own."""
    hatch = _hatch()
    hatch._sensors_data = {'voltage_sensors': 'not a list of sensors'}
    assert hatch.voltage_sensors_from_yaml() == []


# -- pcie ------------------------------------------------------------------
#
# pcied is the one daemon that does not reach the platform through the chassis,
# so its two hatches are the only ones a chassis fixture cannot drive.


class FakePcie(object):
    """What `PcieUtil.get_pcie_check()` and `get_pcie_aer_stats()` answer."""

    def __init__(self, check=(), aer=None):
        self._check, self._aer = list(check), aer or {}

    def get_pcie_check(self):
        return self._check

    def get_pcie_aer_stats(self, bus, dev, func):
        return self._aer


def _hatch_with_pcie(pcie):
    from sonic_platform_api import _escape_hatch
    hatch = _escape_hatch.EscapeHatches(Chassis())
    hatch._pcie, hatch._pcie_tried = pcie, True
    return hatch


def test_pcie_rows_carry_the_yamls_hex_numbers_as_numbers():
    """The daemon's STATE_DB key is `%02x:%02x.%d` of these, so a string that
    was never parsed could not be re-formatted into it."""
    hatch = _hatch_with_pcie(FakePcie(check=[
        {'name': 'RootPort', 'bus': '03', 'dev': '0a', 'fn': '1', 'result': 'Passed'},
    ]))
    row, = hatch.get_pcie_devices()
    assert (row.name, row.bus, row.dev, row.fn, row.present) == ('RootPort', 3, 10, 1, True)


def test_anything_but_passed_is_a_device_that_was_not_found():
    hatch = _hatch_with_pcie(FakePcie(check=[
        {'name': 'A', 'bus': '00', 'dev': '00', 'fn': '0', 'result': 'Failed'},
        {'name': 'B', 'bus': '00', 'dev': '01', 'fn': '0'},
    ]))
    assert [r.present for r in hatch.get_pcie_devices()] == [False, False]


def test_one_malformed_pcie_entry_does_not_lose_the_parts_list():
    """pcie.yaml is hand-written per platform.  A daemon that reported nothing
    because of one bad line would hide every device that is genuinely missing."""
    hatch = _hatch_with_pcie(FakePcie(check=[
        {'name': 'bad', 'bus': 'zz', 'dev': '00', 'fn': '0', 'result': 'Passed'},
        {'name': 'good', 'bus': '01', 'dev': '00', 'fn': '0', 'result': 'Passed'},
    ]))
    assert [r.name for r in hatch.get_pcie_devices()] == ['good']


def test_aer_stats_flatten_to_one_row_per_counter():
    hatch = _hatch_with_pcie(FakePcie(aer={
        'correctable': {'BadTLP': '0', 'BadDLLP': '2'},
        'fatal': {},
        'non_fatal': {'RxOF': '1'},
    }))
    rows = hatch.get_pcie_aer_stats(1, 0, 0)
    assert {(r.severity, r.field, r.value) for r in rows} == {
        ('correctable', 'BadTLP', '0'),
        ('correctable', 'BadDLLP', '2'),
        ('non_fatal', 'RxOF', '1'),
    }


def test_a_platform_without_a_pcie_yaml_has_an_empty_parts_list(tmp_path):
    """The base class answers a missing pcie.yaml with `sys.exit()`, after
    printing two lines.  Let through, that is an exception a minute in a daemon
    that is not Python, and two more lines in syslog each time; so it is the
    empty list it means, and the object is not asked again."""
    from sonic_platform_base.sonic_pcie.pcie_common import PcieUtil
    util = PcieUtil(str(tmp_path))
    hatch = _hatch_with_pcie(util)
    with mock.patch.object(util, 'load_config_file', wraps=util.load_config_file) as load:
        assert hatch.get_pcie_devices() == []
        assert hatch.get_pcie_devices() == []
        assert hatch.get_pcie_aer_stats(0, 0, 0) == []
    assert load.call_count == 1


def test_a_platform_with_no_pcie_module_answers_empty_rather_than_raising():
    from sonic_platform_api import _escape_hatch
    hatch = _escape_hatch.EscapeHatches(Chassis())
    hatch._pcie_tried = True
    assert hatch.get_pcie_devices() == []
    assert hatch.get_pcie_aer_stats(0, 0, 0) == []


# -- storage ---------------------------------------------------------------


class FakeDisk(object):
    """An SsdUtil-shaped object: readings are only current after a fetch."""

    def __init__(self, health='98', broken=()):
        self.fetched = []
        self._health = health
        self._broken = set(broken)

    def fetch_parse_info(self, path):
        self.fetched.append(path)

    def _answer(self, name, value):
        if name in self._broken:
            raise NotImplementedError(name)
        return value

    def get_model(self):
        return self._answer('get_model', 'SAMSUNG MZ')

    def get_serial(self):
        return self._answer('get_serial', 'S3Z')

    def get_firmware(self):
        return self._answer('get_firmware', 'EDA7602Q')

    def get_health(self):
        return self._answer('get_health', self._health)

    def get_temperature(self):
        return self._answer('get_temperature', '31')

    def get_disk_io_reads(self):
        return self._answer('get_disk_io_reads', '100')

    def get_disk_io_writes(self):
        return self._answer('get_disk_io_writes', '200')

    def get_reserved_blocks(self):
        return self._answer('get_reserved_blocks', '1')

    def get_fs_io_reads(self):
        return self._answer('get_fs_io_reads', 4242)

    def get_fs_io_writes(self):
        return self._answer('get_fs_io_writes', 2121)


def _hatch_with_storage(devices):
    from sonic_platform_api import _escape_hatch

    class Devices(object):
        pass

    d = Devices()
    d.devices = devices
    hatch = _escape_hatch.EscapeHatches(Chassis())
    hatch._storage, hatch._storage_tried = d, True
    return hatch


def test_a_disk_is_parsed_before_it_is_read():
    """`get_firmware` and friends answer whatever the last parse produced, so a
    row read without one is the constructor's reading and not this cycle's.

    The block-device root comes from `storage_devices`, which imports `blkinfo`
    through `usb.py`; it is faked so the test does not depend on that being
    installed, or on another test having put a mock of it on the path."""
    disk = FakeDisk()
    name = 'sonic_platform_base.sonic_storage.storage_devices'
    with fake_modules(**{name: _module(name, BLKDEV_BASE_PATH='/dev')}):
        row, = _hatch_with_storage({'sda': disk}).get_storage_devices()
    assert disk.fetched == ['/dev/sda']
    assert (row.name, row.available, row.firmware, row.health) == (
        'sda', True, 'EDA7602Q', '98')
    assert (row.fs_io_reads, row.fs_io_writes) == (4242, 2121)


def test_a_disk_with_no_utility_class_is_a_row_that_says_so():
    """`StorageDevices` maps such a disk to None.  Dropping it would make a
    switch with an unreadable disk look like a switch without one."""
    row, = _hatch_with_storage({'sdb': None}).get_storage_devices()
    assert (row.name, row.available) == ('sdb', False)
    assert row.model == 'N/A' and row.fs_io_reads is None


def test_a_reading_that_raises_costs_that_pass_and_not_the_disk():
    """stormond reads a disk in two passes, each in its own `try`: model and
    serial once (stormond:315-332), the refresh every cycle
    (stormond:339-393).  Whatever one raises -- NotImplementedError
    included -- ends that pass for that disk, which publishes nothing of it,
    and is logged as `str(ex)`; the other pass, and the other disks, go on."""
    disk = FakeDisk(broken=('get_temperature',))
    other = FakeDisk()
    rows = _hatch_with_storage({'sda': disk, 'sdb': other}).get_storage_devices()
    row = rows[0]
    assert row.error == 'get_temperature' and row.static_error is None
    assert (row.firmware, row.health, row.temperature, row.fs_io_reads) == (
        'N/A', 'N/A', 'N/A', None), 'a failed pass publishes nothing of itself'
    assert (row.model, row.serial) == ('SAMSUNG MZ', 'S3Z'), 'the other pass still reads'
    assert rows[1].error is None and rows[1].temperature == '31', 'nor does it cost the other disk'


def test_a_disk_whose_model_raises_is_a_static_error_only():
    row, = _hatch_with_storage({'sda': FakeDisk(broken=('get_serial',))}).get_storage_devices()
    assert row.static_error == 'get_serial' and row.error is None
    assert (row.model, row.serial) == ('N/A', 'N/A'), 'the model it did read is not published either'
    assert row.firmware == 'EDA7602Q'


def test_any_exception_a_disk_raises_is_its_own():
    """Not only the four the readings used to catch: a RuntimeError out of a
    vendor's getter took the whole call -- and stormond with it -- where
    Python catches it per disk."""
    class Odd(FakeDisk):
        def get_health(self):
            raise RuntimeError('i2c timeout')

    rows = _hatch_with_storage({'sda': Odd(), 'sdb': FakeDisk()}).get_storage_devices()
    assert [(r.name, r.error) for r in rows] == [('sda', 'i2c timeout'), ('sdb', None)]


def test_a_counter_that_is_not_a_number_is_absent_not_an_error():
    """The getter answered; whether its answer parses is the facade's
    business, not a failure of the disk's refresh."""
    class Wordy(FakeDisk):
        def get_fs_io_reads(self):
            return 'many'

    row, = _hatch_with_storage({'sda': Wordy()}).get_storage_devices()
    assert row.error is None and row.fs_io_reads is None and row.fs_io_writes == 2121


def test_the_counters_cross_as_numbers_and_the_readings_as_text():
    """The daemon subtracts one cycle's counters from the last to find what
    happened while it was down; the other columns it only ever prints."""
    row, = _hatch_with_storage({'sda': FakeDisk()}).get_storage_devices()
    assert isinstance(row.fs_io_reads, int)
    assert isinstance(row.temperature, str)


def test_a_platform_with_no_storage_object_answers_empty():
    from sonic_platform_api import _escape_hatch
    hatch = _escape_hatch.EscapeHatches(Chassis())
    hatch._storage_tried = True
    assert hatch.get_storage_devices() == []


# -- how the two non-chassis hatches find their object -------------------------
#
# Both reach outside this repo, and the *order* they try in is the behaviour:
# a vendor that ships its own class must win over the base one, and neither
# being there must not be an error.  The tests above inject the object; these
# drive the construction itself, with the modules faked into sys.modules.


@contextlib.contextmanager
def fake_modules(**modules):
    """Put modules on `sys.modules` for the duration, and take them off again."""
    import sys
    saved = {name: sys.modules.get(name) for name in modules}
    try:
        for name, mod in modules.items():
            if mod is None:
                sys.modules[name] = None      # import raises ImportError
            else:
                sys.modules[name] = mod
        yield
    finally:
        for name, old in saved.items():
            if old is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = old


def _module(name, **attrs):
    import types
    m = types.ModuleType(name)
    for k, v in attrs.items():
        setattr(m, k, v)
    return m


def _hatch():
    from sonic_platform_api import _escape_hatch
    return _escape_hatch.EscapeHatches(Chassis())


@contextlib.contextmanager
def platform_dir(path='/usr/share/sonic/platform'):
    """`device_info.get_paths_to_platform_and_hwsku_dirs()` answering.

    On a real switch it reads the platform out of machine.conf; here it raises,
    and the hatch treats that as "no platform" and stops before the import --
    so a test of the import order has to get past it first.
    """
    from sonic_py_common import device_info
    with mock.patch.object(device_info, 'get_paths_to_platform_and_hwsku_dirs',
                           return_value=(path, path + '/hwsku')):
        yield


def test_a_vendors_own_pcie_class_wins_over_the_base_one():
    """`sonic_platform.pcie.Pcie` is the vendor's; `PcieUtil` is the fallback
    every platform has.  Taking the fallback first would ignore a vendor that
    went to the trouble of implementing its own."""
    built = []

    class VendorPcie(object):
        def __init__(self, path):
            built.append(path)

    hatch = _hatch()
    with platform_dir(), fake_modules(
        sonic_platform=_module('sonic_platform'),
        **{'sonic_platform.pcie': _module('sonic_platform.pcie', Pcie=VendorPcie)},
    ):
        util = hatch._pcie_util()
    assert isinstance(util, VendorPcie)
    assert built == ['/usr/share/sonic/platform'], 'built with the platform directory'


def test_a_pcie_object_is_not_built_without_a_platform_directory():
    """`device_info` answering nothing means there is no platform to read a
    pcie.yaml out of, and constructing against a path that does not exist
    would fail later and further away."""
    assert _hatch()._pcie_util() is None


def test_a_platform_without_its_own_pcie_class_falls_back_to_the_base_one():
    from sonic_platform_base.sonic_pcie.pcie_common import PcieUtil
    hatch = _hatch()
    with platform_dir(), fake_modules(**{'sonic_platform.pcie': None}):
        util = hatch._pcie_util()
    assert isinstance(util, PcieUtil)


def test_a_platform_with_neither_pcie_class_is_not_an_error():
    """The rows come back empty and pcied publishes no verdict.  The Python
    daemon raises out of its constructor instead, and a restart cannot bring a
    module back, so either way nothing is checked."""
    hatch = _hatch()
    with platform_dir(), fake_modules(**{
        'sonic_platform.pcie': None,
        'sonic_platform_base.sonic_pcie.pcie_common': None,
    }):
        assert hatch._pcie_util() is None
    assert hatch.get_pcie_devices() == []
    assert hatch.get_pcie_aer_stats(0, 0, 0) == []


def test_the_pcie_object_is_built_once():
    """`get_pcie_check` runs every minute forever; constructing the object
    parses the platform's yaml, and doing that per cycle would be a file read
    a minute for the life of the switch."""
    built = []

    class VendorPcie(object):
        def __init__(self, path):
            built.append(path)

    hatch = _hatch()
    with platform_dir(), fake_modules(
        sonic_platform=_module('sonic_platform'),
        **{'sonic_platform.pcie': _module('sonic_platform.pcie', Pcie=VendorPcie)},
    ):
        hatch._pcie_util()
        hatch._pcie_util()
    assert len(built) == 1


def test_a_pcie_object_that_raises_answers_empty_rather_than_propagating():
    class Refusing(object):
        def get_pcie_check(self):
            raise NotImplementedError

        def get_pcie_aer_stats(self, bus, dev, func):
            raise NotImplementedError

    hatch = _hatch()
    hatch._pcie, hatch._pcie_tried = Refusing(), True
    assert hatch.get_pcie_devices() == []
    assert hatch.get_pcie_aer_stats(0, 0, 0) == []


def test_the_storage_object_is_built_once_and_absence_is_not_an_error():
    built = []

    class FakeDevices(object):
        def __init__(self):
            built.append(1)
            self.devices = {}

    hatch = _hatch()
    with fake_modules(**{'sonic_platform_base.sonic_storage.storage_devices':
                         _module('sonic_platform_base.sonic_storage.storage_devices',
                                 StorageDevices=FakeDevices)}):
        assert hatch._storage_devices() is not None
        hatch._storage_devices()
    assert len(built) == 1

    hatch = _hatch()
    with fake_modules(**{'sonic_platform_base.sonic_storage.storage_devices': None}):
        assert hatch._storage_devices() is None
    assert hatch.get_storage_devices() == []


@pytest.mark.parametrize('resource', [
    'pcie', 'storage', 'eeprom', 'manager', 'sensor_yaml', 'sensor_devices',
    'pcie_reads', 'storage_reads',
])
def test_shared_hatch_resources_do_not_publish_partial_initialization(resource, tmp_path):
    import sonic_platform_base

    api = PlatformApi(EventChassis((True, {})))
    hatch = api._hatch
    entered, finish, contender_ready = (threading.Event() for _ in range(3))
    built, results, errors = [], {}, []
    reading = resource.endswith('_reads')
    target = ({'voltage_sensors': []} if resource == 'sensor_yaml'
              else [object()] if resource == 'sensor_devices' else object())

    def build(*args):
        built.append(args)
        if len(built) == 1:
            entered.set()
            assert finish.wait(5)
        elif reading:
            assert finish.is_set(), 'resource refreshes must not overlap'
        return target

    class ObservedLock:
        def __init__(self):
            self.lock = threading.RLock()

        def __enter__(self):
            if threading.current_thread() is second:
                if self.lock.acquire(blocking=False):
                    return self
                contender_ready.set()
            self.lock.acquire()
            return self

        def __exit__(self, *args):
            self.lock.release()

    method, lock_name = {
        'pcie': ('_pcie_util', '_pcie_lock'),
        'storage': ('_storage_devices', '_storage_lock'),
        'eeprom': ('_eeprom_obj', '_eeprom_lock'),
        'manager': ('_get', '_manager_lock'),
        'sensor_yaml': ('_sensors_yaml', '_sensors_lock'),
        'sensor_devices': ('voltage_sensors_from_yaml', '_sensors_lock'),
        'pcie_reads': ('get_pcie_devices', '_pcie_lock'),
        'storage_reads': ('get_storage_devices', '_storage_lock'),
    }[resource]
    setattr(hatch, lock_name, ObservedLock())
    hatch._chassis.get_eeprom = build
    hatch._chassis.get_thermal_manager = build
    if resource == 'sensor_devices':
        hatch._sensors_data = {'voltage_sensors': [{'name': 'voltage'}]}
    if resource == 'pcie_reads':
        class ReadingPcie(FakePcie):
            def get_pcie_check(self):
                build()
                return [{'name': 'Root', 'bus': '00', 'dev': '01', 'fn': '0'}]

        hatch._pcie, hatch._pcie_tried = ReadingPcie(), True
    if resource == 'storage_reads':
        class ReadingDisk(FakeDisk):
            def fetch_parse_info(self, path):
                build()
                super().fetch_parse_info(path)

        hatch._storage = _module('devices', devices={'sda': ReadingDisk()})
        hatch._storage_tried = True
    (tmp_path / 'sensors.yaml').write_text('{}')

    def run(name):
        try:
            results[name] = getattr(hatch, method)()
        except BaseException as error:
            errors.append(error)
        finally:
            if threading.current_thread() is second:
                contender_ready.set()

    first = threading.Thread(target=run, args=('first',))
    second = threading.Thread(target=run, args=('second',))
    sensor_fs = _module('sensor_fs', VoltageSensorFs=_module('VoltageSensorFs', factory=build))
    with platform_dir(str(tmp_path)), fake_modules(
        sonic_platform=_module('sonic_platform'),
        **{
            'sonic_platform.pcie': _module('sonic_platform.pcie', Pcie=build),
            'sonic_platform_base.sonic_storage.storage_devices': _module(
                'storage_devices', StorageDevices=build, BLKDEV_BASE_PATH='/dev'),
            'sonic_platform_base.sensor_fs': sensor_fs,
        },
    ), mock.patch.object(sonic_platform_base, 'sensor_fs', sensor_fs, create=True), \
            mock.patch('yaml.safe_load', side_effect=build):
        first.start()
        try:
            assert entered.wait(5)
            second.start()
            assert contender_ready.wait(5)
            assert api.get_change_event(1).ok
        finally:
            finish.set()
            first.join(5)
            if second.ident is not None:
                second.join(5)
    assert not first.is_alive() and not second.is_alive()
    assert not errors
    if reading:
        assert results['first'] == results['second']
        assert len(results['first']) == 1
        assert len(built) == 2
    else:
        assert results['first'] is results['second'] is target
        assert len(built) == 1


def test_a_disk_whose_parse_fails_publishes_none_of_its_refresh():
    """stormond's per-device `except` fires before anything of the refresh is
    written (stormond:346, 392-393), so neither is anything here: the row
    says why, and carries the model and serial its other pass read."""
    class Stubborn(FakeDisk):
        def fetch_parse_info(self, path):
            raise OSError('smartctl not found')

    row, = _hatch_with_storage({'sda': Stubborn()}).get_storage_devices()
    assert row.available is True
    assert row.error == 'smartctl not found'
    assert row.firmware == 'N/A' and row.model == 'SAMSUNG MZ'


def test_the_facade_forwards_the_non_chassis_methods_to_the_hatch():
    """These three are the only snapshot methods whose object does not come
    from the chassis, so the facade cannot reach them the way it reaches the
    rest -- and a generated delegation that named the wrong hatch method would
    be caught nowhere else."""
    api = PlatformApi(Chassis())
    api._hatch._pcie, api._hatch._pcie_tried = FakePcie(
        check=[{'name': 'A', 'bus': '01', 'dev': '00', 'fn': '0', 'result': 'Passed'}],
        aer={'correctable': {'BadTLP': '0'}},
    ), True
    api._hatch._storage, api._hatch._storage_tried = _module('d', devices={'sda': FakeDisk()}), True

    assert [r.name for r in api.get_pcie_devices()] == ['A']
    assert [(r.severity, r.field) for r in api.get_pcie_aer_stats(1, 0, 0)] == [
        ('correctable', 'BadTLP')]
    assert [r.name for r in api.get_storage_devices()] == ['sda']


# -- the eeprom hatch's three ways to have nothing -----------------------------


def test_a_platform_with_no_eeprom_at_all_cannot_read_one():
    """Three ways not to have one, and a platform uses all three: no method,
    a method that raises, and a method that answers None."""
    hatch = _hatch()
    assert hatch.eeprom_update_db() == 'read_failed'  # Chassis().get_eeprom raises

    class NoMethod(object):
        pass

    from sonic_platform_api import _escape_hatch
    assert _escape_hatch.EscapeHatches(NoMethod()).eeprom_update_db() == 'read_failed'


def test_an_eeprom_that_cannot_be_read_or_written_says_which():
    """An answer rather than raising: the daemon logs which half failed
    (syseepromd:85-96) and leaves the table as it was, which beats half of
    one."""
    class Unreadable(object):
        def read_eeprom(self):
            raise NotImplementedError

    class Empty(object):
        def read_eeprom(self):
            return None

    class Unwritable(object):
        def read_eeprom(self):
            return b'raw'

        def update_eeprom_db(self, data):
            raise NotImplementedError

    from sonic_platform_api import _escape_hatch
    for eeprom, said in ((Unreadable(), 'read_failed'), (Empty(), 'read_failed'),
                         (Unwritable(), 'update_failed')):
        hatch = _escape_hatch.EscapeHatches(Chassis(eeprom=eeprom))
        assert hatch.eeprom_update_db() == said


def test_the_platforms_own_writer_reports_success_as_zero():
    """`update_eeprom_db` is Python's, and its contract is the shell's: 0 is
    success.  Returning it unchanged would invert the answer."""
    class Eeprom(object):
        def __init__(self, rc):
            self.rc = rc

        def read_eeprom(self):
            return b'raw'

        def update_eeprom_db(self, data):
            return self.rc

    from sonic_platform_api import _escape_hatch
    assert _escape_hatch.EscapeHatches(Chassis(eeprom=Eeprom(0))).eeprom_update_db() == 'updated'
    assert (_escape_hatch.EscapeHatches(Chassis(eeprom=Eeprom(1))).eeprom_update_db()
            == 'update_failed')


def test_a_thermal_manager_that_refuses_to_report_an_interval():
    class Refusing(object):
        @classmethod
        def get_interval(cls):
            raise NotImplementedError

        @classmethod
        def initialize(cls):
            pass

        @classmethod
        def load(cls, path):
            pass

        @classmethod
        def init_thermal_algorithm(cls, chassis):
            pass

    class WithRefusing(Chassis):
        def get_thermal_manager(self):
            return Refusing

    api = PlatformApi(WithRefusing())
    api.tm_initialize()
    assert api.tm_get_interval() is None


def test_a_thermal_manager_interval_is_seconds_however_it_was_declared():
    class IntInterval(object):
        @classmethod
        def get_interval(cls):
            return 60          # the base class declares int; vendors return float

    class WithInt(Chassis):
        def get_thermal_manager(self):
            return IntInterval

    assert PlatformApi(WithInt()).tm_get_interval() == 60.0


# -- a chassis with one of everything --------------------------------------
#
# The sources a minimal mock never reaches: PDBs, module-mounted sensors and
# components, module system EEPROM. Each is a declared source, so each is code
# the generator emitted and nobody had run.

class Pdb(Psu):
    pass


class LoadedModule(Module):
    def __init__(self, name):
        Module.__init__(self, name)

    def get_all_components(self):
        return [Component('LC1-CPLD', '2.0')]

    def get_all_voltage_sensors(self):
        return [Sensor('lc-v', 3300, 'mV')]

    def get_all_current_sensors(self):
        return [Sensor('lc-c', 900, 'mA')]

    def get_system_eeprom_info(self):
        return {'0x22': 'LC-SN'}


class LoadedChassis(Chassis):
    def __init__(self):
        Chassis.__init__(self, modular=True)
        self.pdb = Pdb('PDB-1', thermals=[Thermal('pdb-t', 30.0)])
        self.module = LoadedModule('LC1')

    def get_all_pdbs(self):
        return [self.pdb]

    def get_all_modules(self):
        return [self.module]

    def get_all_voltage_sensors(self):
        return [Sensor('sys-v', 12000, 'mV')]

    def get_all_current_sensors(self):
        return [Sensor('sys-c', 100, 'mA')]

    def get_all_components(self):
        return [Component('BIOS', '1.0')]

    def get_system_eeprom_info(self):
        return {'0x21': 'MSN4700'}


def test_pdb_thermals_and_pdb_rows_both_appear():
    api = PlatformApi(LoadedChassis())
    assert ('pdb-t', 'PDB-1') in names(api.get_thermals())
    assert [(r.name, r.kind) for r in api.get_psus()] == [('PDB-1', 'pdb')]


def test_sensors_come_from_the_chassis_and_from_modules_in_declared_order():
    rows = PlatformApi(LoadedChassis()).get_sensors()
    assert [(r.name, r.kind, r.parent_name) for r in rows] == [
        ('sys-v', 'voltage', 'chassis 1'),
        ('lc-v', 'voltage', 'LC1'),
        ('sys-c', 'current', 'chassis 1'),
        ('lc-c', 'current', 'LC1'),
    ]


def test_components_and_eeprom_reach_into_modules_too():
    api = PlatformApi(LoadedChassis())
    assert [(r.name, r.parent_name) for r in api.get_components()] == \
        [('BIOS', 'chassis 1'), ('LC1-CPLD', 'LC1')]
    assert [(r.source, r.code, r.parent_name) for r in api.get_eeprom()] == \
        [('chassis', '0x21', 'chassis 1'), ('module', '0x22', 'LC1')]


def test_every_snapshot_answers_on_a_loaded_chassis():
    api = PlatformApi(LoadedChassis())
    for method in ('get_thermals', 'get_fans', 'get_fan_drawers', 'get_psus',
                   'get_modules', 'get_components', 'get_sensors', 'get_eeprom',
                   'get_bmcs', 'get_watchdogs', 'get_leak_sensors',
                   'get_leak_profiles', 'get_asics'):
        assert isinstance(getattr(api, method)(), list), method
    assert api.get_chassis_info().is_modular_chassis is True


def test_addressing_a_row_that_no_source_produced_is_a_key_error():
    api = PlatformApi(LoadedChassis())
    with pytest.raises(KeyError):
        api.set_psu_led('nope', 'red')
    with pytest.raises(KeyError):
        api.set_sensor_high_threshold('nope', 1)
    with pytest.raises(KeyError):
        api.reboot_module('nope', 'cold')


# -- the traversal branches a simple mock never reaches ---------------------

class FannedModule(Module):
    """A module that carries its own fans and its own PSUs."""

    def __init__(self, name, fans=(), psus=()):
        Module.__init__(self, name)
        self._own_fans, self._own_psus = list(fans), list(psus)

    def get_all_fans(self):
        return self._own_fans

    def get_all_psus(self):
        return self._own_psus


def test_module_mounted_fans_are_published_under_the_module():
    mod = FannedModule('LC1', fans=[Fan('lc-fan', 40)])
    rows = PlatformApi(Chassis(modules=[mod], modular=True)).get_fans()
    row = [r for r in rows if r.name == 'lc-fan'][0]
    assert (row.kind, row.parent_name, row.drawer_name) == ('module', 'LC1', 'N/A')


def test_an_absent_pdb_contributes_no_thermals():
    class WithPdbs(Chassis):
        def get_all_pdbs(self):
            return [Psu('PDB-1', present=False, thermals=[Thermal('hidden', 1.0)]),
                    Psu('PDB-2', present=True, thermals=[Thermal('shown', 2.0)])]

    assert names(PlatformApi(WithPdbs()).get_thermals()) == [('shown', 'PDB-2')]


def test_an_absent_psu_inside_a_module_contributes_no_thermals():
    # The four-hop source has its own presence guard.
    mod = FannedModule('LC1', psus=[
        Psu('LC-PSU-1', present=False, thermals=[Thermal('hidden', 1.0)]),
        Psu('LC-PSU-2', present=True, thermals=[Thermal('shown', 2.0)]),
    ])
    rows = names(PlatformApi(Chassis(modules=[mod], modular=True)).get_thermals())
    assert rows == [('shown', 'LC-PSU-2')]


def test_addressing_a_drawer_or_component_that_no_source_produced():
    api = PlatformApi(Chassis(drawers=[Drawer('D1', [])]))
    with pytest.raises(KeyError):
        api.set_fan_drawer_led('nope', 'green')
    with pytest.raises(KeyError):
        api.install_firmware('nope', '/i')


def test_sensors_from_the_platform_yaml_are_published_first():
    # sensormond:209 concatenates the file's sensors before the chassis' own,
    # and the row index is what a consumer sees.
    api = PlatformApi(SensorChassis(voltage=[Sensor('sys-v', 12000, 'mV')]))
    api._hatch._sensors_data = {
        'voltage_sensors': [{'name': 'yaml-v', 'sensor': '/sys/x'}],
        'current_sensors': [{'name': 'yaml-c', 'sensor': '/sys/y'}],
    }
    rows = api.get_sensors()
    assert [(r.name, r.kind) for r in rows] == [
        ('yaml-v', 'voltage'), ('sys-v', 'voltage'), ('yaml-c', 'current')]


class NamelessSensor(Sensor):
    def get_name(self):
        raise NotImplementedError


def test_nameless_sensors_are_named_and_numbered_as_sensormond_does():
    # sensormond:209 numbers the sensors.yaml ones and the chassis' own as one
    # list, under '{parent} voltage_sensor {i}' (sensormond:246); a module's
    # start again at 1 (:218-226); current sensors are 'current_sensor'
    # (:356, 394).  The key is the device's own position all the same.
    mod = Module('LC1')
    mod.get_all_voltage_sensors = lambda: [NamelessSensor(None, 1, 'mV'),
                                           NamelessSensor(None, 2, 'mV')]
    mod.get_all_current_sensors = lambda: [NamelessSensor(None, 3, 'mA')]
    chassis = SensorChassis(voltage=[NamelessSensor(None, 4, 'mV'), Sensor('sys-v', 5, 'mV')],
                            current=[NamelessSensor(None, 6, 'mA')],
                            modules=[mod], modular=True)
    api = PlatformApi(chassis)
    api._hatch._sensors_data = {
        'voltage_sensors': [{'name': 'yaml-v1', 'sensor': '/sys/x'},
                            {'name': 'yaml-v2', 'sensor': '/sys/y'}],
        'current_sensors': [{'name': 'yaml-c', 'sensor': '/sys/z'}],
    }
    assert [(r.name, r.key) for r in api.get_sensors()] == [
        ('yaml-v1', 'voltage_sensors_from_yaml[0]'),
        ('yaml-v2', 'voltage_sensors_from_yaml[1]'),
        ('chassis 1 voltage_sensor 3', 'voltage_sensors[0]'),
        ('sys-v', 'voltage_sensors[1]'),
        ('LC1 voltage_sensor 1', 'modules[0]/voltage_sensors[0]'),
        ('LC1 voltage_sensor 2', 'modules[0]/voltage_sensors[1]'),
        ('yaml-c', 'current_sensors_from_yaml[0]'),
        ('chassis 1 current_sensor 2', 'current_sensors[0]'),
        ('LC1 current_sensor 1', 'modules[0]/current_sensors[0]'),
    ]
    # Without a sensors.yaml the chassis' own count from 1.
    assert [r.name for r in PlatformApi(chassis).get_sensors()][:2] == \
        ['chassis 1 voltage_sensor 1', 'sys-v']


# -- an optional source whose sequence goes wrong mid-iteration -------------
#
# `_call` already turns a raising accessor into an absent one, so the
# try/except a declared-optional source is wrapped in only earns its keep for
# the two cases `_call` cannot see: an accessor that is a property rather than
# a method, and a lazy sequence that raises after the first item.

def _raises_after(items):
    def gen():
        for item in items:
            yield item
        raise NotImplementedError
    return gen


class LazyChassis(Chassis):
    def __init__(self, **kw):
        Chassis.__init__(self, **kw)
        self.get_all_pdbs = _raises_after([Psu('PDB-1', thermals=[Thermal('t', 1.0)])])
        self.get_system_eeprom_info = _raises_after([])
        self.get_liquid_cooling = _raises_after([])


def test_a_lazy_sequence_that_gives_up_halfway_keeps_what_it_gave():
    api = PlatformApi(LazyChassis())
    assert names(api.get_thermals()) == [('t', 'PDB-1')]
    assert [(r.name, r.kind) for r in api.get_psus()] == [('PDB-1', 'pdb')]


def test_every_optional_source_survives_a_sequence_that_gives_up():
    api = PlatformApi(LazyChassis())
    for method in ('get_eeprom', 'get_leak_sensors', 'get_leak_profiles'):
        assert getattr(api, method)() == [], method


class PropertyChassis(Chassis):
    """A platform exposing accessors as properties that refuse.

    `_get` is a getattr, so the refusal happens at attribute access and never
    reaches `_call` -- which is the other reason an optional source is wrapped,
    and the only one that reaches a source whose leaf is singular.
    """

    @property
    def get_all_pdbs(self):
        raise NotImplementedError

    @property
    def get_watchdog(self):
        raise NotImplementedError

    @property
    def get_bmc(self):
        raise NotImplementedError

    @property
    def get_system_eeprom_info(self):
        raise NotImplementedError

    @property
    def get_liquid_cooling(self):
        raise NotImplementedError


def test_an_accessor_that_refuses_at_attribute_access_is_still_optional():
    api = PlatformApi(PropertyChassis(thermals=[Thermal('ASIC', 1.0)]))
    assert names(api.get_thermals()) == [('ASIC', 'chassis 1')]
    for method in ('get_watchdogs', 'get_bmcs', 'get_eeprom',
                   'get_leak_sensors', 'get_leak_profiles'):
        assert getattr(api, method)() == [], method


def test_a_module_list_that_gives_up_halfway_only_loses_the_optional_source():
    # System EEPROM is declared optional, so a module list that raises while
    # being walked costs the eeprom rows and nothing else.
    class LazyModules(Chassis):
        def __init__(self):
            Chassis.__init__(self, modular=True)
            self.get_all_modules = _raises_after([Module('LC1')])

    assert PlatformApi(LazyModules()).get_eeprom() == []


# -- the hand-written half, remaining refusals ------------------------------

def test_a_thermal_manager_accessor_that_raises_is_reported_once_then_absent():
    # Start-up lets it through, so thermalctld over the facade can log
    # "Thermal manager is not supported on this platform" as its Python
    # `except NotImplementedError` does.  Every call after it reads the
    # manager as absent.
    class Raising(Chassis):
        def get_thermal_manager(self):
            raise NotImplementedError

    api = PlatformApi(Raising())
    with pytest.raises(NotImplementedError):
        api.tm_initialize()
    api.tm_run_policy()
    api.tm_deinitialize()
    assert api.tm_get_interval() is None


def test_a_thermal_manager_that_cannot_be_stopped_is_still_deinitialised():
    calls = []

    class HalfStoppable(object):
        @classmethod
        def initialize(cls):
            calls.append('initialize')

        @classmethod
        def load(cls, path):
            calls.append('load')

        @classmethod
        def init_thermal_algorithm(cls, chassis):
            calls.append('init')

        @classmethod
        def stop(cls):
            raise NotImplementedError

        @classmethod
        def deinitialize(cls):
            calls.append('deinitialize')

    class WithHalf(Chassis):
        def get_thermal_manager(self):
            return HalfStoppable

    api = PlatformApi(WithHalf())
    api.tm_initialize()
    api.tm_deinitialize()
    assert calls == ['initialize', 'load', 'init', 'deinitialize']


def test_a_chassis_with_no_change_event_method_at_all_says_so():
    with pytest.raises(NotImplementedError) as caught:
        PlatformApi(Chassis()).get_change_event(0)
    assert 'get_change_event' in str(caught.value)


def test_a_change_event_whose_mapping_is_not_a_mapping_yields_nothing():
    class OddEvents(Chassis):
        def get_change_event(self, timeout=0):
            return (True, 'not a mapping')

    batch = PlatformApi(OddEvents()).get_change_event(0)
    assert (batch.ok, batch.events) == (True, [])


def test_update_firmware_whose_payload_is_flat_degrades_to_a_message():
    api = PlatformApi(OddChassis(bmc=OddBmc(update_firmware=(0, 'done'))))
    assert api.bmc_update_firmware('/i').message == 'done'


# -- device keys -----------------------------------------------------------
#
# Names are not unique, and an action addressed by one acted on whichever
# device came first.  A key is the path the walk took to the device.

def _two_cards():
    """A modular chassis whose two line cards each have a "BIOS"."""
    cards = []
    for name in ('LC1', 'LC2'):
        card = Module(name)
        card.bios = Component('BIOS')
        card.get_all_components = lambda c=card: [c.bios]
        cards.append(card)
    return cards, SensorChassis(components=[Component('CPLD')], modules=cards, modular=True)


def test_two_components_with_one_name_are_two_keys():
    cards, chassis = _two_cards()
    rows = PlatformApi(chassis).get_components()
    assert [(r.name, r.parent_name, r.key, r.parent_key) for r in rows] == [
        ('CPLD', 'chassis 1', 'components[0]', None),
        ('BIOS', 'LC1', 'modules[0]/components[0]', 'modules[0]'),
        ('BIOS', 'LC2', 'modules[1]/components[0]', 'modules[1]'),
    ]


def test_firmware_goes_to_the_component_the_key_names_not_the_first_by_that_name():
    cards, chassis = _two_cards()
    api = PlatformApi(chassis)
    second = [r for r in api.get_components() if r.parent_name == 'LC2'][0]
    assert api.install_firmware(second.key, '/tmp/fw.bin') is True
    assert (cards[0].bios.installed, cards[1].bios.installed) == (None, '/tmp/fw.bin')


def test_a_fan_carries_its_drawer_s_key_to_light_the_drawer_by():
    fan = Fan('f1', 50)
    drawer = Drawer('D1', [fan])
    drawer.set_status_led = lambda color: setattr(drawer, 'led', color) or True
    api = PlatformApi(Chassis(drawers=[drawer], psus=[Psu('P1', fans=[Fan('pf', 10)])]))
    by_name = {r.name: r for r in api.get_fans()}
    assert (by_name['f1'].key, by_name['f1'].parent_key) == ('fan_drawers[0]/fans[0]', 'fan_drawers[0]')
    assert (by_name['pf'].key, by_name['pf'].parent_key) == ('psus[0]/fans[0]', 'psus[0]')
    assert api.set_fan_drawer_led(by_name['f1'].parent_key, 'red') is True
    assert drawer.led == 'red'


@pytest.mark.parametrize('key', [
    'psus[0]',                     # a PSU's key, handed to a fan action
    'fan_drawers[0]/fans[5]',      # past the end of the list
    'fan_drawers[0]/fans',         # a step that should carry a position
    'fan_drawers[-1]/fans[0]',     # not a position
    'fan 1',                       # a name
    '',
])
def test_a_key_that_leads_to_no_fan_is_refused(key):
    api = PlatformApi(Chassis(drawers=[Drawer('D1', [Fan('f1', 50)])], psus=[Psu('P1')]))
    with pytest.raises(KeyError):
        api.set_fan_led(key, 'red')


def test_a_key_does_not_lead_where_the_walk_would_not():
    # Module components are walked on a modular chassis only, so a key shaped
    # like one leads nowhere on any other.
    cards, chassis = _two_cards()
    chassis._modular = False
    with pytest.raises(KeyError):
        PlatformApi(chassis).install_firmware('modules[1]/components[0]', '/tmp/fw.bin')


def test_a_module_name_resolves_as_chassisd_resolves_it():
    cards, chassis = _two_cards()
    chassis.get_module_index = lambda name: {'LC1': 0, 'LC2': 1}.get(name, -1)
    api = PlatformApi(chassis)
    assert api.get_module_key('LC2') == 'modules[1]'
    assert api.get_module_key('LC9') is None
    del chassis.get_module_index
    with pytest.raises(NotImplementedError, match='ChassisBase.get_module_index'):
        api.get_module_key('LC1')


def test_a_component_name_resolves_as_fwutil_resolves_it():
    cards, chassis = _two_cards()
    api = PlatformApi(chassis)
    assert api.get_component_key('CPLD') == 'components[0]'
    assert api.get_component_key('BIOS') is None
    assert api.get_module_component_key('LC2', 'BIOS') == 'modules[1]/components[0]'
    assert api.get_module_component_key('LC9', 'BIOS') is None
    assert api.get_module_component_key('LC1', 'CPLD') is None
    # fwutil's module commands refuse a chassis that is not modular.
    chassis._modular = False
    assert api.get_module_component_key('LC2', 'BIOS') is None


def test_a_name_two_devices_answer_to_is_refused_rather_than_guessed():
    cards, chassis = _two_cards()
    chassis._comp.append(Component('CPLD'))
    cards[1]._name = 'LC1'
    api = PlatformApi(chassis)
    with pytest.raises(ValueError, match='ambiguous'):
        api.get_component_key('CPLD')
    with pytest.raises(ValueError, match='ambiguous'):
        api.get_module_component_key('LC1', 'BIOS')


# -- a device that fails costs its own row (Snapshot(per_row_errors=True)) ---
#
# thermalctld reads each thermal and each fan in its own `try`, psud each PSU
# and PDB, sensormond each sensor.  A getter that raises -- an I2C read that
# times out, a PMBus page that answers garbage -- costs that device's
# readings for the cycle and nothing else.

def _eio():
    return OSError(5, 'Input/output error')


class FailingThermal(Thermal):
    def get_temperature(self):
        raise _eio()


def test_one_thermal_that_fails_costs_only_its_own_readings():
    api = PlatformApi(Chassis(thermals=[
        Thermal('t1', 40.0), FailingThermal('t2', 41.0), Thermal('t3', 42.0)]))
    rows = api.get_thermals()
    assert [(r.name, r.temperature, r.error) for r in rows] == [
        ('t1', 40.0, None),
        ('t2', None, '[Errno 5] Input/output error'),
        ('t3', 42.0, None),
    ]
    assert rows[1].error_repr == "OSError(5, 'Input/output error')"
    assert rows[0].error_repr is None


def test_a_thermal_whose_name_cannot_be_read_fails_the_call():
    # Python reads the name outside its per-thermal `try` (thermalctld:1156),
    # so that one fails the cycle there and the call here.
    class Nameless(Thermal):
        def get_name(self):
            raise _eio()

    with pytest.raises(OSError):
        PlatformApi(Chassis(thermals=[Thermal('t1', 40.0), Nameless('t2')])).get_thermals()


def test_a_fan_that_fails_is_still_a_row_with_its_name():
    class Stalled(Fan):
        def get_speed(self):
            raise RuntimeError('tacho read failed')

    api = PlatformApi(Chassis(drawers=[Drawer('D1', [Fan('f1', 50), Stalled('f2', 0)])]))
    rows = api.get_fans()
    assert [(r.name, r.speed_pct, r.error) for r in rows] == [
        ('f1', 50, None), ('f2', None, 'tacho read failed')]
    assert rows[1].error_repr == "RuntimeError('tacho read failed')"
    assert rows[1].key == 'fan_drawers[0]/fans[1]'


def test_a_psu_getter_that_raises_costs_that_column_only():
    # psud reads every column through `try_get`, which takes any exception for
    # "no answer" (psud:271-292): the PSU is published with that one field
    # N/A and nothing is logged.  `Snapshot(absorbs=True)`.
    class Faulty(Psu):
        def get_voltage(self):
            raise ValueError('bad PMBus word')

        def get_current(self):
            return 7

    rows = PlatformApi(Chassis(psus=[Psu('PSU-1'), Faulty('PSU-2')])).get_psus()
    assert [(r.name, r.voltage, r.current, r.presence) for r in rows] == [
        ('PSU-1', None, None, True), ('PSU-2', None, 7, True)]
    assert not hasattr(rows[1], 'error'), 'a PSU row carries no error: Python logs none'


def test_a_psu_whose_name_raises_is_still_named_after_its_place():
    class Nameless(Psu):
        def get_name(self):
            raise RuntimeError('no FRU')

    row, = PlatformApi(Chassis(psus=[Nameless()])).get_psus()
    assert (row.name, row.presence) == ('PSU 1', True)


def test_the_column_whose_getter_raised_is_named():
    # The column is what lets thermalctld do what Python had done by the time
    # the exception struck; see `RowError`.
    t, = PlatformApi(Chassis(thermals=[FailingThermal('t2', 41.0)])).get_thermals()
    assert t.error_column == 'temperature'

    class Stalled(Fan):
        def get_speed(self):
            raise RuntimeError('tacho read failed')

    f, = PlatformApi(Chassis(drawers=[Drawer('D1', [Stalled('f1', 0)])])).get_fans()
    assert f.error_column == 'speed_pct'

    class Bad(Sensor):
        def get_value(self):
            raise _eio()

    v, = PlatformApi(SensorChassis(voltage=[Bad('v1')])).get_sensors()
    assert v.error_column == 'value'
    ok, = PlatformApi(Chassis(thermals=[Thermal('t1', 40.0)])).get_thermals()
    assert ok.error_column is None


class OrderedPsu(Psu):
    """A PSU that records what it was asked.  Pulled, it still answers what
    any PSU answers, and each reading raises ENXIO, as a driver that tries
    the I/O on an empty slot does."""

    # What psud asks of any PSU, and what it asks only of one that is there.
    ANY = {'get_position_in_parent': 1, 'is_replaceable': True, 'get_model': 'M',
           'get_serial': 'S', 'get_revision': 'R', 'get_status_led': 'green',
           'get_psu_power_warning_suppress_threshold': 900.0,
           'get_psu_power_critical_threshold': 1000.0}
    READINGS = {'get_powergood_status': True, 'get_voltage': 12.0, 'get_current': 7.0,
                'get_power': 84.0, 'get_input_voltage': 220.0, 'get_input_current': 0.5,
                'get_input_power': 110.0, 'get_temperature': 40.0,
                'get_temperature_high_threshold': 70.0, 'get_voltage_high_threshold': 13.0,
                'get_voltage_low_threshold': 11.0, 'get_maximum_supplied_power': 1500.0}

    def __init__(self, name, present=True):
        Psu.__init__(self, name, present)
        self.asked = []

    def get_presence(self):
        self.asked.append('get_presence')
        return self._present

    def __getattr__(self, what):
        # Only for what the class does not define: the getters in the tables.
        if what not in self.ANY and what not in self.READINGS:
            raise AttributeError(what)

        def getter():
            self.asked.append(what)
            if what not in self.READINGS:
                return self.ANY[what]
            if not self._present:
                raise OSError(errno.ENXIO, 'No such device or address')
            return self.READINGS[what]
        return getter


def test_an_absent_psu_is_not_asked_what_only_a_present_one_answers():
    # psud asks for power good and the readings only `if presence:` (psud:767,
    # 779-789).  Swallowing what a pulled PSU raises is not enough: a driver
    # that tries the I/O first spends its retries and timeouts, and every
    # other PSU's row waits for them.
    pulled, there = OrderedPsu('PSU-1', present=False), OrderedPsu('PSU-2')
    absent, present = PlatformApi(Chassis(psus=[pulled, there])).get_psus()
    assert sorted(pulled.asked) == sorted(['get_presence'] + list(OrderedPsu.ANY))
    assert (absent.presence, absent.power_good, absent.voltage, absent.input_power,
            absent.temperature, absent.maximum_supplied_power) == \
        (False, False, None, None, None, None)
    assert (absent.model, absent.status_led, absent.power_critical_threshold) == \
        ('M', 'green', 1000.0), 'what psud asks of any PSU, it asks'
    assert set(OrderedPsu.READINGS) <= set(there.asked)
    assert (present.power_good, present.voltage, present.input_power,
            present.maximum_supplied_power) == (True, 12.0, 110.0, 1500.0)


class OrderedFan(Fan):
    """A fan that records what it was asked, in order, and fails at `fail`."""

    def __init__(self, name, fail=None):
        Fan.__init__(self, name, 50, 'exhaust')
        self.asked, self._fail = [], fail

    def _ask(self, what, value):
        self.asked.append(what)
        if what == self._fail:
            raise RuntimeError(what)
        return value

    def get_name(self):
        return self._ask('get_name', self._name)

    def get_position_in_parent(self):
        return self._ask('get_position_in_parent', 1)

    def is_replaceable(self):
        return self._ask('is_replaceable', True)

    def get_presence(self):
        return self._ask('get_presence', True)

    def get_speed(self):
        return self._ask('get_speed', 50)

    def get_target_speed(self):
        return self._ask('get_target_speed', 55)

    def is_under_speed(self):
        return self._ask('is_under_speed', False)

    def is_over_speed(self):
        return self._ask('is_over_speed', False)

    def get_status(self):
        return self._ask('get_status', True)

    def get_direction(self):
        return self._ask('get_direction', 'exhaust')

    def get_model(self):
        return self._ask('get_model', 'M')

    def get_serial(self):
        return self._ask('get_serial', 'S')

    def get_status_led(self):
        return self._ask('get_status_led', 'green')


def test_a_fan_is_read_in_thermalctlds_order():
    # thermalctld:457-479, then model and serial as the row is written
    # (thermalctld:529-530); the LED in its own pass (thermalctld:558-570).
    fan = OrderedFan('f1')
    PlatformApi(Chassis(drawers=[Drawer('D1', [fan])])).get_fans()
    assert fan.asked == ['get_name', 'get_position_in_parent', 'is_replaceable', 'get_presence',
                         'get_speed', 'get_target_speed', 'is_under_speed', 'is_over_speed',
                         'get_status', 'get_direction', 'get_model', 'get_serial',
                         'get_status_led']


def test_a_failed_fan_keeps_what_was_read_before_the_getter_that_raised():
    fan = OrderedFan('f1', fail='get_target_speed')
    row, = PlatformApi(Chassis(drawers=[Drawer('D1', [fan])])).get_fans()
    assert (row.presence, row.speed_pct, row.is_replaceable) == (True, 50, True)
    assert (row.target_speed_pct, row.model, row.status) == (None, None, False)
    assert row.error_column == 'target_speed_pct'
    assert fan.asked[-1] == 'get_target_speed', 'nothing after it is asked'


def test_an_absent_fan_is_not_asked_what_only_a_present_one_answers():
    # thermalctld asks for the speeds, their verdicts, the status and the
    # direction only `if presence:` (thermalctld:471-478): an absent fan
    # whose speed would raise is still published, with those N/A.
    class Absent(OrderedFan):
        def get_presence(self):
            return self._ask('get_presence', False)

    fan = Absent('f1', fail='get_speed')
    row, = PlatformApi(Chassis(drawers=[Drawer('D1', [fan])])).get_fans()
    assert (row.presence, row.error, row.error_column) == (False, None, None)
    assert (row.speed_pct, row.target_speed_pct, row.is_under_speed, row.is_over_speed,
            row.status, row.direction) == (None, None, None, None, False, None)
    assert (row.model, row.serial) == ('M', 'S'), 'what Python asks of any fan, it asks'
    assert fan.asked == ['get_name', 'get_position_in_parent', 'is_replaceable', 'get_presence',
                         'get_model', 'get_serial', 'get_status_led']


def test_absorbing_does_not_gate_on_the_fans_own_presence():
    # psud gates a PSU's fans on the PSU's presence, never the fan's
    # (psud:945-950), and does not ask for the fan's presence at all.
    class Absent(OrderedFan):
        def get_presence(self):
            return self._ask('get_presence', False)

    fan = Absent('f1', fail='get_speed')
    api = PlatformApi(Chassis(drawers=[Drawer('D1', [fan])]))
    row, = api.get_fans(absorb=True)
    assert (row.speed_pct, row.direction) == (None, 'exhaust'), 'asked, and the raise absorbed'
    assert 'get_speed' in fan.asked and 'get_direction' in fan.asked
    fan.asked[:] = []
    row, = api.get_fans(FanInfoCols.SPEED_PCT | FanInfoCols.DIRECTION, absorb=True)
    assert row.direction == 'exhaust', 'nor when the caller did not ask for presence'
    assert 'get_presence' not in fan.asked


def test_absorbing_reads_every_fan_column_on_its_own():
    # psud reads a PSU's fans one `try_get` at a time (psud:943-960).
    fan = OrderedFan('f1', fail='get_target_speed')
    api = PlatformApi(Chassis(drawers=[Drawer('D1', [fan])]))
    row, = api.get_fans(absorb=True)
    assert (row.speed_pct, row.target_speed_pct, row.model) == (50, None, 'M')
    assert (row.error, row.error_repr, row.error_column) == (None, None, None)
    assert fan.asked[-1] == 'get_status_led', 'every column is still asked'


def test_a_reading_keeps_the_side_of_int_or_float_it_arrived_on():
    # thermalctld publishes `str(temperature)`: 3 is "3", 3.0 is "3.0"
    # (thermalctld:1272).
    rows = PlatformApi(Chassis(thermals=[Thermal('i', 3), Thermal('f', 3.0)])).get_thermals()
    assert [(type(r.temperature), r.temperature) for r in rows] == [(int, 3), (float, 3.0)]
    fans = PlatformApi(Chassis(drawers=[Drawer('D1', [Fan('a', 50), Fan('b', 50.5)])])).get_fans()
    assert [r.speed_pct for r in fans] == [50, 50.5]
    assert type(fans[0].speed_pct) is int


@pytest.mark.parametrize('method,called', [
    ('set_module_admin_state', 'set_admin_state'),
    ('set_module_admin_state_gracefully', 'set_admin_state_gracefully'),
])
def test_the_admin_state_reaches_the_platform_as_chassisd_passes_it(method, called):
    # chassisd hands the module its MODULE_ADMIN_UP / MODULE_ADMIN_DOWN, the
    # ints 1 and 0 (chassisd:103-104, 333, 377); `up` is a bool on this side.
    for up, want in ((True, 1), (False, 0)):
        chassis = RecordingChassis([called])
        getattr(PlatformApi(chassis), method)('modules[0]', up)
        passed, = chassis.module.calls[0][1]
        assert (type(passed), passed) == (int, want)


def test_a_sensor_that_fails_is_still_a_row():
    class Bad(Sensor):
        def get_value(self):
            raise _eio()

    rows = PlatformApi(SensorChassis(voltage=[Bad('v1'), Sensor('v2', 12000, 'mV')])).get_sensors()
    assert [(r.name, r.error_repr) for r in rows] == [
        ('v1', "OSError(5, 'Input/output error')"), ('v2', None)]


def test_a_drawer_that_fails_still_fails_the_call():
    # Drawers are not read in a `try` of their own (thermalctld:399-400).
    class Broken(Drawer):
        def get_presence(self):
            raise _eio()

    with pytest.raises(OSError):
        PlatformApi(Chassis(drawers=[Broken('D1', [])])).get_fan_drawers()


def test_declining_is_not_failing():
    # NotImplementedError, and None, are a platform without the getter.
    api = PlatformApi(Chassis(thermals=[Thermal('t', None)]))
    assert api.get_thermals()[0].error is None


# -- thermals by key, by kind, and on demand -----------------------------------

class CountingThermal(Thermal):
    """A thermal that counts what it was asked."""

    def __init__(self, name, temp=40.0, high=80.0):
        Thermal.__init__(self, name, temp, high)
        self.asked = []

    def get_temperature(self):
        self.asked.append('temperature')
        return self._temp

    def get_high_threshold(self):
        self.asked.append('high')
        return self._high

    def get_position_in_parent(self):
        self.asked.append('position')
        return 7


def test_every_thermal_source_says_what_it_is_and_where():
    chassis = LoadedChassis()
    chassis._thermals = [Thermal('c', 1.0)]
    chassis._psus = [Psu('P1', thermals=[Thermal('p', 2.0)])]
    chassis.module._thermals = [Thermal('m', 3.0)]
    chassis.module._psus = [Psu(None, thermals=[Thermal('mp', 4.0)])]
    rows = PlatformApi(chassis).get_thermals()
    assert [(r.name, r.kind, r.key, r.parent_key) for r in rows] == [
        ('c', 'chassis', 'thermals[0]', None),
        ('p', 'psu', 'psus[0]/thermals[0]', 'psus[0]'),
        ('pdb-t', 'pdb', 'pdbs[0]/thermals[0]', 'pdbs[0]'),
        ('m', 'module', 'modules[0]/thermals[0]', 'modules[0]'),
        ('mp', 'module_psu', 'modules[0]/psus[0]/thermals[0]', 'modules[0]/psus[0]'),
    ]


def test_a_skipped_thermal_reads_only_its_name_and_position():
    due, skipped = CountingThermal('due'), CountingThermal('skipped')
    api = PlatformApi(Chassis(thermals=[due, skipped]))
    rows = api.get_thermals(skip=['thermals[1]', 'thermals[9]'])
    assert skipped.asked == ['position']
    assert (rows[1].name, rows[1].position_in_parent, rows[1].temperature) == ('skipped', 7, None)
    assert due.asked == ['position', 'temperature', 'high']
    assert (rows[0].temperature, rows[0].high_threshold) == (40.0, 80.0)


def test_a_key_not_in_the_skip_list_is_read_in_full():
    # A thermal seen for the first time is due, as a name Python has no
    # last-update time for is (thermalctld:1137).
    t = CountingThermal('new')
    PlatformApi(Chassis(thermals=[t])).get_thermals(skip=['psus[0]/thermals[0]'])
    assert 'temperature' in t.asked


def test_no_temperature_means_no_limits_asked_for():
    # thermalctld:1246-1253.  'N/A' is no temperature too.
    for temp in (None, 'N/A'):
        t = CountingThermal('t', temp=temp)
        row, = PlatformApi(Chassis(thermals=[t])).get_thermals()
        assert 'high' not in t.asked
        assert row.high_threshold is None


def test_a_declined_temperature_declines_the_limits_with_it():
    from sonic_platform_api.facade import ThermalInfoCols
    t = CountingThermal('t')
    PlatformApi(Chassis(thermals=[t])).get_thermals(ThermalInfoCols.HIGH_THRESHOLD)
    assert t.asked == []


# -- names the daemons publish -------------------------------------------------

def test_an_unnamed_pdb_is_not_named_after_a_psu():
    # psud:260-268: 'PSU {i}' and 'PDB {i}'.
    class WithPdb(Chassis):
        def get_all_pdbs(self):
            return [Psu(None)]

    rows = PlatformApi(WithPdb(psus=[Psu(None)])).get_psus()
    assert [(r.name, r.kind) for r in rows] == [('PSU 1', 'psu'), ('PDB 1', 'pdb')]


@pytest.mark.parametrize('presence, published', [
    (NotImplementedError, True),
    (None, True),
    (False, False),
    (True, True),
])
def test_a_pdb_that_does_not_say_whether_it_is_there_is_taken_to_be(presence, published):
    # thermalctld:1189 asks `try_get(pdb.get_presence)`, and the 'N/A' it
    # answers for no answer is truthy.
    class Pdb(Psu):
        def get_presence(self):
            if presence is NotImplementedError:
                raise NotImplementedError
            return presence

    class WithPdb(Chassis):
        def get_all_pdbs(self):
            return [Pdb('PDB-1', thermals=[Thermal('pdb-t', 30.0)])]

    got = names(PlatformApi(WithPdb()).get_thermals())
    assert got == ([('pdb-t', 'PDB-1')] if published else [])


class VirtualDrawer(Drawer):
    """Mellanox's drawer for fans that are not hot-swappable: named 'N/A'."""

    def get_name(self):
        return 'N/A'


class NamelessDrawer(Drawer):
    def get_name(self):
        raise NotImplementedError


@pytest.mark.parametrize('drawer', [VirtualDrawer, NamelessDrawer])
def test_the_fans_of_a_drawer_without_a_name_are_the_chassiss(drawer):
    # thermalctld:450-456: drawer_name is str(try_get(get_name)), 'N/A', and
    # the fan is published under the chassis.
    api = PlatformApi(Chassis(drawers=[drawer(None, [Fan('fan1', 50), Fan(None, 60)])]))
    assert [(f.name, f.parent_name, f.drawer_name) for f in api.get_fans()] == [
        ('fan1', 'chassis 1', 'N/A'),
        ('chassis 1 fan 2', 'chassis 1', 'N/A'),
    ]
    # And the drawer itself is 'N/A', which thermalctld publishes nothing for.
    assert [d.name for d in api.get_fan_drawers()] == ['N/A']


# -- keys that lead nowhere ----------------------------------------------------

def test_a_key_that_leads_nowhere_is_device_not_found():
    from sonic_platform_api.facade import DeviceNotFound
    api = PlatformApi(Chassis(drawers=[Drawer('D1', [Fan('f1', 50)])]))
    for key in ('fan_drawers[9]/fans[0]', 'not a key', 'psus[0]'):
        with pytest.raises(DeviceNotFound):
            api.set_fan_led(key, 'red')
    assert issubclass(DeviceNotFound, KeyError)


def test_a_vendors_own_key_error_is_not_device_not_found():
    from sonic_platform_api.facade import DeviceNotFound

    class Picky(Fan):
        def set_status_led(self, color):
            raise KeyError(color)

    api = PlatformApi(Chassis(drawers=[Drawer('D1', [Picky('f1', 50)])]))
    with pytest.raises(KeyError) as caught:
        api.set_fan_led('fan_drawers[0]/fans[0]', 'red')
    assert not isinstance(caught.value, DeviceNotFound)


# -- sensors.yaml sensors are built once ----------------------------------------

def test_the_sensors_yaml_sensors_are_built_once_and_remember(tmp_path):
    """sensormond builds them once (sensormond:521-523), and `SensorFs` seeds
    its recorded extremes from the reading it was built with and moves them as
    readings come in.  Rebuilt per call, they recorded the current value and
    nothing else."""
    sysfs = tmp_path / 'in1_input'
    api = PlatformApi(Chassis())
    api._hatch._sensors_data = {'voltage_sensors': [{'name': 'yaml-v', 'sensor': str(sysfs)}]}
    seen = []
    for value in (1000, 1200, 900):
        sysfs.write_text('%d\n' % value)
        row, = api.get_sensors()
        seen.append((row.value, row.min_recorded, row.max_recorded))
    assert seen == [(1000, 1000, 1000), (1200, 1000, 1200), (900, 900, 1200)]
    assert api._hatch.voltage_sensors_from_yaml() is api._hatch.voltage_sensors_from_yaml()


# -- what a row says about itself ----------------------------------------------

def test_a_secret_column_is_there_but_not_shown():
    from sonic_platform_api.facade import BmcResult
    row = BmcResult(code=0, message='ok', session_id='s1', token='SECRET-TOKEN')
    assert 'SECRET-TOKEN' not in repr(row)
    assert "token=<redacted>" in repr(row)
    assert "session_id='s1'" in repr(row)
    assert 'token=None' in repr(BmcResult(code=1))


def test_a_number_that_is_not_an_int_keeps_its_fraction():
    import decimal
    import numbers
    scalar = facade_module._scalar

    class Float32(object):
        """A numpy.float32: not a float subclass, converts with __float__."""
        def __float__(self):
            return 45.70000076293945

        def __int__(self):
            return 45

    class Int64(object):
        def __int__(self):
            return 7

    numbers.Integral.register(Int64)
    assert scalar(decimal.Decimal('45.7'), ('N/A',), ('int', 'str')) == 45.7
    assert scalar(Float32(), ('N/A',), ('int', 'str')) == 45.70000076293945
    assert scalar(Int64(), ('N/A',), ('int', 'str')) == 7
    assert isinstance(scalar(Int64(), ('N/A',), ('int', 'str')), int)
    assert scalar('N/A', ('N/A',), ('int', 'str')) is None


@pytest.mark.parametrize('minimum', [0, 2, 5])
def test_system_leak_minimum_is_read_from_the_platform(minimum):
    class Cooling:
        def get_major_leak_num_min_sensors(self):
            return minimum
    chassis = Chassis()
    chassis.get_liquid_cooling = lambda: Cooling()
    assert PlatformApi(chassis).get_major_leak_num_min_sensors() == minimum


def test_pcie_constructor_failure_does_not_silently_select_another_driver():
    class Broken:
        def __init__(self, path):
            raise RuntimeError('hardware failure')
    with platform_dir(), fake_modules(
        sonic_platform=_module('sonic_platform'),
        **{'sonic_platform.pcie': _module('sonic_platform.pcie', Pcie=Broken)},
    ):
        with pytest.raises(RuntimeError, match='hardware failure'):
            _hatch()._pcie_util()


def test_scoped_psu_fans_skip_unrelated_devices_and_steady_speed_reads():
    calls = []
    class PsuFan:
        def get_name(self): return 'psu-fan'
        def get_speed(self): calls.append('speed'); return 50
        def get_direction(self): calls.append('direction'); return 'intake'
        def get_status_led(self): return 'green'
    class Psu:
        def get_name(self): return 'PSU 1'
        def get_all_fans(self): return [PsuFan()]
    class OnlyPsus:
        def get_all_psus(self): return [Psu()]
        def get_all_fan_drawers(self): raise AssertionError('unrelated drawer')
        def get_all_modules(self): raise AssertionError('unrelated module')
    api = PlatformApi(OnlyPsus())
    row = api.get_psu_fans('psus[0]', True)[0]
    assert (row.speed_pct, row.direction, row.key, row.parent_key) == (50, 'intake', 'psus[0]/fans[0]', 'psus[0]')
    calls.clear()
    assert api.get_psu_fans('psus[0]', False)[0].status_led == 'green'
    assert calls == []


def test_scoped_psu_fans_reuse_the_owning_facade(monkeypatch):
    class Psu:
        def get_name(self): return 'PSU 1'
        def get_all_fans(self): return []
    class Chassis:
        def get_all_psus(self): return [Psu()]
    api = PlatformApi(Chassis())
    def forbidden(*args, **kwargs):
        raise AssertionError('a scoped read must not construct another facade')
    monkeypatch.setattr(facade_module, 'PlatformApi', forbidden)
    assert api.get_psu_fans('psus[0]', False) == []


@pytest.mark.parametrize('kind,method,field', [
    ('psu', 'get_maximum_supplied_power', 'maximum_supplied_power_for_budget'),
    ('drawer', 'get_maximum_consumed_power', 'maximum_consumed_power'),
    ('module', 'get_maximum_consumed_power', 'maximum_consumed_power'),
])
@pytest.mark.parametrize('answer,expected', [
    ('missing', 0.0), ('unsupported', 0.0), ('returned_unsupported', 0.0),
    ('unknown', None), ('value', 12.5),
])
def test_power_budget_defaults_only_unsupported_getters(kind, method, field, answer, expected):
    from sonic_platform_api.facade import FanDrawerInfoCols, ModuleInfoCols
    class Device:
        def get_name(self): return 'PSU 1' if kind == 'psu' else 'device'
        def get_presence(self): return True
        def get_powergood_status(self): return True
    device = Device()
    if answer != 'missing':
        def read():
            if answer == 'unsupported':
                raise NotImplementedError()
            return {'returned_unsupported': NotImplementedError, 'unknown': None, 'value': 12.5}[answer]
        setattr(device, method, read)
    class Chassis:
        def get_all_psus(self): return [device] if kind == 'psu' else []
        def get_all_fan_drawers(self): return [device] if kind == 'drawer' else []
        def get_all_modules(self): return [device] if kind == 'module' else []
    api = PlatformApi(Chassis())
    rows = (api.get_psus() if kind == 'psu' else
            api.get_fan_drawers(FanDrawerInfoCols.MAXIMUM_CONSUMED_POWER) if kind == 'drawer' else
            api.get_modules(ModuleInfoCols.MAXIMUM_CONSUMED_POWER))
    assert getattr(rows[0], field) == expected


def test_module_shutdown_permission_is_read_only_when_requested():
    from sonic_platform_api.facade import ModuleInfoCols

    class Module:
        def get_name(self):
            return 'DPU0'

    module = Module()

    class Chassis:
        def get_all_modules(self):
            return [module]

    def unsupported():
        raise NotImplementedError

    def failed():
        raise OSError('platform read failed')

    api = PlatformApi(Chassis())
    cols = ModuleInfoCols.SHUTDOWN_ALLOWED
    assert api.get_modules(cols)[0].shutdown_allowed is None
    # A non-boolean answer is published verbatim. Only the text "true"
    # (case-insensitive) permits the CLI to change the module's admin state.
    import enum

    class Permission(enum.Enum):
        ALLOWED = True

    for answer in (False, True, 'False', 'N/A', 1, 0, '', Permission.ALLOWED, NotImplementedError):
        module.is_shutdown_allowed = lambda: answer
        assert api.get_modules(cols)[0].shutdown_allowed == str(answer)
    for getter in (lambda: None, unsupported):
        module.is_shutdown_allowed = getter
        assert api.get_modules(cols)[0].shutdown_allowed is None
    module.is_shutdown_allowed = failed
    assert api.get_modules(ModuleInfoCols.NONE)[0].shutdown_allowed is None
    with pytest.raises(OSError, match='platform read failed'):
        api.get_modules(cols)


def test_module_publication_keeps_unknown_status_and_slot_spellings():
    from sonic_platform_api.facade import ModuleInfoCols
    calls = []
    class Module:
        def get_name(self): return 'LINE-CARD0'
        def get_presence(self): calls.append('presence'); return None
        def is_replaceable(self): return None
        def get_slot(self): calls.append('slot'); return 'vendor-slot'
        def get_oper_status(self): calls.append('status'); return 'Starting'
    class Chassis:
        def get_all_modules(self): return [Module()]
    row = PlatformApi(Chassis()).get_modules(ModuleInfoCols.ALL)[0]
    assert row.presence_text is None and row.replaceable_text is None
    assert row.slot_text == 'vendor-slot'
    assert row.oper_status_text == 'Starting'
    assert sorted(calls) == ['presence', 'slot', 'status'], 'typed and text columns share each getter'


@pytest.mark.parametrize('ok,leak,severity', [
    (False, True, 'MINOR'), (True, False, 'MINOR'),
    (True, True, 'CRITICAL'), (True, True, None),
])
def test_an_irrelevant_leak_profile_cannot_reject_a_sensor_snapshot(ok, leak, severity):
    calls = []
    class FaultyProfile(LeakSensor):
        def get_leak_profile(self):
            calls.append('profile')
            raise RuntimeError('unrelated profile is unavailable')
    sensor = FaultyProfile('leak-a', leak=leak, ok=ok, severity=severity)
    row = PlatformApi(CooledChassis(liquid=LiquidCooling(sensors=[sensor]))).get_leak_sensors()[0]
    assert (row.is_ok, row.is_leak, row.severity) == (ok, leak, severity)
    assert row.profile_type is None and row.profile_max_minor_duration_sec is None
    assert calls == []


def test_a_minor_leak_reads_one_current_profile_per_snapshot():
    calls = []
    profile = Profile('rack', 30)
    class ActiveSensor(LeakSensor):
        def get_leak_profile(self):
            calls.append('profile')
            return profile
    sensor = ActiveSensor('leak-a', leak=True, severity='MINOR')
    api = PlatformApi(CooledChassis(liquid=LiquidCooling(sensors=[sensor])))
    first = api.get_leak_sensors()[0]
    assert (first.profile_type, first.profile_max_minor_duration_sec) == ('rack', 30)
    assert calls == ['profile']
    profile._secs = 5
    second = api.get_leak_sensors()[0]
    assert second.profile_max_minor_duration_sec == 5
    assert calls == ['profile', 'profile']


@pytest.mark.parametrize('answer,publication,budget', [
    ('unsupported', None, 0.0), ('returned_unsupported', None, 0.0),
    ('unknown', None, None), ('zero', 0.0, 0.0), ('value', 12.5, 12.5),
    ('error', None, None),
])
def test_psu_publication_and_budget_share_one_raw_power_read(answer, publication, budget):
    calls = []
    class Psu:
        def get_name(self): return 'PSU 1'
        def get_presence(self): return True
        def get_powergood_status(self): return True
        def get_maximum_supplied_power(self):
            calls.append('power')
            if answer == 'unsupported':
                raise NotImplementedError()
            if answer == 'error':
                raise RuntimeError('temporary read failure')
            return {'returned_unsupported': NotImplementedError, 'unknown': None,
                    'zero': 0.0, 'value': 12.5}[answer]
    class Chassis:
        def get_all_psus(self): return [Psu()]
    row = PlatformApi(Chassis()).get_psus()[0]
    assert row.maximum_supplied_power == publication
    assert row.maximum_supplied_power_for_budget == budget
    assert calls == ['power']


def test_a_drawer_led_failure_does_not_hide_other_drawer_leds():
    class LedDrawer(Drawer):
        def get_status_led(self):
            if self._name == 'bad':
                raise OSError('drawer LED read failed')
            return 'green'

    api = PlatformApi(Chassis(drawers=[LedDrawer('bad', []), LedDrawer('good', [])]))
    bad, good = api.get_fan_drawers(FanDrawerInfoCols.STATUS_LED)
    assert (bad.name, bad.status_led, bad.error_column) == ('bad', None, 'status_led')
    assert bad.error == 'drawer LED read failed'
    assert bad.error_repr == "OSError('drawer LED read failed')"
    assert (good.name, good.status_led, good.error) == ('good', 'green', None)


def test_declining_a_drawer_led_is_not_a_failed_row():
    class NoLed(Drawer):
        def get_status_led(self):
            raise NotImplementedError

    row, = PlatformApi(Chassis(drawers=[NoLed('drawer', [])])).get_fan_drawers(
        FanDrawerInfoCols.STATUS_LED)
    assert row.status_led is None
    assert (row.error, row.error_repr, row.error_column) == (None, None, None)


@pytest.mark.parametrize('answer,expected', [(True, True), (False, False), (1, False), ('yes', False), (None, False)])
def test_test_leak_flags_require_the_boolean_true(answer, expected):
    class Sensor(LeakSensor):
        def is_test_leak(self): return answer
    sensor = Sensor('test', leak=True, severity='MINOR')
    api = PlatformApi(CooledChassis(liquid=LiquidCooling(sensors=[sensor])))
    assert api.get_leak_sensors()[0].is_test is expected


@pytest.mark.parametrize('reverse', [False, True])
def test_mixed_leaks_skip_only_the_injected_profile_and_read_each_sensor_once(reverse):
    calls = []
    class Sensor(LeakSensor):
        def __init__(self, name, injected):
            super().__init__(name, leak=True, severity='MINOR')
            self.injected = injected
        def get_name(self):
            calls.append((self._name, 'name'))
            return self._name
        def is_leak_sensor_ok(self):
            calls.append((self._name, 'health'))
            return True
        def is_leak(self):
            calls.append((self._name, 'leak'))
            return True
        def get_leak_severity(self):
            calls.append((self._name, 'severity'))
            return 'MINOR'
        def is_test_leak(self):
            calls.append((self._name, 'test'))
            return self.injected
        def get_leak_profile(self):
            calls.append((self._name, 'profile'))
            if self.injected:
                raise RuntimeError('injected profile must not be read')
            return Profile('rack', 7)
    sensors = [Sensor('injected', True), Sensor('physical', False)]
    if reverse: sensors.reverse()
    rows = PlatformApi(CooledChassis(liquid=LiquidCooling(sensors=sensors))).get_leak_sensors()
    rows = {row.name: row for row in rows}
    assert rows['injected'].is_test is True
    assert rows['injected'].profile_max_minor_duration_sec is None
    assert rows['physical'].is_test is False
    assert rows['physical'].profile_max_minor_duration_sec == 7
    for name in ('injected', 'physical'):
        for method in ('name', 'health', 'leak', 'severity', 'test'):
            assert calls.count((name, method)) == 1
    assert ('injected', 'profile') not in calls
    assert calls.count(('physical', 'profile')) == 1


@pytest.mark.parametrize('failed_step', ['initialize', 'load', 'init_thermal_algorithm'])
def test_policy_runs_after_attempted_initialization_even_when_a_step_fails(failed_step):
    calls = []
    class ThermalManager:
        def initialize(self):
            if failed_step == 'initialize': raise OSError('initialization failed')
        def load(self, _path):
            if failed_step == 'load': raise OSError('load failed')
        def init_thermal_algorithm(self, _chassis):
            if failed_step == 'init_thermal_algorithm': raise OSError('fan write failed')
        def run_policy(self, _chassis): calls.append('policy')
    class WithManager(Chassis):
        def get_thermal_manager(self): return ThermalManager()
    api = PlatformApi(WithManager())
    with pytest.raises(OSError): api.tm_initialize()
    for _ in range(3): api.tm_run_policy()
    assert calls == ['policy'] * 3


@pytest.mark.parametrize('count', [1, 2])
def test_injected_leaks_alone_still_read_their_profile(count):
    calls = []
    class Sensor(LeakSensor):
        def is_test_leak(self): return True
        def get_leak_profile(self):
            calls.append(self._name)
            return Profile('rack', 7)
    sensors = [Sensor('test%d' % i, leak=True, severity='MINOR') for i in range(count)]
    rows = PlatformApi(CooledChassis(liquid=LiquidCooling(sensors=sensors))).get_leak_sensors()
    assert [(r.is_test, r.profile_max_minor_duration_sec) for r in rows] == [(True, 7)] * count
    assert calls == [sensor._name for sensor in sensors]


def test_a_vendor_pcie_that_exits_in_its_constructor_has_an_empty_parts_list():
    calls = []
    class ExitingPcie:
        def __init__(self, path):
            calls.append(path)
            raise SystemExit()
    hatch = _hatch()
    with platform_dir(), fake_modules(
        sonic_platform=_module('sonic_platform'),
        **{'sonic_platform.pcie': _module('sonic_platform.pcie', Pcie=ExitingPcie)},
    ):
        assert hatch.get_pcie_devices() == []
        assert hatch.get_pcie_devices() == []
        assert hatch.get_pcie_aer_stats(0, 0, 0) == []
    assert len(calls) == 1


def test_storage_constructor_errors_are_retried_and_not_silenced():
    calls = []
    class Storage:
        def __init__(self):
            calls.append('construct')
            raise RuntimeError('cannot list /sys/block')
    hatch = _hatch()
    name = 'sonic_platform_base.sonic_storage.storage_devices'
    with fake_modules(**{name: _module(name, StorageDevices=Storage)}):
        for _ in range(2):
            with pytest.raises(RuntimeError, match='cannot list /sys/block'):
                hatch.get_storage_devices()
    assert calls == ['construct', 'construct']


@pytest.mark.parametrize('failed_step', ['read_eeprom', 'update_eeprom_db'])
def test_eeprom_internal_attribute_errors_keep_their_diagnostic(failed_step):
    class Eeprom:
        def read_eeprom(self):
            if failed_step == 'read_eeprom': raise AttributeError('vendor read bug')
            return b'image'
        def update_eeprom_db(self, _data): raise AttributeError('vendor update bug')
    hatch = _hatch()
    hatch._eeprom = Eeprom()
    with pytest.raises(AttributeError, match='vendor .* bug'):
        hatch.eeprom_update_db()


def sfp_facade(sfp):
    """Keep the same slot object behind inventory, actions and decoder reads."""
    from types import SimpleNamespace
    return PlatformApi(SimpleNamespace(get_sfp=lambda index: sfp if index == 0 else None))


def test_sfp_inventory_and_capability_discovery_do_not_read_hardware():
    sfp = mock.Mock(spec=['get_presence', 'get_transceiver_pm'])
    api = sfp_facade(sfp)
    key = api.get_sfps([0])[0].key
    assert api.sfp_uses_legacy_pm(key)
    assert sfp.mock_calls == []
    sfp.get_presence.return_value = False
    assert api.sfp_get_presence(key) is False
    sfp.get_presence.assert_called_once_with()
    sfp.get_transceiver_pm.assert_not_called()


@pytest.mark.parametrize('key', [
    'sfp[-1]', 'sfp[1]', 'fans[0]', 'sfp[0]/fans[0]', 'sfps[0]',
])
def test_sfp_actions_and_hatches_reject_keys_outside_the_inventory(key):
    from sonic_platform_api.facade import DeviceNotFound
    sfp = mock.Mock()
    api = sfp_facade(sfp)
    with pytest.raises(DeviceNotFound):
        api.sfp_set_lpmode(key, True)
    with pytest.raises(DeviceNotFound):
        api.sfp_read_eeprom(key, 0, 1)
    assert sfp.mock_calls == []


@pytest.mark.parametrize('first_index', [0, 1])
def test_sfp_rows_keep_physical_indices_across_sparse_inventories(first_index):
    slots = {
        first_index: mock.Mock(spec=['get_presence', 'set_lpmode']),
        first_index + 2: mock.Mock(spec=['get_presence', 'set_lpmode']),
    }
    chassis = mock.Mock(spec=['get_sfp', 'get_all_sfps', 'get_change_event'])
    chassis.get_sfp.side_effect = slots.get
    chassis.get_all_sfps.return_value = list(slots.values())
    api = PlatformApi(chassis)
    rows = api.get_sfps([first_index + 2, first_index + 1, first_index])
    assert [(row.index, row.key) for row in rows] == [
        (first_index + 2, 'sfp[%d]' % (first_index + 2)),
        (first_index, 'sfp[%d]' % first_index),
    ]
    assert all(slot.mock_calls == [] for slot in slots.values())
    slots[first_index].get_presence.return_value = False
    slots[first_index + 2].get_presence.return_value = True
    assert api.sfp_get_presence(rows[0].key) is True
    assert api.sfp_get_presence(rows[1].key) is False
    api.sfp_set_lpmode(rows[0].key, True)
    slots[first_index + 2].set_lpmode.assert_called_once_with(True)
    slots[first_index].set_lpmode.assert_not_called()
    chassis.get_change_event.return_value = True, {'sfp': {str(rows[0].index): '1'}}
    event, = api.get_change_event(1).events
    assert event.device_id == str(rows[0].index)
    assert api.get_sfps([rows[0].index]) == [rows[0]]
    assert api.get_sfps([]) == []
    chassis.get_all_sfps.assert_not_called()


@pytest.mark.parametrize('index', [-1, True, '1', 2**32])
def test_sfp_inventory_rejects_nonphysical_indices_without_reading_a_slot(index):
    chassis = mock.Mock(spec=['get_sfp'])
    with pytest.raises(ValueError, match='physical port index'):
        PlatformApi(chassis).get_sfps([index])
    chassis.get_sfp.assert_not_called()


@pytest.mark.parametrize('pm, vdm, legacy', [
    (False, False, False), (True, False, True),
    (False, True, False), (True, True, False),
])
def test_sfp_legacy_pm_is_one_declared_capability(pm, vdm, legacy):
    methods = (['get_transceiver_pm'] if pm else []) + (
        ['is_transceiver_vdm_supported'] if vdm else [])
    sfp = mock.Mock(spec=methods)
    assert sfp_facade(sfp).sfp_uses_legacy_pm('sfp[0]') is legacy
    assert sfp.mock_calls == []


@pytest.mark.parametrize('method', [
    'get_transceiver_info', 'get_transceiver_info_firmware_versions',
    'get_transceiver_status', 'get_transceiver_status_flags',
    'get_transceiver_dom_real_value', 'get_transceiver_dom_flags',
    'get_transceiver_threshold_info', 'get_transceiver_pm',
    'get_transceiver_vdm_real_value_basic', 'get_transceiver_vdm_real_value_statistic',
    'get_transceiver_vdm_flags', 'get_transceiver_vdm_thresholds',
])
def test_sfp_json_readings_preserve_vendor_fields_and_nonfinite_values(method):
    sfp = mock.Mock(spec=[method])
    getter = getattr(sfp, method)
    getter.return_value = {
        'power': float('-inf'), 'nested': [float('inf'), float('nan'), None],
        'note': 'quoted "Infinity" and NaN', 'temperature': 42.5,
        'vendor': b'ACME', 7: False,
    }
    api = sfp_facade(sfp)
    result = json.loads(getattr(api, 'sfp_' + method)(api.get_sfps([0])[0].key))
    assert result == {
        'power': '-inf', 'nested': ['inf', 'nan', None],
        'note': 'quoted "Infinity" and NaN', 'temperature': 42.5,
        'vendor': "b'ACME'", '7': False,
    }
    getter.assert_called_once_with()
    getter.return_value = None
    assert json.loads(getattr(api, 'sfp_' + method)('sfp[0]')) is None


@pytest.mark.parametrize('value', [42, 42.5, None, float('-inf'), float('inf'), float('nan')])
def test_sfp_temperature_is_a_typed_optional_reading(value):
    sfp = mock.Mock(spec=['get_temperature'])
    sfp.get_temperature.return_value = value
    result = sfp_facade(sfp).sfp_get_temperature('sfp[0]')
    if isinstance(value, float) and math.isnan(value):
        assert math.isnan(result)
    else:
        assert result == value
        assert type(result) is type(value)


def test_sfp_legacy_dom_fallback_does_not_mask_modern_empty_reads_or_errors():
    legacy = mock.Mock(spec=['get_transceiver_bulk_status'])
    legacy.get_transceiver_bulk_status.return_value = {'rx1power': float('-inf')}
    assert json.loads(sfp_facade(legacy).sfp_get_transceiver_dom_real_value('sfp[0]')) == {
        'rx1power': '-inf',
    }
    modern = mock.Mock(spec=['get_transceiver_dom_real_value', 'get_transceiver_bulk_status'])
    modern.get_transceiver_dom_real_value.return_value = None
    api = sfp_facade(modern)
    assert json.loads(api.sfp_get_transceiver_dom_real_value('sfp[0]')) is None
    modern.get_transceiver_dom_real_value.side_effect = OSError('EEPROM read failed')
    with pytest.raises(OSError, match='EEPROM read failed'):
        api.sfp_get_transceiver_dom_real_value('sfp[0]')
    modern.get_transceiver_bulk_status.assert_not_called()


def test_sfp_direct_reads_follow_decoder_replacement_without_aggregate_reads():
    sfp = mock.Mock(spec=['get_xcvr_api', 'remove_xcvr_api', 'get_transceiver_status'])
    first, second = mock.Mock(), mock.Mock()
    first.get_datapath_state.return_value = {'DP1State': 'Deactivated'}
    second.get_datapath_state.return_value = {'DP1State': 'Activated'}
    sfp.get_xcvr_api.side_effect = [first, second]
    api = sfp_facade(sfp)
    key = api.get_sfps([0])[0].key
    assert json.loads(api.sfp_get_datapath_state(key)) == {'DP1State': 'Deactivated'}
    api.sfp_remove_xcvr_api(key)
    assert json.loads(api.sfp_get_datapath_state(key)) == {'DP1State': 'Activated'}
    sfp.remove_xcvr_api.assert_called_once_with()
    sfp.get_transceiver_status.assert_not_called()


@pytest.mark.parametrize('method, absent', [
    ('sfp_is_flat_memory', None),
    ('sfp_get_module_state', None),
    ('sfp_get_datapath_state', 'null'),
])
def test_sfp_an_absent_decoder_is_not_an_unsupported_method(method, absent):
    sfp = mock.Mock(spec=['get_xcvr_api'])
    sfp.get_xcvr_api.return_value = None
    api = sfp_facade(sfp)
    assert getattr(api, method)('sfp[0]') == absent
    sfp.get_xcvr_api.return_value = object()
    with pytest.raises(NotImplementedError):
        getattr(api, method)('sfp[0]')
    sfp.get_xcvr_api.side_effect = OSError('EEPROM read failed')
    with pytest.raises(OSError, match='EEPROM read failed'):
        getattr(api, method)('sfp[0]')


@pytest.mark.parametrize('status', ['0', '1'])
def test_sfp_hotplug_cannot_be_overwritten_by_inflight_decoder_construction(status):
    from types import SimpleNamespace
    from sonic_platform_base.sfp_base import SfpBase

    polling, deliver = threading.Event(), threading.Event()
    constructing, finish = threading.Event(), threading.Event()
    invalidated = threading.Event()

    class Factory:
        generation = 1

        def create_xcvr_api(self, bank):
            generation = self.generation
            if generation == 1:
                constructing.set()
                assert finish.wait(5)
            return SimpleNamespace(get_module_state=lambda: 'generation %d' % generation)

    sfp = SfpBase()
    factory = sfp._xcvr_api_factory = Factory()
    other = mock.Mock(spec=['get_presence'])
    other.get_presence.return_value = False

    def poll(timeout):
        polling.set()
        assert deliver.wait(5)
        factory.generation = 2
        sfp.remove_xcvr_api()
        invalidated.set()
        return False, {'sfp': {7: status}, 'sfp_error': {7: 'vendor error'}}

    api = PlatformApi(SimpleNamespace(
        get_sfp={7: sfp, 11: other}.get, get_change_event=poll,
    ))
    key, other_key = [row.key for row in api.get_sfps([7, 11])]
    results, errors = {}, []

    def run(name, fn):
        try:
            results[name] = fn()
        except BaseException as error:
            errors.append(error)

    poller = threading.Thread(target=run, args=('event', lambda: api.get_change_event(0)))
    reader = threading.Thread(target=run, args=('read', lambda: api.sfp_get_module_state(key)))
    poller.start()
    try:
        assert polling.wait(5)
        reader.start()
        assert constructing.wait(5), 'the event wait must not lock slot reads'
        assert api.sfp_get_presence(other_key) is False
        deliver.set()
        assert invalidated.wait(5)
    finally:
        deliver.set()
        finish.set()
        poller.join(5)
        if reader.ident is not None:
            reader.join(5)
    assert not poller.is_alive() and not reader.is_alive()
    assert not errors
    assert results['read'] == 'generation 1'
    assert results['event'].ok is False
    assert results['event'].events[1].status == 'vendor error'
    assert api.sfp_get_module_state(key) == 'generation 2'


def test_sfp_eeprom_preserves_binary_buffers_misses_and_failed_writes():
    sfp = mock.Mock(spec=['read_eeprom', 'write_eeprom'])
    api = sfp_facade(sfp)
    key = api.get_sfps([0])[0].key
    sfp.read_eeprom.return_value = bytearray([0, 128, 255])
    assert api.sfp_read_eeprom(key, 129, 3) == b'\x00\x80\xff'
    sfp.read_eeprom.assert_called_once_with(129, 3)
    sfp.read_eeprom.return_value = None
    assert api.sfp_read_eeprom(key, 129, 3) is None
    def write(offset, length, buffer):
        buffer[0] = 0x55
        return False

    sfp.write_eeprom.side_effect = write
    assert api.sfp_write_eeprom(key, 129, b'\x00\x80\xff') is False
    sfp.write_eeprom.assert_called_once_with(129, 3, bytearray([0x55, 128, 255]))
    with pytest.raises(ValueError):
        api.sfp_read_eeprom(key, -1, 3)
    with pytest.raises(ValueError):
        api.sfp_read_eeprom(key, 0, -1)
    with pytest.raises(ValueError):
        api.sfp_write_eeprom(key, -1, b'')


def test_sfp_set_xcvr_lpmode_calls_decoder_without_waiting_on_cmis():
    calls = []

    class CmisDecoder:
        def set_lpmode(self, lpmode, wait_state_change=True):
            calls.append(('cmis', lpmode, wait_state_change))
            return True

    class SffDecoder:
        def set_lpmode(self, lpmode):
            calls.append(('sff', lpmode))
            return False

    class NoMethodDecoder:
        pass

    sfp = mock.Mock()
    api = sfp_facade(sfp)
    key = api.get_sfps([0])[0].key

    sfp.get_xcvr_api.return_value = CmisDecoder()
    assert api.sfp_set_xcvr_lpmode(key, False) is True
    assert calls == [('cmis', False, False)]

    sfp.get_xcvr_api.return_value = SffDecoder()
    assert api.sfp_set_xcvr_lpmode(key, True) is False
    assert calls == [('cmis', False, False), ('sff', True)]

    sfp.get_xcvr_api.return_value = None
    assert api.sfp_set_xcvr_lpmode(key, False) is None

    sfp.get_xcvr_api.return_value = NoMethodDecoder()
    with pytest.raises(NotImplementedError):
        api.sfp_set_xcvr_lpmode(key, False)


def test_change_event_invalidation_error_does_not_drop_batch_events(caplog):
    invalidated = []

    class BrokenSfp:
        def remove_xcvr_api(self):
            raise AttributeError('missing cache')

    class GoodSfp:
        def remove_xcvr_api(self):
            invalidated.append(2)

    class EvChassis:
        def __init__(self):
            self._sfps = {1: BrokenSfp(), 2: GoodSfp()}

        def get_sfp(self, index):
            return self._sfps.get(index)

        def get_change_event(self, timeout_ms):
            return True, {'sfp': {'1': '1', '2': '0'}}

    api = PlatformApi(EvChassis())
    with caplog.at_level('ERROR'):
        batch = api.get_change_event(100)
    assert batch.ok is True
    assert [(e.device_type, e.device_id, e.status) for e in batch.events] == [
        ('sfp', '1', '1'),
        ('sfp', '2', '0'),
    ]
    assert invalidated == [2]
    assert any('Failed to invalidate SFP 1' in rec.message for rec in caplog.records)


@pytest.mark.parametrize('method, attr, ret, expected', [
    ('sfp_get_presence', 'get_presence', 1, True),
    ('sfp_is_replaceable', 'is_replaceable', True, True),
    ('sfp_get_reset_status', 'get_reset_status', False, False),
    ('sfp_get_lpmode', 'get_lpmode', True, True),
    ('sfp_get_error_description', 'get_error_description', 'OK', 'OK'),
    ('sfp_is_transceiver_vdm_supported', 'is_transceiver_vdm_supported', True, True),
    ('sfp_is_vdm_statistic_supported', 'is_vdm_statistic_supported', False, False),
    ('sfp_get_vdm_freeze_status', 'get_vdm_freeze_status', True, True),
    ('sfp_get_vdm_unfreeze_status', 'get_vdm_unfreeze_status', False, False),
    ('sfp_reset', 'reset', True, True),
    ('sfp_freeze_vdm_stats', 'freeze_vdm_stats', True, True),
    ('sfp_unfreeze_vdm_stats', 'unfreeze_vdm_stats', False, False),
])
def test_sfp_scalar_and_action_methods_forward_and_raise_when_missing(method, attr, ret, expected):
    sfp = mock.Mock(spec=[attr])
    getattr(sfp, attr).return_value = ret
    assert getattr(sfp_facade(sfp), method)('sfp[0]') == expected
    getattr(sfp, attr).assert_called_once_with()

    empty_sfp = mock.Mock(spec=[])
    with pytest.raises(NotImplementedError):
        getattr(sfp_facade(empty_sfp), method)('sfp[0]')


def test_sfp_get_type_and_missing_direct_methods():
    sfp = mock.Mock(spec=['sfp_type'])
    sfp.sfp_type = 'QSFP_DD'
    assert sfp_facade(sfp).sfp_get_type('sfp[0]') == 'QSFP_DD'

    empty_sfp = mock.Mock(spec=[])
    api = sfp_facade(empty_sfp)
    for method in (
        'sfp_get_transceiver_info',
        'sfp_get_transceiver_info_firmware_versions',
        'sfp_get_transceiver_status',
        'sfp_get_transceiver_status_flags',
        'sfp_get_transceiver_dom_flags',
        'sfp_get_transceiver_threshold_info',
        'sfp_get_temperature',
        'sfp_get_transceiver_pm',
        'sfp_get_transceiver_vdm_real_value_basic',
        'sfp_get_transceiver_vdm_real_value_statistic',
        'sfp_get_transceiver_vdm_flags',
        'sfp_get_transceiver_vdm_thresholds',
        'sfp_remove_xcvr_api',
    ):
        with pytest.raises(NotImplementedError):
            getattr(api, method)('sfp[0]')
    with pytest.raises(NotImplementedError):
        api.sfp_set_lpmode('sfp[0]', True)


@pytest.mark.parametrize('method, attr, ret, expected, absent', [
    ('sfp_is_flat_memory', 'is_flat_memory', True, True, None),
    ('sfp_get_module_type_abbreviation', 'get_module_type_abbreviation', 'QSFP-DD', 'QSFP-DD', None),
    ('sfp_is_coherent_module', 'is_coherent_module', False, False, None),
    ('sfp_get_module_state', 'get_module_state', 'ModuleReady', 'ModuleReady', None),
    ('sfp_get_cmis_rev', 'get_cmis_rev', '5.0', '5.0', None),
    ('sfp_get_application_advertisement', 'get_application_advertisement', {'1': {'host_electrical_interface_id': '400GAUI-8'}}, '{"1": {"host_electrical_interface_id": "400GAUI-8"}}', 'null'),
    ('sfp_get_datapath_state', 'get_datapath_state', {'DP1State': 'DPActivated'}, '{"DP1State": "DPActivated"}', 'null'),
    ('sfp_get_config_datapath_hostlane_status', 'get_config_datapath_hostlane_status', {'ConfigStatusLane1': 'ConfigSuccess'}, '{"ConfigStatusLane1": "ConfigSuccess"}', 'null'),
    ('sfp_get_dpinit_pending', 'get_dpinit_pending', {'DPInitPending1': False}, '{"DPInitPending1": false}', 'null'),
])
def test_sfp_decoder_methods_cover_present_absent_and_unimplemented(method, attr, ret, expected, absent):
    decoder = mock.Mock(spec=[attr])
    getattr(decoder, attr).return_value = ret
    sfp = mock.Mock(spec=['get_xcvr_api'])
    sfp.get_xcvr_api.return_value = decoder
    api = sfp_facade(sfp)
    assert getattr(api, method)('sfp[0]') == expected
    getattr(decoder, attr).assert_called_once_with()

    sfp.get_xcvr_api.return_value = None
    assert getattr(api, method)('sfp[0]') == absent

    sfp.get_xcvr_api.return_value = object()
    with pytest.raises(NotImplementedError):
        getattr(api, method)('sfp[0]')


def test_sfp_set_xcvr_lpmode_handles_uninspectable_callable():
    class OpaqueCallable:
        def __call__(self, on):
            return on

    decoder = mock.Mock(spec=['set_lpmode'])
    decoder.set_lpmode = OpaqueCallable()
    sfp = mock.Mock(spec=['get_xcvr_api'])
    sfp.get_xcvr_api.return_value = decoder
    api = sfp_facade(sfp)
    with mock.patch('sonic_platform_api._escape_hatch.inspect.signature', side_effect=ValueError('opaque')):
        assert api.sfp_set_xcvr_lpmode('sfp[0]', True) is True


@pytest.mark.parametrize('device_id', [True, 'bad', -1])
def test_change_event_invalidation_ignores_non_physical_sfp_ids(device_id):
    chassis = mock.Mock(spec=['get_sfp', 'get_change_event'])
    chassis.get_change_event.return_value = True, {'sfp': {device_id: '1'}}
    batch = PlatformApi(chassis).get_change_event(10)
    assert batch.ok is True
    assert len(batch.events) == 1
    chassis.get_sfp.assert_not_called()


def test_watchdog_and_sed_mgmt_return_none_when_subdevice_absent():
    chassis = mock.Mock(spec=['get_watchdog', 'get_sed_mgmt'])
    chassis.get_watchdog.return_value = None
    chassis.get_sed_mgmt.return_value = None
    api = PlatformApi(chassis)
    assert api.arm_watchdog(30) is None
    assert api.disarm_watchdog() is None
    assert api.change_sed_password('pw') is None
    assert api.reset_sed_password() is None


//! The generated bridge against the generated facade, over a mock chassis.
//!
//! Both sides of the boundary come from the one stub, so what these tests
//! actually check is that the two projections agree: that a column the facade
//! normalised to None arrives as None, that a name the facade resolved is the
//! name an action can address, and that a Python exception becomes the Rust
//! variant a caller can act on.
//!
//! Requires `PYTHONPATH` to include the repository root, so that
//! `sonic_platform_api.facade` imports.  `cargo test` from the crate directory
//! will not find it on its own; see generator/check.sh.

use std::ffi::CString;

use platform_api::{
    ChassisInfoCols, DeviceKey, EepromUpdate, FanDrawerInfoCols, FanInfoCols, LedColor,
    ModuleInfoCols, ModuleStatus, Number, PlatformApi, PlatformError, ThermalInfoCols, ThermalKind,
};
use platform_pyo3::Bridge;
use pyo3::ffi::c_str;
use pyo3::prelude::*;
use pyo3::types::PyModule;

/// A chassis that misbehaves the way shipped ones do: a PSU that is not
/// present, no PDBs at all, a sensor reporting 'N/A', another reporting a
/// number as a string, and a thermal with no name.
const MOCK: &std::ffi::CStr = c_str!(
    r#"
class Thermal:
    def __init__(self, name, temp, high=None, low=None):
        self._name, self._temp = name, temp
        self._high, self._low = high, low
    def get_high_threshold(self):
        return self._high
    def get_low_threshold(self):
        return self._low
    def get_name(self):
        if self._name is None:
            raise NotImplementedError
        return self._name
    def get_temperature(self):
        return self._temp
    def is_replaceable(self):
        raise NotImplementedError

class FailingThermal(Thermal):
    # An I2C read that times out.
    def get_temperature(self):
        raise OSError(5, 'Input/output error')

class Fan:
    def __init__(self, name):
        self._name = name
        self.led = None
        self.direction = 'N/A'  # FAN_DIRECTION_NOT_APPLICABLE: a value
    def get_name(self):
        return self._name
    def get_presence(self):
        return True
    def get_speed(self):
        return 50.0            # a whole number, as a float
    def get_direction(self):
        return self.direction
    def set_status_led(self, color):
        self.led = color
        return True
    def get_status_led(self):
        return self.led

class Drawer:
    def __init__(self, name, fans):
        self._name, self._fans = name, fans
    def get_name(self):
        return self._name
    def get_all_fans(self):
        return self._fans

class Psu:
    def __init__(self, name, present, thermals):
        self._name, self._present, self._thermals = name, present, thermals
    def get_name(self):
        return self._name
    def get_presence(self):
        return self._present
    def get_all_thermals(self):
        return self._thermals
    def get_all_fans(self):
        return []

class Module:
    def __init__(self, name):
        self._name = name
        self.rebooted = None
        self.oper = 'Online'
        self.lock = True
    def get_name(self):
        return self._name
    def get_type(self):
        return 'LINE-CARD'
    def get_oper_status(self):
        return self.oper
    def set_module_state_transition(self, module_name, transition_type):
        return self.lock
    def get_reboot_cause(self):
        return ('Software', 'requested')
    def is_midplane_reachable(self):
        return NotImplementedError     # the class, not a raise
    def reboot(self, reboot_type):
        self.rebooted = reboot_type
        return True
    def get_all_thermals(self):
        return []
    def get_all_psus(self):
        return []
    def get_all_fans(self):
        return []

class Chassis:
    def __init__(self):
        self.fan = Fan('fan 1')
        self.drawer = Drawer('drawer 1', [self.fan])
        self._psus = [Psu('PSU-1', True, [Thermal(None, '51')]),
                      Psu('PSU-2', False, [Thermal('hidden', 1.0)])]
        self.led = None
        self.led_answer = True
        self.module = Module('LC1')
        self.extra_thermals = []
    def fail_one_thermal(self):
        self.extra_thermals = [FailingThermal('BAD', 0)]
    def get_reboot_cause(self):
        return ('Watchdog', 'counted down')
    def get_my_slot(self):
        return NotImplementedError     # the class, not a raise
    def get_change_event(self, timeout=0):
        return (True, {'fan': {'2': '1'}, 'sfp': {'11': '0', '12': '9'}})
    def get_all_thermals(self):
        return [Thermal('ASIC', 42.5, 105, -5.0),   # int and float limits
                Thermal('CPU', 'N/A'),
                Thermal('ODD', 1.0, True)] + self.extra_thermals   # a bool where a limit belongs
    def get_all_psus(self):
        return self._psus
    def get_all_pdbs(self):
        raise NotImplementedError
    def get_all_modules(self):
        return [self.module]
    def get_all_fan_drawers(self):
        return [self.drawer]
    def is_modular_chassis(self):
        return True
    def set_status_led(self, color):
        self.led = color
        return self.led_answer
    def get_status_led(self):
        return self.led

CHASSIS = Chassis()
"#
);

/// A chassis that answers every accessor, so that every generated reader runs.
///
/// The readers are a mechanical projection of the stub, but a column name is a
/// string the bridge hands to `getattr`: a wrong one fails at run time on
/// hardware and nowhere earlier. Exercising each of them here is what turns
/// that into a test failure.
const LOADED: &std::ffi::CStr = c_str!(
    r#"
class Dev:
    def __init__(self, name, **kw):
        self._name = name
        for k, v in kw.items():
            setattr(self, '_' + k, v)
    def get_name(self):
        return self._name
    def get_presence(self):
        return True
    def get_status(self):
        return True
    def is_replaceable(self):
        return True
    def get_position_in_parent(self):
        return 1
    def get_model(self):
        return 'M'
    def get_serial(self):
        return 'S'
    def get_revision(self):
        return 'R'

class Psu(Dev):
    def get_powergood_status(self):
        return True
    def get_voltage(self):
        return 12.0
    def get_current(self):
        return 3.0
    def get_power(self):
        return 36.0
    def get_temperature(self):
        return 40.0
    def get_temperature_high_threshold(self):
        return 70
    def get_status_led(self):
        return 'green'
    def get_all_fans(self):
        return []
    def get_all_thermals(self):
        return []

class Sensor(Dev):
    def get_value(self):
        return 3300
    def get_unit(self):
        return 'mV'
    def get_high_threshold(self):
        return 3600

class Component(Dev):
    def get_description(self):
        return 'BIOS'
    def get_firmware_version(self):
        return '1.2'

class FwComponent(Component):
    # BIOS answers neither, so the not-supported path stays covered by the
    # component that does not have them; this one covers the answered path.
    def get_available_firmware_version(self, image_path):
        return '2.0 from ' + image_path
    def get_firmware_update_notification(self, image_path):
        return 'cold reboot required for ' + image_path

class Eeprom:
    # syseepromd's whole platform surface: read the bytes, hand them back to
    # the platform's own writer.  0 is success, as it is in Python.
    def __init__(self):
        self.written = None
    def read_eeprom(self):
        return b'TlvInfo'
    def update_eeprom_db(self, data):
        self.written = data
        return 0

class PcieUtil:
    # `pcie.yaml` columns, hex strings and all -- plus one malformed entry,
    # because one bad line in that file must not cost the parts list.
    def get_pcie_check(self):
        return [{'name': 'ASIC', 'bus': '05', 'dev': '1f', 'fn': '0', 'result': 'Passed'},
                {'name': 'NIC', 'bus': '06', 'dev': '00', 'fn': '1', 'result': 'Failed'},
                {'name': 'malformed'}]
    def get_pcie_aer_stats(self, bus, dev, func):
        return {'correctable': {'RxErr': '3', 'BadTLP': '0'},
                'fatal': {},
                'non_fatal': {'TLP': '1'}}

class Disk:
    def __init__(self, name):
        self._name, self.fetched = name, []
    def fetch_parse_info(self, path):
        self.fetched.append(path)
    def get_model(self):
        return 'INTEL SSDSC'
    def get_serial(self):
        return 'PHDW1'
    def get_firmware(self):
        return 'EDA7602Q'
    def get_health(self):
        return '98'
    def get_temperature(self):
        return '31'
    def get_disk_io_reads(self):
        return '100'
    def get_disk_io_writes(self):
        return '200'
    def get_reserved_blocks(self):
        return '1'
    def get_fs_io_reads(self):
        return 4242
    def get_fs_io_writes(self):
        return 2121

class StorageDevices:
    # A disk with a utility class and one without: stormond must publish both.
    def __init__(self):
        self.devices = {'sda': Disk('sda'), 'sdb': None}

class Watchdog:
    def is_armed(self):
        return True
    def get_remaining_time(self):
        return 42

class Bmc(Dev):
    def get_version(self):
        return '4.5'
    def get_eeprom(self):
        return {'Model': 'BF3'}
    # Every command answers (code, payload), and the payload is a different
    # shape in each -- which is why the escape hatch unpacks them one at a time
    # rather than by a rule.  The three shapes are all here.
    def open_session(self):
        return (0, ('opened', ('sid-1', 'tok-1')))
    def close_session(self, session_id):
        return (0, 'closed ' + session_id)
    def reset_root_password(self):
        return (0, 'reset')
    def request_bmc_reset(self, graceful):
        return (0, 'graceful' if graceful else 'hard')
    def update_firmware(self, image_path):
        return (0, ('flashed ' + image_path, ['cpld']))
    def trigger_bmc_debug_log_dump(self):
        return (0, ('task-9', 'started'))          # task id first, unlike the rest
    def get_bmc_debug_log_dump(self, task_id, filename, path):
        return (0, path + '/' + filename + ' for ' + task_id)

class Profile:
    def get_type(self):
        return 'rack'
    def get_leak_max_minor_duration_sec(self):
        return 30

class LeakSensor(Dev):
    def is_leak(self):
        return False
    def is_leak_sensor_ok(self):
        return True
    def get_leak_severity(self):
        return 'MINOR'
    def get_leak_sensor_type(self):
        return 'rope'
    def get_leak_sensor_location(self):
        return 'rear'
    def get_leak_profile(self):
        return Profile()

class UnreadableLeakSensor(LeakSensor):
    # What mlnx returns when the sysfs read fails: not a bool, and not None.
    # `liquid_cooling.py:46-57` returns the string 'N/A' from is_leak().
    def is_leak(self):
        return 'N/A'

class NarrowedDpuId:
    # What mlnx does: ChassisBase declares get_dpu_id(self, **kwargs), which a
    # zero-argument call satisfies, and SmartSwitchChassis narrows it to a
    # required positional (chassis.py:1764).
    def get_dpu_id(self, name):
        return 7

class LiquidCooling:
    def get_all_leak_sensors(self):
        return [LeakSensor('leak-1'), UnreadableLeakSensor('leak-2')]
    def get_all_profiles(self):
        return [Profile()]

class Drawer(Dev):
    def get_all_fans(self):
        return [Dev('fan-1')]
    def get_status_led(self):
        return 'green'
    def get_maximum_consumed_power(self):
        return 20.0

class Module(Dev):
    # Takes the module's name, the way ModuleBase declares it
    # (module_base.py:709) -- a zero-argument call raises, and the row is built
    # eagerly, so getting this wrong costs every other column too.
    def get_module_state_transition(self, module_name):
        return module_name == 'LC1'
    def get_type(self):
        return 'LINE-CARD'
    def get_oper_status(self):
        return 'Online'
    def get_all_asics(self):
        return [('4', '0000:05:00.0')]
    def get_system_eeprom_info(self):
        return {'0x22': 'LC'}
    def get_all_thermals(self):
        return []
    def get_all_psus(self):
        return []
    def get_all_fans(self):
        return []
    def get_reboot_cause(self):
        return ('Software', 'requested by user')
    def get_midplane_down_reason(self):
        return ('Power Loss', 'DPU power rail dropped')
    def get_all_components(self):
        return [FwComponent('LC-CPLD')]
    def get_all_voltage_sensors(self):
        return [Sensor('lc-v')]
    def get_all_current_sensors(self):
        return []

class Loaded:
    def __init__(self):
        self.watchdog = Watchdog()
        self.eeprom = Eeprom()
    # Narrowed exactly as mlnx narrows it: ChassisBase declares
    # get_dpu_id(self, **kwargs), SmartSwitchChassis takes a required
    # positional (chassis.py:1764).  The row must still be readable.
    def get_dpu_id(self, name):
        return 7
    def is_modular_chassis(self):
        return True
    def get_all_thermals(self):
        return []
    def get_all_psus(self):
        return [Psu('PSU-1')]
    def get_all_pdbs(self):
        return [Psu('PDB-1')]
    def get_all_modules(self):
        return [Module('LC1')]
    def get_all_fan_drawers(self):
        return [Drawer('D1')]
    def get_all_components(self):
        return [Component('BIOS')]
    def get_all_voltage_sensors(self):
        return [Sensor('sys-v')]
    def get_all_current_sensors(self):
        return [Sensor('sys-c')]
    def get_system_eeprom_info(self):
        return {'0x21': 'MSN4700'}
    def get_liquid_cooling(self):
        return LiquidCooling()
    def get_bmc(self):
        return Bmc('BMC')
    def get_eeprom(self):
        return self.eeprom
    def get_watchdog(self):
        return self.watchdog
    def get_reboot_cause(self):
        return ('Watchdog', 'timed out')

CHASSIS = Loaded()
PCIE = PcieUtil()
STORAGE = StorageDevices()
"#
);

/// The facade over the loaded chassis, with the two objects that do not come
/// through the chassis installed by hand.
///
/// `get_pcie_devices` and `get_storage_devices` are the two methods whose
/// backing object the escape hatch constructs itself -- `sonic_platform.pcie`
/// with a fallback to `PcieUtil`, and `StorageDevices()` walking /sys/block --
/// so a mock chassis cannot reach them. Setting the cached handle and its
/// `_tried` flag is the same seam the Python tests use (`_hatch_with_storage`).
fn loaded() -> Bridge {
    loaded_then(|_| {})
}

/// `loaded()`, with `patch` run on the storage object before the facade reads
/// it.
///
/// The fixture's objects are taken from the module before any Python runs:
/// `from_code` executes into the module of that name in place, so another
/// test thread building its own fixture would otherwise swap them out from
/// under this one.
fn loaded_then(patch: impl FnOnce(&Bound<'_, PyAny>)) -> Bridge {
    Python::attach(|py| {
        let m = PyModule::from_code(py, LOADED, c_str!("loaded.py"), c_str!("loaded")).unwrap();
        let (chassis, pcie, storage) = (
            m.getattr("CHASSIS").unwrap(),
            m.getattr("PCIE").unwrap(),
            m.getattr("STORAGE").unwrap(),
        );
        patch(&storage);
        let facade = py
            .import("sonic_platform_api.facade")
            .expect("PYTHONPATH must include the repository root")
            .getattr("PlatformApi")
            .unwrap()
            .call1((&chassis,))
            .unwrap();
        let hatch = facade.getattr("_hatch").unwrap();
        hatch.setattr("_pcie", pcie).unwrap();
        hatch.setattr("_pcie_tried", true).unwrap();
        hatch.setattr("_storage", storage).unwrap();
        hatch.setattr("_storage_tried", true).unwrap();
        Bridge::from_facade(facade.unbind())
    })
}

fn bridge() -> (Bridge, Py<PyAny>) {
    Python::attach(|py| {
        let m = PyModule::from_code(py, MOCK, c_str!("mock.py"), c_str!("mock")).unwrap();
        let chassis = m.getattr("CHASSIS").unwrap();
        let facade = py
            .import("sonic_platform_api.facade")
            .expect("PYTHONPATH must include the repository root")
            .getattr("PlatformApi")
            .unwrap()
            .call1((&chassis,))
            .unwrap();
        (Bridge::from_facade(facade.unbind()), chassis.unbind())
    })
}

#[test]
fn a_sentinel_arrives_as_absent_and_a_string_arrives_as_a_number() {
    let (api, _chassis) = bridge();
    let rows = api.get_thermals(ThermalInfoCols::ALL, &[]).unwrap();

    let asic = rows.iter().find(|r| r.name == "ASIC").unwrap();
    assert_eq!(asic.temperature, Some(Number::Float(42.5)));

    let cpu = rows.iter().find(|r| r.name == "CPU").unwrap();
    assert_eq!(cpu.temperature, None, "'N/A' is a missing reading");

    // The PSU's thermal has no name, so the facade gave it the key its
    // consumers publish, and the number it reported as a string is a number.
    let psu = rows.iter().find(|r| r.parent_name == "PSU-1").unwrap();
    assert_eq!(psu.name, "PSU-1 Thermal 1");
    assert_eq!(psu.temperature, Some(Number::Int(51)));
}

#[test]
fn an_absent_psu_and_a_platform_with_no_pdbs_are_both_quiet() {
    let (api, _chassis) = bridge();
    let rows = api.get_thermals(ThermalInfoCols::ALL, &[]).unwrap();
    assert!(rows.iter().all(|r| r.name != "hidden"));
    assert_eq!(rows.len(), 4, "chassis 3 + present PSU 1, no PDBs");
}

#[test]
fn a_field_with_a_declared_default_does_not_arrive_as_a_hole() {
    // Thermal.is_replaceable raises; the stub declares the default.
    let (api, _chassis) = bridge();
    assert!(!api.get_thermals(ThermalInfoCols::ALL, &[]).unwrap()[0].is_replaceable);
}

#[test]
fn a_whole_number_reported_as_a_float_stays_a_float() {
    // thermalctld publishes `str(speed)`: "50.0", not "50".
    let (api, _chassis) = bridge();
    assert_eq!(
        api.get_fans(FanInfoCols::ALL, false).unwrap()[0].speed_pct,
        Some(Number::Float(50.0))
    );
}

#[test]
fn a_reading_crosses_as_python_answered_it_not_as_a_guess() {
    // `-1` is how a fan says it could not read its speed, and `as u32` once
    // turned it into 0 -- a stopped fan, which is an alarm -- and NaN went
    // the same way.  thermalctld publishes `str()` of each, "-1" and "nan",
    // so each crosses as what it is.
    let (api, chassis) = bridge();
    Python::attach(|py| {
        let fan = chassis.bind(py).getattr("fan").unwrap();
        let answers = py
            .eval(c_str!("(lambda: -1, lambda: float('nan'))"), None, None)
            .unwrap();
        fan.setattr("get_speed", answers.get_item(0).unwrap())
            .unwrap();
        fan.setattr("get_target_speed", answers.get_item(1).unwrap())
            .unwrap();
    });
    let fan = &api.get_fans(FanInfoCols::ALL, false).unwrap()[0];
    assert_eq!(fan.speed_pct, Some(Number::Int(-1)), "-1 is not 0%");
    assert!(
        matches!(fan.target_speed_pct, Some(Number::Float(f)) if f.is_nan()),
        "NaN is not 0%"
    );
}

#[test]
fn fan_direction_na_crosses_as_a_value() {
    let (api, _chassis) = bridge();
    assert_eq!(
        api.get_fans(FanInfoCols::ALL, false).unwrap()[0]
            .direction
            .as_deref(),
        Some("N/A")
    );
}

/// A fan's direction reads as the platform spelled it.  PDDF's valmaps answer
/// "INTAKE" and "UNKNOWN", and accton's fan answers False when the read
/// fails; thermalctld publishes `str()` of each.  The first read as None and
/// the second failed the whole row.
#[test]
fn a_fan_direction_reads_as_the_platform_spelled_it() {
    let (api, chassis) = bridge();
    for (answer, read) in [
        ("'INTAKE'", "INTAKE"),
        ("'UNKNOWN'", "UNKNOWN"),
        ("False", "False"),
    ] {
        Python::attach(|py| {
            let v = py.eval(&CString::new(answer).unwrap(), None, None).unwrap();
            chassis
                .bind(py)
                .getattr("fan")
                .unwrap()
                .setattr("direction", v)
                .unwrap();
        });
        let fans = api.get_fans(FanInfoCols::ALL, false).unwrap();
        assert_eq!(fans[0].direction.as_deref(), Some(read), "{answer}");
    }
}

/// Every `MODULE_STATUS_*` the base class defines reads as itself.  The three
/// for provisioning were missing from `ModuleStatus`, so a module being
/// provisioned read as None -- which chassisd publishes as Offline.
#[test]
fn every_module_status_the_base_class_defines_reads_as_itself() {
    let (api, chassis) = bridge();
    for (answer, status) in [
        ("ProvisionReady", ModuleStatus::ProvisionReady),
        ("ProvisionPending", ModuleStatus::ProvisionPending),
        ("Provisioned", ModuleStatus::Provisioned),
    ] {
        Python::attach(|py| {
            chassis
                .bind(py)
                .getattr("module")
                .unwrap()
                .setattr("oper", answer)
                .unwrap();
        });
        let m = &api.get_modules(ModuleInfoCols::ALL).unwrap()[0];
        assert_eq!(m.oper_status, Some(status));
        assert_eq!(status.as_str(), answer);
    }
}

/// An action answers what the base class answers.  `set_module_state_transition`
/// answers False when another operation holds the module, and chassisd must
/// leave the DPU alone then; declared `-> None`, the False read as success.
/// The answer is read the way Python's `if not answer:` reads it, so a
/// vendor's 0 or "Executed" crosses as the bool Python saw.
#[test]
fn an_action_answers_what_the_base_class_answered() {
    let (api, chassis) = bridge();
    for (answer, read) in [
        ("True", Some(true)),
        ("False", Some(false)),
        ("None", None),
        ("0", Some(false)),
        ("'Executed'", Some(true)),
    ] {
        Python::attach(|py| {
            let v = py.eval(&CString::new(answer).unwrap(), None, None).unwrap();
            chassis
                .bind(py)
                .getattr("module")
                .unwrap()
                .setattr("lock", v)
                .unwrap();
        });
        assert_eq!(
            api.set_module_state_transition(&DeviceKey::from("modules[0]"), "recovery")
                .unwrap(),
            read,
            "{answer}"
        );
    }
}

#[test]
fn an_action_addresses_the_row_by_the_key_the_snapshot_published() {
    let (api, chassis) = bridge();
    let key = api.get_fans(FanInfoCols::ALL, false).unwrap()[0]
        .key
        .clone();
    api.set_fan_led(&key, LedColor::Amber).unwrap();

    Python::attach(|py| {
        let led = chassis
            .bind(py)
            .getattr("fan")
            .unwrap()
            .getattr("led")
            .unwrap();
        assert_eq!(led.extract::<String>().unwrap(), "amber");
    });
}

#[test]
fn an_unknown_key_is_not_found_rather_than_a_backend_failure() {
    let (api, _chassis) = bridge();
    match api.set_fan_led(&DeviceKey::from("nope"), LedColor::Red) {
        Err(PlatformError::NotFound(_)) => {}
        other => panic!("expected NotFound, got {other:?}"),
    }
}

#[test]
fn a_vendors_own_key_error_is_a_backend_failure_and_not_not_found() {
    // A KeyError out of a vendor's getter is a dictionary miss in its own
    // tables, not a key of ours that led nowhere.
    let (api, chassis) = bridge();
    Python::attach(|py| {
        let fan = chassis.bind(py).getattr("fan").unwrap();
        let picky = py
            .eval(c_str!("lambda color: {}[color]"), None, None)
            .unwrap();
        fan.setattr("set_status_led", picky).unwrap();
    });
    match api.set_fan_led(&DeviceKey::from("fan_drawers[0]/fans[0]"), LedColor::Red) {
        Err(PlatformError::Backend(what)) => assert_eq!(what, "'red'"),
        other => panic!("expected Backend, got {other:?}"),
    }
}

#[test]
fn a_thermal_that_fails_crosses_as_a_row_saying_why() {
    let (api, chassis) = bridge();
    Python::attach(|py| {
        chassis.bind(py).call_method0("fail_one_thermal").unwrap();
    });
    let rows = api.get_thermals(ThermalInfoCols::ALL, &[]).unwrap();
    let bad = rows.iter().find(|r| r.name == "BAD").unwrap();
    assert_eq!(bad.temperature, None);
    assert_eq!(bad.error.as_deref(), Some("[Errno 5] Input/output error"));
    assert_eq!(
        bad.error_repr.as_deref(),
        Some("OSError(5, 'Input/output error')")
    );
    assert_eq!(bad.error_column.as_deref(), Some("temperature"));
    let asic = rows.iter().find(|r| r.name == "ASIC").unwrap();
    assert_eq!(
        (asic.temperature, asic.error.as_deref()),
        (Some(Number::Float(42.5)), None)
    );
    assert_eq!(asic.error_column, None);
}

/// psud's way, which `absorb` asks for: a getter that raises costs its own
/// column, the row is read on, and no error is set.
#[test]
fn an_absorbed_failure_costs_one_column_and_sets_no_error() {
    let (api, chassis) = bridge();
    Python::attach(|py| {
        let fan = chassis.bind(py).getattr("fan").unwrap();
        let boom = py.eval(c_str!("lambda: 1 / 0"), None, None).unwrap();
        fan.setattr("get_speed", boom).unwrap();
    });
    let fan = api.get_fans(FanInfoCols::ALL, true).unwrap().remove(0);
    assert_eq!(fan.speed_pct, None);
    assert_eq!(fan.direction.as_deref(), Some("N/A"), "the rest is read");
    assert_eq!((fan.error, fan.error_column), (None, None));
    let fan = api.get_fans(FanInfoCols::ALL, false).unwrap().remove(0);
    assert_eq!(
        fan.error_column.as_deref(),
        Some("speed_pct"),
        "per row otherwise"
    );
}

/// An absent fan is not asked for its speed, as thermalctld does not ask
/// (thermalctld:471-478): one whose speed would raise is a row with no
/// error.  Absorbing -- psud's way -- it is asked, and the raise absorbed.
#[test]
fn an_absent_fan_is_asked_its_speed_only_when_absorbing() {
    let (api, chassis) = bridge();
    Python::attach(|py| {
        let fan = chassis.bind(py).getattr("fan").unwrap();
        let answers = py
            .eval(c_str!("(lambda: False, lambda: 1 / 0)"), None, None)
            .unwrap();
        fan.setattr("get_presence", answers.get_item(0).unwrap())
            .unwrap();
        fan.setattr("get_speed", answers.get_item(1).unwrap())
            .unwrap();
    });
    let fan = api.get_fans(FanInfoCols::ALL, false).unwrap().remove(0);
    assert_eq!((fan.presence, fan.speed_pct), (false, None));
    assert_eq!((fan.error, fan.error_column), (None, None));
    assert_eq!(fan.direction, None, "not asked of an absent fan");
    let fan = api.get_fans(FanInfoCols::ALL, true).unwrap().remove(0);
    assert_eq!(fan.speed_pct, None);
    assert_eq!(
        fan.direction.as_deref(),
        Some("N/A"),
        "asked when absorbing"
    );
}

/// A reading crosses as the side of `Union[int, float]` it was answered on:
/// thermalctld publishes `str(temperature)`, and 41 is "41".
#[test]
fn an_integral_reading_crosses_as_an_int() {
    let (api, chassis) = bridge();
    Python::attach(|py| {
        let chassis = chassis.bind(py);
        let module: String = chassis
            .getattr("__class__")
            .and_then(|c| c.getattr("__module__"))
            .and_then(|m| m.extract())
            .unwrap();
        let thermal = py
            .import(module.as_str())
            .and_then(|m| m.getattr("Thermal"))
            .and_then(|t| t.call1(("INT", 41)))
            .unwrap();
        chassis.setattr("extra_thermals", vec![thermal]).unwrap();
    });
    let rows = api.get_thermals(ThermalInfoCols::ALL, &[]).unwrap();
    let int = rows.iter().find(|r| r.name == "INT").unwrap();
    assert_eq!(int.temperature, Some(Number::Int(41)));
}

#[test]
fn a_thermal_says_where_it_is_and_a_skipped_one_is_read_in_part() {
    let (api, _chassis) = bridge();
    let rows = api
        .get_thermals(ThermalInfoCols::ALL, &[DeviceKey::from("thermals[0]")])
        .unwrap();
    let got: Vec<_> = rows
        .iter()
        .map(|r| {
            (
                r.name.as_str(),
                r.kind,
                r.key.as_str(),
                r.parent_key.as_ref().map(DeviceKey::as_str),
            )
        })
        .collect();
    assert_eq!(
        got,
        [
            ("ASIC", ThermalKind::Chassis, "thermals[0]", None),
            ("CPU", ThermalKind::Chassis, "thermals[1]", None),
            ("ODD", ThermalKind::Chassis, "thermals[2]", None),
            (
                "PSU-1 Thermal 1",
                ThermalKind::Psu,
                "psus[0]/thermals[0]",
                Some("psus[0]")
            ),
        ]
    );
    // The skipped one has its name and nothing it would have to read for.
    assert_eq!((rows[0].temperature, rows[0].high_threshold), (None, None));
    assert_eq!(rows[3].temperature, Some(Number::Int(51)));
}

#[test]
fn something_the_platform_does_not_implement_is_not_supported() {
    // The mock has no set_speed on its fan, so the facade raises
    // NotImplementedError; a caller must be able to tell that from a fault.
    let (api, _chassis) = bridge();
    let key = api.get_fans(FanInfoCols::ALL, false).unwrap()[0]
        .key
        .clone();
    match api.set_fan_speed(&key, 30) {
        Err(PlatformError::NotSupported(_)) => {}
        other => panic!("expected NotSupported, got {other:?}"),
    }
}

#[test]
fn a_chassis_level_action_needs_no_row() {
    let (api, chassis) = bridge();
    api.set_chassis_led("green").unwrap();
    Python::attach(|py| {
        let led = chassis.bind(py).getattr("led").unwrap();
        assert_eq!(led.extract::<String>().unwrap(), "green");
    });
}

/// healthd takes the system LED colour from the platform's
/// system_health_monitoring_config.json, and vendors write their own there.
/// It crosses as given, and so does `set_status_led`'s answer, so healthd can
/// log a set that failed.  A platform that answers nothing is not a failure.
#[test]
fn the_chassis_led_takes_a_vendor_colour_and_answers_whether_it_took() {
    let (api, chassis) = bridge();
    assert_eq!(api.set_chassis_led("amber_blink").unwrap(), Some(true));
    Python::attach(|py| {
        let led = chassis.bind(py).getattr("led").unwrap();
        assert_eq!(led.extract::<String>().unwrap(), "amber_blink");
        chassis.bind(py).setattr("led_answer", false).unwrap();
    });
    assert_eq!(api.set_chassis_led("red").unwrap(), Some(false));
    Python::attach(|py| chassis.bind(py).setattr("led_answer", py.None()).unwrap());
    assert_eq!(api.set_chassis_led("red").unwrap(), None);
}

/// An LED reads as the colour the platform answered.  mlnx answers "orange"
/// and "green_blink", which are not among the four `LedColor` names, and the
/// Python daemons publish them as they are; dropping them to None would
/// publish "N/A" instead.
#[test]
fn an_led_reads_as_the_colour_the_platform_answered() {
    let (api, chassis) = bridge();
    api.set_chassis_led("green_blink").unwrap();
    Python::attach(|py| {
        let fan = chassis.bind(py).getattr("fan").unwrap();
        fan.setattr("led", "orange").unwrap();
    });
    let info = api.get_chassis_info(ChassisInfoCols::ALL).unwrap();
    assert_eq!(info.status_led.as_deref(), Some("green_blink"));
    let fans = api.get_fans(FanInfoCols::ALL, false).unwrap();
    let fan = fans.iter().find(|f| f.name == "fan 1").unwrap();
    assert_eq!(fan.status_led.as_deref(), Some("orange"));
}

#[test]
fn a_platform_without_a_thermal_manager_is_quiet() {
    let (api, _chassis) = bridge();
    api.tm_initialize().unwrap();
    api.tm_run_policy().unwrap();
    assert_eq!(api.tm_get_interval().unwrap(), None);
    api.tm_stop().unwrap();
    api.tm_deinitialize().unwrap();
}

/// thermalctld's signal handler stops the manager the moment SIGTERM arrives
/// (thermalctld:1610-1612); `deinitialize()` comes later, from `deinit()`.
#[test]
fn tm_stop_stops_the_manager_and_nothing_else() {
    const MANAGER: &std::ffi::CStr = c_str!(
        "CALLS = []\n\
         class Manager:\n\
         \x20   @classmethod\n\
         \x20   def stop(cls): CALLS.append('stop')\n\
         \x20   @classmethod\n\
         \x20   def deinitialize(cls): CALLS.append('deinitialize')\n\
         class Chassis:\n\
         \x20   def get_thermal_manager(self): return Manager\n"
    );
    let (api, calls) = Python::attach(|py| {
        let m = PyModule::from_code(py, MANAGER, c_str!("tm.py"), c_str!("tm_stop_mock")).unwrap();
        let chassis = m.getattr("Chassis").unwrap().call0().unwrap();
        let facade = py
            .import("sonic_platform_api.facade")
            .unwrap()
            .getattr("PlatformApi")
            .unwrap()
            .call1((chassis,))
            .unwrap();
        (
            Bridge::from_facade(facade.unbind()),
            m.getattr("CALLS").unwrap().unbind(),
        )
    });
    api.tm_stop().unwrap();
    let seen: Vec<String> = Python::attach(|py| calls.bind(py).extract().unwrap());
    assert_eq!(seen, vec!["stop".to_string()]);
}

#[test]
fn the_chassis_crosses_as_one_row() {
    let (api, _chassis) = bridge();
    let info = api.get_chassis_info(ChassisInfoCols::ALL).unwrap();
    assert_eq!(info.reboot_cause.as_deref(), Some("Watchdog"));
    assert_eq!(info.reboot_cause_detail.as_deref(), Some("counted down"));
    assert!(info.is_modular_chassis);
    assert!(!info.is_smartswitch, "a predicate nobody answered is a no");
}

#[test]
fn returning_the_exception_class_crosses_as_absent() {
    // Five base-class methods `return NotImplementedError` rather than
    // raising it.  It is truthy, so an unguarded bridge would publish it.
    let (api, _chassis) = bridge();
    assert_eq!(
        api.get_chassis_info(ChassisInfoCols::ALL).unwrap().my_slot,
        None
    );
    assert_eq!(
        api.get_modules(ModuleInfoCols::ALL).unwrap()[0].is_midplane_reachable,
        None
    );
}

#[test]
fn a_module_carries_the_strings_the_base_class_defines() {
    use platform_api::{ModuleStatus, ModuleType};
    let (api, _chassis) = bridge();
    let m = &api.get_modules(ModuleInfoCols::ALL).unwrap()[0];
    assert_eq!(m.name, "LC1");
    assert_eq!(m.r#type, Some(ModuleType::LineCard));
    assert_eq!(m.oper_status, Some(ModuleStatus::Online));
}

#[test]
fn a_module_action_reaches_the_module() {
    let (api, chassis) = bridge();
    api.reboot_module(&DeviceKey::from("modules[0]"), "DPU")
        .unwrap();
    Python::attach(|py| {
        let v = chassis
            .bind(py)
            .getattr("module")
            .unwrap()
            .getattr("rebooted")
            .unwrap();
        assert_eq!(v.extract::<String>().unwrap(), "DPU");
    });
}

#[test]
fn a_two_level_mapping_crosses_as_rows() {
    use platform_api::ChangeEventKind;
    let (api, _chassis) = bridge();
    let batch = api.get_change_event(100).unwrap();
    assert!(batch.ok);
    let mut seen: Vec<_> = batch
        .events
        .iter()
        .map(|e| (e.device_type.as_str(), e.device_id.as_str(), e.kind))
        .collect();
    seen.sort();
    assert_eq!(
        seen,
        vec![
            ("fan", "2", Some(ChangeEventKind::Inserted)),
            ("sfp", "11", Some(ChangeEventKind::Removed)),
            // A status outside the seven documented ones keeps its raw value
            // and names no kind.
            ("sfp", "12", None),
        ]
    );
    assert_eq!(
        batch
            .events
            .iter()
            .find(|e| e.device_id == "12")
            .unwrap()
            .status,
        "9"
    );
}

#[test]
fn a_limit_keeps_the_side_of_the_union_it_arrived_on() {
    use platform_api::Threshold;
    // `show platform temperature` reads these back as strings, so 105 and
    // 105.0 are different answers and the boundary must not rewrite one.
    let (api, _chassis) = bridge();
    let rows = api.get_thermals(ThermalInfoCols::ALL, &[]).unwrap();
    let asic = rows.iter().find(|r| r.name == "ASIC").unwrap();
    assert_eq!(asic.high_threshold, Some(Threshold::Int(105)));
    assert_eq!(asic.low_threshold, Some(Threshold::Float(-5.0)));
    let cpu = rows.iter().find(|r| r.name == "CPU").unwrap();
    assert_eq!(cpu.high_threshold, None);
}

#[test]
fn a_bool_is_not_a_limit() {
    // bool is a subclass of int in Python, so `isinstance(True, int)` holds and
    // an unguarded reader would publish the threshold 1. The facade drops it
    // first -- a flag where a number is declared is bad data, not the number
    // one -- so what crosses is absence. The bridge keeps its own guard for a
    // caller that wired it to something other than the generated facade.
    let (api, _chassis) = bridge();
    let rows = api.get_thermals(ThermalInfoCols::ALL, &[]).unwrap();
    let odd = rows.iter().find(|r| r.name == "ODD").unwrap();
    assert_eq!(odd.high_threshold, None);
}

// -- every generated reader, against a chassis that answers ----------------

#[test]
fn every_row_type_crosses() {
    use platform_api::{PowerEntityKind, SensorKind};
    let api = loaded();

    let psus = api.get_psus().unwrap();
    assert_eq!(
        psus.iter()
            .map(|p| (p.name.as_str(), p.kind))
            .collect::<Vec<_>>(),
        vec![
            ("PSU-1", PowerEntityKind::Psu),
            ("PDB-1", PowerEntityKind::Pdb)
        ]
    );
    assert_eq!(psus[0].voltage, Some(Number::Float(12.0)));
    assert!(psus[0].power_good);

    let sensors = api.get_sensors().unwrap();
    assert_eq!(
        sensors
            .iter()
            .map(|s| (s.name.as_str(), s.kind))
            .collect::<Vec<_>>(),
        vec![
            ("sys-v", SensorKind::Voltage),
            ("lc-v", SensorKind::Voltage),
            ("sys-c", SensorKind::Current),
        ]
    );
    assert_eq!(sensors[0].unit.as_deref(), Some("mV"));

    let components = api.get_components().unwrap();
    assert_eq!(
        components
            .iter()
            .map(|c| c.name.as_str())
            .collect::<Vec<_>>(),
        vec!["BIOS", "LC-CPLD"]
    );
    assert_eq!(components[0].firmware_version.as_deref(), Some("1.2"));

    let drawers = api.get_fan_drawers(FanDrawerInfoCols::ALL).unwrap();
    assert_eq!(drawers[0].name, "D1");
    assert_eq!(drawers[0].maximum_consumed_power, Some(Number::Float(20.0)));

    let eeprom = api.get_eeprom().unwrap();
    assert_eq!(
        eeprom
            .iter()
            .map(|e| (e.source.as_str(), e.code.as_str()))
            .collect::<Vec<_>>(),
        vec![("chassis", "0x21"), ("module", "0x22"), ("bmc", "Model")]
    );

    let bmcs = api.get_bmcs().unwrap();
    assert_eq!(bmcs.len(), 1);
    assert_eq!(bmcs[0].version.as_deref(), Some("4.5"));

    let watchdogs = api.get_watchdogs().unwrap();
    assert_eq!(
        (watchdogs[0].is_armed, watchdogs[0].remaining_time),
        (Some(true), Some(42))
    );

    let asics = api.get_asics().unwrap();
    assert_eq!(
        (asics[0].asic_id.as_str(), asics[0].pci_address.as_deref()),
        ("4", Some("0000:05:00.0"))
    );
}

#[test]
fn a_dry_leak_sensor_keeps_profile_columns_unread() {
    use platform_api::LeakSeverity;
    let api = loaded();

    let profiles = api.get_leak_profiles().unwrap();
    assert_eq!(
        (
            profiles[0].r#type.as_str(),
            profiles[0].max_minor_duration_sec
        ),
        ("rack", Some(30))
    );

    let sensors = api.get_leak_sensors().unwrap();
    let s = &sensors[0];
    assert_eq!(s.name, "leak-1");
    assert_eq!((s.is_leak, s.is_ok), (Some(false), Some(true)));
    assert_eq!(s.severity, Some(LeakSeverity::Minor));
    assert_eq!(s.sensor_type.as_deref(), Some("rope"));
    assert_eq!(s.profile_type, None);
    assert_eq!(s.profile_max_minor_duration_sec, None);
}

#[test]
fn an_active_minor_leak_reaches_through_its_current_profile() {
    let code = std::ffi::CString::new(LOADED.to_str().unwrap().replacen(
        "def is_leak(self):\n        return False",
        "def is_leak(self):\n        return True",
        1,
    ))
    .unwrap();
    let api = Python::attach(|py| {
        let module = PyModule::from_code(
            py,
            code.as_c_str(),
            c_str!("loaded_leaking.py"),
            c_str!("loaded_leaking"),
        )
        .unwrap();
        let facade = py
            .import("sonic_platform_api.facade")
            .unwrap()
            .getattr("PlatformApi")
            .unwrap()
            .call1((module.getattr("CHASSIS").unwrap(),))
            .unwrap();
        Bridge::from_facade(facade.unbind())
    });
    let sensors = api.get_leak_sensors().unwrap();
    assert_eq!(sensors[0].is_leak, Some(true));
    assert_eq!(sensors[0].profile_type.as_deref(), Some("rack"));
    assert_eq!(sensors[0].profile_max_minor_duration_sec, Some(30));
}

#[test]
fn a_getter_that_takes_the_devices_name_is_given_it() {
    // `ModuleBase.get_module_state_transition(module_name)` requires the name.
    // Declared as a plain column the generated call passed nothing, raised, and
    // took the whole ModuleInfo row with it: on a SmartSwitch chassisd logged
    // "Failed to read the modules" every cycle and published no midplane table.
    // The fixture answers true only for its own name, so a stub that passed the
    // wrong string -- or none -- would not satisfy this.
    let api = loaded();
    let modules = api
        .get_modules(ModuleInfoCols::ALL)
        .expect("the row must be readable");
    let m = modules.iter().find(|m| m.name == "LC1").expect("LC1");
    assert_eq!(
        m.state_transition,
        Some(true),
        "the getter must receive this module's own name"
    );
}

#[test]
fn an_addressed_transition_read_passes_the_modules_own_name() {
    let api = loaded();
    assert_eq!(
        api.get_module_state_transition(&DeviceKey::from("modules[0]"))
            .unwrap(),
        Some(true)
    );
}

#[test]
fn transition_actions_skip_nameless_modules_and_preserve_optional_answers() {
    let code = CString::new(
        r#"
CALLS = []
class Module:
    def __init__(self, name_kind, value):
        self.name_kind, self.value = name_kind, value
    def get_name(self):
        if self.name_kind == 'unsupported': raise NotImplementedError
        return None if self.name_kind == 'none' else 'DPU0'
    def get_module_state_transition(self, name):
        CALLS.append(('get', name)); return self.value
    def set_module_state_transition(self, name, transition):
        CALLS.append(('set', name)); return self.value
    def clear_module_state_transition(self, name):
        CALLS.append(('clear', name)); return self.value
class Chassis:
    def __init__(self, module): self.module = module
    def get_all_modules(self): return [self.module]
"#,
    )
    .unwrap();
    for name_kind in ["none", "unsupported", "present"] {
        for value in [None, Some(false), Some(true)] {
            let (api, calls) = Python::attach(|py| {
                let module = PyModule::from_code(
                    py,
                    &code,
                    c_str!("transition.py"),
                    c_str!("transition_regression"),
                )
                .unwrap();
                let device = module
                    .getattr("Module")
                    .unwrap()
                    .call1((name_kind, value))
                    .unwrap();
                let chassis = module.getattr("Chassis").unwrap().call1((device,)).unwrap();
                let facade = py
                    .import("sonic_platform_api.facade")
                    .unwrap()
                    .getattr("PlatformApi")
                    .unwrap()
                    .call1((chassis,))
                    .unwrap();
                (
                    Bridge::from_facade(facade.unbind()),
                    module.getattr("CALLS").unwrap().unbind(),
                )
            });
            let key = DeviceKey::from("modules[0]");
            let expected = if name_kind == "present" { value } else { None };
            assert_eq!(api.get_module_state_transition(&key), Ok(expected));
            assert_eq!(
                api.set_module_state_transition(&key, "recovery"),
                Ok(expected)
            );
            assert_eq!(api.clear_module_state_transition(&key), Ok(expected));
            let calls: Vec<(String, String)> =
                Python::attach(|py| calls.bind(py).extract().unwrap());
            let expected_calls: Vec<(String, String)> = if name_kind == "present" {
                ["get", "set", "clear"]
                    .into_iter()
                    .map(|method| (method.into(), "DPU0".into()))
                    .collect()
            } else {
                Vec::new()
            };
            assert_eq!(calls, expected_calls);
        }
    }
}

#[test]
fn a_narrowed_getter_costs_its_own_column_and_not_the_row() {
    // The failure this guards against is not a missing number: it is that one
    // vendor-narrowed signature raised TypeError while the row was being built
    // eagerly, so `get_chassis_info()` returned Err, and chassisd -- reading
    // that as "no chassis info" -- exited "not supported" on a SmartSwitch
    // with four live DPUs, silently.  The column may be absent; the row may
    // not be.
    let api = loaded();
    let info = api
        .get_chassis_info(ChassisInfoCols::ALL)
        .expect("the row must survive a narrowed getter");
    assert_eq!(info.dpu_id, None, "a narrowed signature reads as absent");
    assert!(
        info.is_modular_chassis,
        "the rest of the row is still readable"
    );
}

#[test]
fn a_leak_sensor_that_cannot_be_read_reports_leaking() {
    // The dangerous direction, and the one a strict bool extraction gets wrong.
    //
    // `is_leak()` is declared bool but mlnx answers the string 'N/A' when the
    // sysfs read fails, and the Python daemon's `if sensor_is_leak:`
    // (thermalctld:676) therefore treats it as leaking.  Normalising the
    // sentinel to None instead -- which reads as the obvious thing to do -- put
    // `leaking=No` and `device_leak_status=None` in STATE_DB for a switch whose
    // leak sensor had failed, so bmcctld never saw the CRITICAL it cuts power
    // on.  Measured on hardware against the Python daemon on the same box.
    let api = loaded();
    let sensors = api.get_leak_sensors().unwrap();
    let faulty = sensors
        .iter()
        .find(|s| s.name == "leak-2")
        .expect("leak-2 row");
    assert_eq!(
        faulty.is_leak,
        Some(true),
        "'N/A' must not read as 'not leaking'"
    );
}

#[test]
fn the_chassis_row_carries_what_the_platform_answered() {
    let api = loaded();
    let info = api.get_chassis_info(ChassisInfoCols::ALL).unwrap();
    assert!(info.is_modular_chassis);
    assert_eq!(info.reboot_cause.as_deref(), Some("Watchdog"));
    assert_eq!(info.reboot_cause_detail.as_deref(), Some("timed out"));
}

#[test]
fn a_component_firmware_query_crosses_with_its_argument() {
    let api = loaded();
    // BIOS has no such method, so this is the not-supported path -- which is
    // the one a caller has to be able to tell from a real answer.
    match api.get_available_firmware_version(&DeviceKey::from("components[0]"), "/tmp/fw.bin") {
        Err(PlatformError::NotSupported(_)) => {}
        other => panic!("expected NotSupported, got {other:?}"),
    }
    // LC-CPLD answers, and the answer must carry the path that was asked
    // about: the image path is the second argument of a two-argument call, and
    // a bridge that dropped it would still compile and still return a string.
    assert_eq!(
        api.get_available_firmware_version(
            &DeviceKey::from("modules[0]/components[0]"),
            "/tmp/fw.bin"
        )
        .unwrap()
        .as_deref(),
        Some("2.0 from /tmp/fw.bin")
    );
    assert_eq!(
        api.get_firmware_update_notification(
            &DeviceKey::from("modules[0]/components[0]"),
            "/tmp/fw.bin"
        )
        .unwrap()
        .as_deref(),
        Some("cold reboot required for /tmp/fw.bin")
    );
}

#[test]
fn a_module_is_asked_for_its_reboot_cause_by_key() {
    // Deliberately not a column of ModuleInfo: on Mellanox this getter logs a
    // NOTICE per call (`module.py:477,482`), so as a column it wrote 358 lines
    // where Python wrote 20. It is a method, and a method has to be handed the
    // module's key.
    let api = loaded();
    let rc = api
        .get_module_reboot_cause(&DeviceKey::from("modules[0]"))
        .unwrap();
    // Both halves, from the one call.  Carrying only the cause is bug 14: the
    // detail is what the record's `comment` publishes, and dropping it wrote
    // `N/A` where the Python daemon wrote the reason.
    assert_eq!(rc.cause.as_deref(), Some("Software"));
    assert_eq!(rc.detail.as_deref(), Some("requested by user"));
}

#[test]
fn a_module_is_asked_why_its_midplane_went_down_by_key() {
    // Asked when a DPU's midplane drops without a planned transition, the way
    // the reboot cause is asked when it restarts; one call fills both halves.
    let api = loaded();
    let why = api
        .get_module_midplane_down_reason(&DeviceKey::from("modules[0]"))
        .unwrap();
    assert_eq!(why.reason.as_deref(), Some("Power Loss"));
    assert_eq!(why.detail.as_deref(), Some("DPU power rail dropped"));
}

#[test]
fn a_midplane_reason_for_a_module_nobody_has_is_not_found() {
    // The facade raises for a key no row has, and the bridge carries that
    // across as NotFound -- the case chassisd has to tell from a platform
    // that simply has no answer.
    let api = loaded();
    match api.get_module_midplane_down_reason(&DeviceKey::from("modules[9]")) {
        Err(PlatformError::NotFound(_)) => {}
        other => panic!("expected NotFound, got {other:?}"),
    }
}

#[test]
fn the_platform_writes_its_own_eeprom_table() {
    // syseepromd does not publish EEPROM_INFO itself -- `update_eeprom_db()`
    // does, and it needs the bytes `read_eeprom()` returned. The pair crosses
    // as one call so the raw image never has to.
    let api = loaded();
    assert_eq!(
        api.eeprom_update_db().unwrap(),
        EepromUpdate::Updated,
        "0 from the platform is success"
    );
}

#[test]
fn the_pcie_parts_list_survives_one_malformed_entry() {
    let api = loaded();
    let rows = api.get_pcie_devices().unwrap();
    assert_eq!(
        rows.iter()
            .map(|d| (d.name.as_str(), d.bus, d.dev, d.r#fn, d.present))
            .collect::<Vec<_>>(),
        vec![("ASIC", 5, 31, 0, true), ("NIC", 6, 0, 1, false)],
        "hex strings are parsed as hex, 'Passed' is the only present, and the \
         entry with no bus is dropped without taking the others with it"
    );
}

#[test]
fn aer_counters_arrive_flattened_out_of_their_severities() {
    let api = loaded();
    let mut rows = api.get_pcie_aer_stats(5, 31, 0).unwrap();
    rows.sort_by(|a, b| (&a.severity, &a.field).cmp(&(&b.severity, &b.field)));
    assert_eq!(
        rows.iter()
            .map(|r| (r.severity.as_str(), r.field.as_str(), r.value.as_str()))
            .collect::<Vec<_>>(),
        vec![
            ("correctable", "BadTLP", "0"),
            ("correctable", "RxErr", "3"),
            ("non_fatal", "TLP", "1"),
        ],
        "a severity with no counters contributes no rows"
    );
}

#[test]
fn a_disk_with_no_utility_class_is_still_a_row() {
    // Dropping it would make a switch with an unreadable disk look like a
    // switch without one, and STORAGE_INFO is the only place that shows.
    let api = loaded();
    let rows = api.get_storage_devices().unwrap();
    assert_eq!(
        rows.iter()
            .map(|d| (d.name.as_str(), d.available))
            .collect::<Vec<_>>(),
        vec![("sda", true), ("sdb", false)]
    );
    let sda = &rows[0];
    assert_eq!(sda.firmware, "EDA7602Q");
    assert_eq!(sda.health, "98");
    // The two counters cross as numbers where the readings cross as text,
    // because stormond does arithmetic on these and on none of the others.
    assert_eq!(
        (sda.fs_io_reads, sda.fs_io_writes),
        (Some(4242), Some(2121))
    );
    assert_eq!(rows[1].model, "N/A");
    assert_eq!(rows[1].fs_io_reads, None);
}

/// A counter is read exactly, not through f64: 2^53 + 1 crossed as 2^53, and
/// `i64::MAX`, which the column holds, as no reading at all.
#[test]
fn a_counter_past_what_a_float_holds_crosses_exactly() {
    let api = loaded_then(|storage| {
        let disk = storage.getattr("devices").unwrap().get_item("sda").unwrap();
        let py = storage.py();
        let reads = py.eval(c_str!("lambda: 2 ** 53 + 1"), None, None).unwrap();
        let writes = py.eval(c_str!("lambda: 2 ** 63 - 1"), None, None).unwrap();
        disk.setattr("get_fs_io_reads", reads).unwrap();
        disk.setattr("get_fs_io_writes", writes).unwrap();
    });
    let sda = &api.get_storage_devices().unwrap()[0];
    assert_eq!(sda.fs_io_reads, Some(9_007_199_254_740_993));
    assert_eq!(sda.fs_io_writes, Some(i64::MAX));
}

#[test]
fn every_bmc_command_unpacks_its_own_payload_shape() {
    // Three shapes: (code, message), (code, (message, credentials)) and
    // (code, (task_id, message)) -- task id first in that last one. Unpacking
    // any of them with another's rule yields a row that is the wrong way round
    // and still type-checks.
    let api = loaded();

    let open = api.bmc_open_session().unwrap();
    assert_eq!(open.code, 0);
    assert_eq!(open.message.as_deref(), Some("opened"));
    assert_eq!(
        (open.session_id.as_deref(), open.token.as_deref()),
        (Some("sid-1"), Some("tok-1"))
    );
    // A credential: the row carries it and a log line of the row does not.
    let shown = format!("{open:?}");
    assert!(!shown.contains("tok-1"), "{shown}");
    assert!(shown.contains(r#"token: Some("<redacted>")"#), "{shown}");
    assert!(shown.contains(r#"session_id: Some("sid-1")"#), "{shown}");

    assert_eq!(
        api.bmc_close_session("sid-1").unwrap().message.as_deref(),
        Some("closed sid-1")
    );
    assert_eq!(
        api.bmc_reset_root_password().unwrap().message.as_deref(),
        Some("reset")
    );
    assert_eq!(
        api.bmc_reset(true).unwrap().message.as_deref(),
        Some("graceful")
    );
    assert_eq!(
        api.bmc_update_firmware("/tmp/bmc.fwpkg")
            .unwrap()
            .message
            .as_deref(),
        Some("flashed /tmp/bmc.fwpkg"),
        "the component list beside the message is not the message"
    );

    let dump = api.bmc_trigger_debug_log_dump().unwrap();
    assert_eq!(
        (dump.task_id.as_deref(), dump.message.as_deref()),
        (Some("task-9"), Some("started"))
    );
    assert_eq!(
        api.bmc_get_debug_log_dump("task-9", "d.tar", "/tmp")
            .unwrap()
            .message
            .as_deref(),
        Some("/tmp/d.tar for task-9")
    );
}

// -- every action, and what it marshals ------------------------------------
//
// The method names cannot mismatch: both sides come from the one stub. What
// can go wrong is the marshalling -- an enum that crossed as a Debug string, a
// limit that lost which side of the union it was on, a bool that arrived as 1.

const RECORDER: &std::ffi::CStr = c_str!(
    r#"
class Rec:
    def __init__(self, name):
        self._name = name
        self.calls = []
    def get_name(self):
        return self._name
    def get_presence(self):
        return True
    def reset(self):
        # The row builders call every getter on the way past; an assertion
        # about an action wants only what happened after it was made.
        self.calls = []
    def __getattr__(self, attr):
        if attr.startswith('_') or attr.startswith('get_all') or attr == 'reset':
            raise AttributeError(attr)
        def call(*args):
            self.calls.append((attr, args))
            return True
        return call

class Psu(Rec):
    # The catch-all answers True, which is not a colour; this one is read back
    # as one, so it has to answer like a platform -- mlnx's own colour.
    def get_status_master_led(self):
        self.calls.append(('get_status_master_led', ()))
        return 'orange'

class Chassis(Rec):
    def __init__(self):
        Rec.__init__(self, 'chassis 1')
        self.fan = Rec('fan-1')
        self.drawer = Rec('D1')
        self.psu = Psu('P1')
        self.module = Rec('M1')
        self.component = Rec('C1')
        self.sensor = Rec('v1')
        self.watchdog = Rec('wd')
        self.sed = Rec('sed')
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
        for k in ('get_all_fans', 'get_all_thermals', 'get_all_psus',
                  'get_all_components', 'get_all_voltage_sensors',
                  'get_all_current_sensors'):
            setattr(self.module, k, lambda: [])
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

CHASSIS = Chassis()
"#
);

fn recorder() -> (Bridge, Py<PyAny>) {
    Python::attach(|py| {
        let m = PyModule::from_code(py, RECORDER, c_str!("rec.py"), c_str!("rec")).unwrap();
        let chassis = m.getattr("CHASSIS").unwrap();
        let facade = py
            .import("sonic_platform_api.facade")
            .unwrap()
            .getattr("PlatformApi")
            .unwrap()
            .call1((&chassis,))
            .unwrap();
        (Bridge::from_facade(facade.unbind()), chassis.unbind())
    })
}

/// What the named device recorded, keeping only the methods asked for.
///
/// Filtered rather than reset: an action finds its row by walking the same
/// plan the snapshot walks, so every getter on the way past is recorded from
/// inside the very call being asserted on.
fn calls(chassis: &Py<PyAny>, device: &str, keep: &[&str]) -> Vec<(String, String)> {
    Python::attach(|py| {
        // "chassis" is the object itself; anything else is one of its devices.
        // Rec.__getattr__ answers a callable for any name it does not have, so
        // reaching for a device that is not there would silently yield one.
        let dev = if device == "chassis" {
            chassis.bind(py).clone()
        } else {
            chassis.bind(py).getattr(device).unwrap()
        };
        dev.getattr("calls")
            .unwrap()
            .try_iter()
            .unwrap()
            .map(|c| {
                let c = c.unwrap();
                (
                    c.get_item(0).unwrap().extract::<String>().unwrap(),
                    c.get_item(1).unwrap().repr().unwrap().to_string(),
                )
            })
            .filter(|(m, _): &(String, String)| keep.contains(&m.as_str()))
            .collect()
    })
}

#[test]
fn every_action_crosses_and_marshals_what_it_was_given() {
    use platform_api::{LedColor, Threshold};
    let (api, chassis) = recorder();

    api.set_fan_led(&DeviceKey::from("fan_drawers[0]/fans[0]"), LedColor::Amber)
        .unwrap();
    api.set_fan_speed(&DeviceKey::from("fan_drawers[0]/fans[0]"), 30)
        .unwrap();
    assert_eq!(
        calls(&chassis, "fan", &["set_status_led", "set_speed"]),
        vec![
            ("set_status_led".into(), "('amber',)".into()),
            ("set_speed".into(), "(30,)".into()),
        ],
        "a colour crosses as the string the base class declares"
    );

    api.set_fan_drawer_led(&DeviceKey::from("fan_drawers[0]"), LedColor::Green)
        .unwrap();
    assert_eq!(
        calls(&chassis, "drawer", &["set_status_led"])[0].1,
        "('green',)"
    );

    api.set_psu_led(&DeviceKey::from("psus[0]"), LedColor::Red)
        .unwrap();
    api.set_psu_master_led(&DeviceKey::from("psus[0]"), LedColor::Off)
        .unwrap();
    assert_eq!(
        api.get_psu_master_led(&DeviceKey::from("psus[0]"))
            .unwrap()
            .as_deref(),
        Some("orange")
    );
    assert_eq!(
        calls(
            &chassis,
            "psu",
            &[
                "set_status_led",
                "set_status_master_led",
                "get_status_master_led"
            ]
        )
        .iter()
        .map(|(m, _)| m.as_str())
        .collect::<Vec<_>>(),
        vec![
            "set_status_led",
            "set_status_master_led",
            "get_status_master_led"
        ]
    );

    // A limit keeps its side of Union[int, float] on the way out too.
    api.set_sensor_high_threshold(&DeviceKey::from("voltage_sensors[0]"), Threshold::Int(3600))
        .unwrap();
    api.set_sensor_low_threshold(
        &DeviceKey::from("voltage_sensors[0]"),
        Threshold::Float(2.5),
    )
    .unwrap();
    assert_eq!(
        calls(
            &chassis,
            "sensor",
            &["set_high_threshold", "set_low_threshold"]
        ),
        vec![
            ("set_high_threshold".into(), "(3600,)".into()),
            ("set_low_threshold".into(), "(2.5,)".into()),
        ]
    );

    api.install_firmware(&DeviceKey::from("components[0]"), "/i")
        .unwrap();
    api.update_firmware(&DeviceKey::from("components[0]"), "/i")
        .unwrap();
    api.auto_update_firmware(&DeviceKey::from("components[0]"), "/i", "cold")
        .unwrap();
    assert_eq!(
        calls(
            &chassis,
            "component",
            &[
                "install_firmware",
                "update_firmware",
                "auto_update_firmware"
            ]
        )
        .iter()
        .map(|(m, _)| m.as_str())
        .collect::<Vec<_>>(),
        vec![
            "install_firmware",
            "update_firmware",
            "auto_update_firmware"
        ]
    );

    api.reboot_module(&DeviceKey::from("modules[0]"), "DPU")
        .unwrap();
    api.set_module_admin_state(&DeviceKey::from("modules[0]"), true)
        .unwrap();
    api.set_module_admin_state_gracefully(&DeviceKey::from("modules[0]"), false)
        .unwrap();
    api.power_cycle_module(&DeviceKey::from("modules[0]"))
        .unwrap();
    api.module_pre_shutdown(&DeviceKey::from("modules[0]"))
        .unwrap();
    api.module_post_startup(&DeviceKey::from("modules[0]"))
        .unwrap();
    api.set_module_state_transition(&DeviceKey::from("modules[0]"), "recovery")
        .unwrap();
    api.clear_module_state_transition(&DeviceKey::from("modules[0]"))
        .unwrap();
    api.clear_module_gnoi_halt(&DeviceKey::from("modules[0]"))
        .unwrap();
    let module = calls(
        &chassis,
        "module",
        &[
            "reboot",
            "set_admin_state",
            "set_admin_state_gracefully",
            "do_power_cycle",
            "module_pre_shutdown",
            "module_post_startup",
            "set_module_state_transition",
            "clear_module_state_transition",
            "clear_module_gnoi_halt_in_progress",
        ],
    );
    assert_eq!(module[0], ("reboot".into(), "('DPU',)".into()));
    assert_eq!(
        module[1],
        ("set_admin_state".into(), "(1,)".into()),
        "chassisd hands the platform 1 and 0, not True and False"
    );
    // pass_key: the locator is the base class's first argument as well.
    assert_eq!(
        module[6],
        (
            "set_module_state_transition".into(),
            "('M1', 'recovery')".into()
        )
    );
    assert_eq!(module.len(), 9);

    api.arm_watchdog(60).unwrap();
    api.disarm_watchdog().unwrap();
    assert_eq!(
        calls(&chassis, "watchdog", &["arm", "disarm"])[0],
        ("arm".into(), "(60,)".into())
    );

    api.change_sed_password("pw").unwrap();
    api.reset_sed_password().unwrap();
    assert_eq!(
        calls(
            &chassis,
            "sed",
            &["change_sed_password", "reset_sed_password"]
        )[0],
        ("change_sed_password".into(), "('pw',)".into())
    );

    api.set_chassis_led("green").unwrap();
    api.initialize_system_led().unwrap();
    api.init_midplane_switch().unwrap();
    let ch = calls(
        &chassis,
        "chassis",
        &[
            "set_status_led",
            "initizalize_system_led",
            "init_midplane_switch",
        ],
    );
    assert!(ch
        .iter()
        .any(|(m, a)| m == "set_status_led" && a == "('green',)"));
    // The base class spells it with the typo; the facade does not have to.
    assert!(ch.iter().any(|(m, _)| m == "initizalize_system_led"));
}

/// The vendor packages build their `Logger` with no identifier, so it falls
/// back to `os.path.basename(sys.argv[0])`.  An embedded interpreter starts
/// with that empty, which on hardware showed up as `ERR pmon#: PDB 1
/// temperature file ... does not exist` where the Python daemon had logged
/// `ERR pmon#thermalctld: ...` -- the same message with the daemon's name
/// stripped off, which is what sonic-mgmt's loganalyzer matches on.
///
/// `Bridge::new` sets it before importing the vendor module, so the import
/// failing here does not stop the assertion from being meaningful.
#[test]
fn the_bridge_names_the_interpreter_for_the_vendor_s_logger() {
    let _ = Bridge::new("a_module_that_does_not_exist", "thermalctld");
    Python::attach(|py| {
        let argv: Vec<String> = py
            .import("sys")
            .unwrap()
            .getattr("argv")
            .unwrap()
            .extract()
            .unwrap();
        assert_eq!(argv, vec!["thermalctld".to_string()]);
    });
}

/// mlnx's `Chassis.__init__` calls `utils.watch_shutdown_signals()`, which
/// installs a Python-level SIGTERM handler chained onto `signal.getsignal()`.
/// Under a Rust daemon that reads back `SIG_DFL` -- the Rust handler lives at
/// the OS level, where `getsignal` cannot see it -- and the vendor's fallback
/// for `SIG_DFL` is to restore the default and re-raise, killing the process
/// the first time Rust re-enters Python after SIGTERM.  On hardware that ate
/// the whole shutdown path: `tm_deinitialize()` never ran and hw-management-tc
/// was left driving fans off stale temperatures.
///
/// What is asserted here is the half that is testable off the main thread:
/// handing the signals back must never cost us the bridge.  `signal.signal()`
/// raises anywhere but the main thread, and thermalctld builds a second bridge
/// on its leak thread -- a reset that propagated its failure would take leak
/// detection down with it.  That the reset lands, and leaves a handler the
/// daemon installed first where it was, is `signal_test.rs`, which can run on
/// the interpreter's main thread.
#[test]
fn handing_the_signals_back_never_costs_us_the_bridge() {
    const VENDOR: &std::ffi::CStr = c_str!(
        "import signal\n\
         class _C:\n\
         \x20   def get_name(self): return 'chassis 1'\n\
         class Platform:\n\
         \x20   def __init__(self):\n\
         \x20       try:\n\
         \x20           signal.signal(signal.SIGTERM, lambda *a: None)\n\
         \x20       except ValueError:\n\
         \x20           pass\n\
         \x20   def get_chassis(self): return _C()\n"
    );
    Python::attach(|py| {
        let m = PyModule::from_code(py, VENDOR, c_str!("vend.py"), c_str!("vend_sig")).unwrap();
        py.import("sys")
            .unwrap()
            .getattr("modules")
            .unwrap()
            .set_item("vend_sig", m)
            .unwrap();
    });

    assert!(
        Bridge::new("vend_sig", "thermalctld").is_ok(),
        "a vendor that touches signal handling must still yield a working bridge"
    );
}

/// `finalize` is the daemon's only way out, and it has to reach the vendor.
///
/// A Rust daemon leaves through `std::process::exit`, which finalises no
/// interpreter, so cleanup a vendor registered with `atexit` would simply not
/// run -- on hardware that left hw-management-tc suspended behind a stale ASIC
/// temperature file.  `main` no longer names the bridge, so nothing else
/// checks that the implementation behind the trait still does this: without
/// this test the forwarding could be deleted and every other test would pass.
#[test]
fn finalize_runs_the_handlers_the_vendor_registered() {
    let (api, _chassis) = bridge();
    Python::attach(|py| {
        let m = PyModule::from_code(
            py,
            c_str!(
                "import atexit\n\
                 RAN = []\n\
                 atexit.register(lambda: RAN.append(1))\n"
            ),
            c_str!("vendor_cleanup.py"),
            c_str!("vendor_cleanup"),
        )
        .unwrap();
        assert_eq!(m.getattr("RAN").unwrap().len().unwrap(), 0);
        api.finalize();
        assert_eq!(
            m.getattr("RAN").unwrap().len().unwrap(),
            1,
            "the vendor's atexit cleanup must run when the daemon finalizes"
        );
    });
}

#[test]
fn a_row_carries_the_key_its_actions_take() {
    let (api, _chassis) = bridge();
    let fan = api.get_fans(FanInfoCols::ALL, false).unwrap().remove(0);
    assert_eq!(fan.key, DeviceKey::from("fan_drawers[0]/fans[0]"));
    // The drawer's key, so a caller can light the drawer of the fan it holds.
    assert_eq!(fan.parent_key, Some(DeviceKey::from("fan_drawers[0]")));
}

#[test]
fn a_name_crosses_to_the_key_python_would_have_resolved() {
    let api = loaded();
    assert_eq!(
        api.get_component_key("BIOS").unwrap(),
        Some(DeviceKey::from("components[0]"))
    );
    assert_eq!(api.get_component_key("NOPE").unwrap(), None);
    assert_eq!(
        api.get_module_component_key("LC1", "LC-CPLD").unwrap(),
        Some(DeviceKey::from("modules[0]/components[0]"))
    );
    // A platform without get_module_index cannot resolve a module name, and
    // says so rather than guessing.
    match api.get_module_key("LC1") {
        Err(PlatformError::NotSupported(_)) => {}
        other => panic!("expected NotSupported, got {other:?}"),
    }
}

#[test]
fn integer_presence_preserves_python_truthiness() {
    let (api, chassis) = bridge();
    Python::attach(|py| {
        let fan = chassis.bind(py).getattr("fan").unwrap();
        fan.setattr(
            "get_presence",
            py.eval(c_str!("lambda: 1"), None, None).unwrap(),
        )
        .unwrap();
    });
    assert!(api.get_fans(FanInfoCols::PRESENCE, false).unwrap()[0].presence);
}

/// Exercise method-name routing through the generated bridge, not call_err alone.
#[test]
fn thermal_policy_errors_and_failed_initialization_cross_the_generated_bridge() {
    Python::attach(|py| {
        let module = PyModule::from_code(
            py,
            c_str!(
                r#"
class Manager:
    def __init__(self): self.calls = 0
    def initialize(self): pass
    def load(self, path): pass
    def init_thermal_algorithm(self, chassis): raise OSError('fan write failed')
    def run_policy(self, chassis):
        self.calls += 1
        raise NotImplementedError('set_speed')
class Chassis:
    def __init__(self): self.manager = Manager()
    def get_thermal_manager(self): return self.manager
"#
            ),
            c_str!("policy_failure.py"),
            c_str!("policy_failure"),
        )
        .unwrap();
        let chassis = module.getattr("Chassis").unwrap().call0().unwrap();
        let facade = py
            .import("sonic_platform_api.facade")
            .unwrap()
            .getattr("PlatformApi")
            .unwrap()
            .call1((&chassis,))
            .unwrap();
        let api = Bridge::from_facade(facade.unbind());
        assert_eq!(
            api.tm_initialize(),
            Err(PlatformError::Backend("OSError('fan write failed')".into()))
        );
        for _ in 0..3 {
            assert_eq!(
                api.tm_run_policy(),
                Err(PlatformError::Backend(
                    "NotImplementedError('set_speed')".into()
                ))
            );
        }
        assert_eq!(
            chassis
                .getattr("manager")
                .unwrap()
                .getattr("calls")
                .unwrap()
                .extract::<usize>()
                .unwrap(),
            3
        );
    });
}

#[test]
fn shutdown_flushes_buffered_vendor_output_after_atexit() {
    const CHILD: &str = "SONIC_BRIDGE_SHUTDOWN_FLUSH_CHILD";
    if std::env::var_os(CHILD).is_some() {
        Python::attach(|py| {
            py.run(
                c_str!(
                    "import atexit; atexit.register(lambda: print('vendor-final-output', end=''))"
                ),
                None,
                None,
            )
            .unwrap();
        });
        platform_pyo3::run_python_atexit_handlers();
        std::process::exit(0);
    }
    let output = std::process::Command::new(std::env::current_exe().unwrap())
        .args([
            "--exact",
            "shutdown_flushes_buffered_vendor_output_after_atexit",
            "--nocapture",
        ])
        .env(CHILD, "1")
        .output()
        .unwrap();
    assert!(output.status.success());
    assert!(String::from_utf8_lossy(&output.stdout).contains("vendor-final-output"));
}

#[test]
fn sfp_errors_preserve_exception_repr_across_the_bridge() {
    let api = Python::attach(|py| {
        let m = PyModule::from_code(
            py,
            c_str!(
                r#"
from sonic_platform_api.facade import PlatformApi

class Sfp:
    def get_transceiver_dom_real_value(self):
        raise KeyError("rx1power")
    def get_transceiver_status(self):
        raise ValueError()
    def is_vdm_statistic_supported(self):
        raise AttributeError("'Sff8636Api' object has no attribute 'is_vdm_statistic_supported'")
    def get_lpmode(self):
        raise NotImplementedError("lpmode unsupported")

class Chassis:
    def __init__(self):
        self.sfp = Sfp()
    def get_sfp(self, index):
        return self.sfp if index == 1 else None

facade = PlatformApi(Chassis())
"#
            ),
            c_str!("sfp_err_repr.py"),
            c_str!("sfp_err_repr"),
        )
        .unwrap();
        Bridge::from_facade(m.getattr("facade").unwrap().unbind())
    });

    let rows = api.get_sfps(&[1]).unwrap();
    let key = &rows[0].key;
    assert_eq!(
        api.sfp_get_transceiver_dom_real_value(key),
        Err(PlatformError::Backend("KeyError('rx1power')".into()))
    );
    assert_eq!(
        api.sfp_get_transceiver_status(key),
        Err(PlatformError::Backend("ValueError()".into()))
    );
    assert_eq!(
        api.sfp_is_vdm_statistic_supported(key),
        Err(PlatformError::Backend(
            "AttributeError(\"'Sff8636Api' object has no attribute 'is_vdm_statistic_supported'\")"
                .into()
        ))
    );
    assert!(matches!(
        api.sfp_get_lpmode(key),
        Err(PlatformError::NotSupported(_))
    ));
    assert!(matches!(
        api.sfp_get_presence(&DeviceKey::from("sfp[99]")),
        Err(PlatformError::NotFound(_))
    ));
}

#[test]
fn transceiver_handles_share_hotplug_state_and_preserve_binary_io() {
    let api = Python::attach(|py| {
        let m = PyModule::from_code(
            py,
            c_str!(
                r#"
from sonic_platform_api.facade import PlatformApi

class Decoder:
    def __init__(self, generation):
        self.generation = generation
    def get_module_state(self):
        return "generation %d" % self.generation

class Sfp:
    sfp_type = "QSFP_DD"
    def __init__(self):
        self.generation = 1
        self.decoder = None
        self.temperatures = iter((42, 42.5, None, float("-inf"), float("inf"), float("nan")))
    def get_presence(self):
        return True
    def get_xcvr_api(self):
        if self.decoder is None:
            self.decoder = Decoder(self.generation)
        return self.decoder
    def remove_xcvr_api(self):
        self.decoder = None
    def get_transceiver_threshold_info(self):
        return {"rxpowerlowalarm": float("-inf")}
    def get_transceiver_pm(self):
        raise AssertionError("capability discovery must not read hardware")
    def get_temperature(self):
        return next(self.temperatures)
    def read_eeprom(self, offset, length):
        assert offset == 129
        return bytearray([0, 128, 255]) if length == 3 else None
    def write_eeprom(self, offset, length, data):
        assert (offset, length, data) == (129, 3, b"\x00\x80\xff")
        assert isinstance(data, bytearray)
        data[0] = 0x55
        return False

class Chassis:
    def __init__(self):
        self.sfp = Sfp()
    def get_sfp(self, index):
        return self.sfp if index == 3 else None
    def get_change_event(self, timeout):
        self.sfp.generation += 1
        self.sfp.remove_xcvr_api()
        return False, {"sfp": {3: "0"}, "sfp_error": {3: "vendor error"}}

facade = PlatformApi(Chassis())
"#
            ),
            c_str!("sfp_test.py"),
            c_str!("sfp_test"),
        )
        .unwrap();
        Bridge::from_facade(m.getattr("facade").unwrap().unbind())
    });
    let rows = api.get_sfps(&[1, 3, 7]).unwrap();
    assert_eq!(rows.len(), 1);
    assert_eq!(rows[0].index, 3);
    let key = rows[0].key.clone();
    let handle = &api;
    assert_eq!(handle.sfp_get_presence(&key).unwrap(), Some(true));
    assert_eq!(handle.sfp_get_type(&key).unwrap(), "QSFP_DD");
    assert!(handle.sfp_uses_legacy_pm(&key).unwrap());
    assert_eq!(
        handle.sfp_get_temperature(&key).unwrap(),
        Some(Number::Int(42))
    );
    assert_eq!(
        handle.sfp_get_temperature(&key).unwrap(),
        Some(Number::Float(42.5))
    );
    assert_eq!(handle.sfp_get_temperature(&key).unwrap(), None);
    for expected in [f64::NEG_INFINITY, f64::INFINITY] {
        assert_eq!(
            handle.sfp_get_temperature(&key).unwrap(),
            Some(Number::Float(expected))
        );
    }
    assert!(matches!(
        handle.sfp_get_temperature(&key).unwrap(),
        Some(Number::Float(value)) if value.is_nan()
    ));
    assert_eq!(
        handle.sfp_get_module_state(&key).unwrap().as_deref(),
        Some("generation 1")
    );
    let events = api.get_change_event(1).unwrap();
    assert!(!events.ok);
    assert_eq!(events.events[0].device_id, rows[0].index.to_string());
    assert_eq!(events.events[1].status, "vendor error");
    assert_eq!(
        handle.sfp_get_module_state(&key).unwrap().as_deref(),
        Some("generation 2")
    );
    assert_eq!(
        handle.sfp_get_transceiver_threshold_info(&key).unwrap(),
        r#"{"rxpowerlowalarm": "-inf"}"#
    );
    assert_eq!(
        handle.sfp_read_eeprom(&key, 129, 3).unwrap(),
        Some(vec![0, 128, 255])
    );
    assert_eq!(handle.sfp_read_eeprom(&key, 129, 0).unwrap(), None);
    assert_eq!(
        handle.sfp_write_eeprom(&key, 129, &[0, 128, 255]).unwrap(),
        Some(false)
    );
    assert!(matches!(
        handle.sfp_read_eeprom(&DeviceKey::from("fans[0]"), 0, 1),
        Err(PlatformError::NotFound(_))
    ));
}

#[test]
fn an_absent_decoder_is_a_missing_read_not_an_unsupported_method() {
    let api = Python::attach(|py| {
        let m = PyModule::from_code(
            py,
            c_str!(
                r#"
from sonic_platform_api.facade import PlatformApi

class Sfp:
    calls = 0
    def get_xcvr_api(self):
        self.calls += 1
        return None if self.calls <= 3 else object()

class Chassis:
    sfp = Sfp()
    def get_sfp(self, index):
        return self.sfp if index == 0 else None

facade = PlatformApi(Chassis())
"#
            ),
            c_str!("absent_decoder.py"),
            c_str!("absent_decoder"),
        )
        .unwrap();
        Bridge::from_facade(m.getattr("facade").unwrap().unbind())
    });
    let key = api.get_sfps(&[0]).unwrap().remove(0).key;
    assert_eq!(api.sfp_is_flat_memory(&key).unwrap(), None);
    assert_eq!(api.sfp_get_module_state(&key).unwrap(), None);
    assert_eq!(api.sfp_get_datapath_state(&key).unwrap(), "null");
    assert!(matches!(
        api.sfp_is_flat_memory(&key),
        Err(PlatformError::NotSupported(_))
    ));
    assert!(matches!(
        api.sfp_get_module_state(&key),
        Err(PlatformError::NotSupported(_))
    ));
    assert!(matches!(
        api.sfp_get_datapath_state(&key),
        Err(PlatformError::NotSupported(_))
    ));
}

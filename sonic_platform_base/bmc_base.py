"""
    bmc_base.py

    Base class for implementing BMC APIs using Redfish commands.
    The vendor-specific BMC class should inherit this class and:
    1. Implement the pure virtual functions.
    2. Override other methods if necessary.
    3. Extend the class if necessary.

"""


try:
    import os
    import subprocess
    import time
    from functools import wraps
    from . import device_base
    from .redfish_client import RedfishClient
    from sonic_py_common.logger import Logger
except ImportError as e:
    raise ImportError (str(e) + "- required module not found")


logger = Logger('bmc_base')

STATE_DB_ID = 6
EEPROM_INFO_TABLE = 'EEPROM_INFO'
SONIC_BMC_EEPROM_TLV_MAP = {
    'Model': 0x21,
    'PartNumber': 0x22,
    'SerialNumber': 0x23,
    'Revision': 0x27,
    'Manufacturer': 0x2B,
}


"""
Wrapper to manage a session with login/logout for each API call.
"""
def with_session_management(api_func):
    @wraps(api_func)
    def wrapper(self, *args, **kwargs):
        if self._is_sonic_bmc_os():
            logger.log_notice(f'{api_func.__name__} is not supported when BMC OS is sonic')
            return (RedfishClient.ERR_CODE_GENERIC_ERROR, 'Operation not supported when BMC OS is sonic')
        try:
            if self.rf_client is None:
                raise Exception('RedfishClient instance is None')
            
            self._login()
            ret, data = api_func(self, *args, **kwargs)

            if ret != RedfishClient.ERR_CODE_OK:
                logger.log_notice(f'Failed to execute {api_func.__name__}: {ret}')
            
            self._logout()
            return (ret, data)
        except Exception as e:
            logger.log_error(f'Exception in {api_func.__name__}: {str(e)}')
            self._logout()
            logger.log_notice(f'Logged out from BMC in exception handler of {api_func.__name__}')
            return (RedfishClient.ERR_CODE_GENERIC_ERROR, str(e))
    return wrapper


class BMCBase(device_base.DeviceBase):

    """
    BMCBase encapsulates base BMC device functionality.
    It also acts as base class of RedfishClient wrapper.
    """

    CURL_PATH = '/usr/bin/curl'
    BMC_NAME = 'BMC'
    ROOT_ACCOUNT = 'root'

    # Auto-generated dump collection: the accepted entry Ids, the file extension by payload magic,
    # and the defaults of one run, which a vendor BMC class can override
    DUMP_ENTRY_ID_RE = RedfishClient.DUMP_ENTRY_ID_RE
    DUMP_PAYLOAD_MAGIC = ((b'\x28\xb5\x2f\xfd', '.tar.zst'),
                          (b'\xfd\x37\x7a\x58\x5a\x00', '.tar.xz'),
                          (b'\x1f\x8b', '.tar.gz'))
    DUMP_ALLOWANCE_SECONDS = 30
    DUMP_MAX_TOTAL_BYTES = 32 * 1024 * 1024

    def __init__(self, addr):
        """
        Initialize BMC base class.
        The vendor-specific BMC class should have get_instance() static method.

        Args:
            addr: A string of the BMC IP address
        """
        self.addr = addr
        self._remote_state_db = None
        self.rf_client = RedfishClient(BMCBase.CURL_PATH,
                                        addr,
                                        self._get_login_user_callback,
                                        self._get_login_password_callback)

    def reset(self):
        """
        Perform a complete BMC hardware reset from the switch host.

        Implementations must drive a host-accessible CPLD, GPIO, or equivalent
        local hardware control path and must not use Redfish, the host-BMC
        link, or BMC software. The platform implementation is responsible for
        asserting reset, holding it for the required duration, and releasing it.

        Returns:
            bool: True when the hardware reset completed, False otherwise.
        """
        raise NotImplementedError

    def _get_login_user_callback(self):
        """
        Get BMC username/account for login before Redfish commands from NOS.
        Should be implemented by vendor-specific BMC class.
        
        Returns:
            A string containing the BMC login user name
        """
        raise NotImplementedError

    def _get_login_password_callback(self):
        """
        Get BMC password of the account for login before Redfish commands from NOS.
        Should be implemented by vendor-specific BMC class.

        Returns:
            A string containing the BMC login password
        """
        raise NotImplementedError

    def _get_default_root_password(self):
        """
        Get the default root password for BMC. Will be used in reset_root_password().
        Should be implemented by vendor-specific BMC class.

        Returns:
            A string containing the default root password
        """
        raise NotImplementedError

    def get_firmware_id(self):
        """
        Get the BMC firmware ID.
        Should be implemented by vendor-specific BMC class.

        Returns:
            A string containing the BMC firmware ID
        """
        raise NotImplementedError

    def _get_eeprom_id(self):
        """
        Get the BMC EEPROM ID.
        Should be implemented by vendor-specific BMC class.

        Returns:
            A string containing the BMC EEPROM ID
        """
        raise NotImplementedError

    def _is_sonic_bmc_os(self):
        from sonic_py_common import device_info
        return device_info.get_bmc_os() == device_info.BMC_OS_SONIC

    def _get_remote_state_db(self):
        if self._remote_state_db is not None:
            return self._remote_state_db
        from sonic_py_common import daemon_base
        self._remote_state_db = daemon_base.db_connect_remote(STATE_DB_ID, self.addr)
        return self._remote_state_db

    def _read_eeprom_tlv_value(self, tlv_code):
        from swsscommon import swsscommon
        table = swsscommon.Table(self._get_remote_state_db(), EEPROM_INFO_TABLE)
        ok, fvs = table.get(hex(tlv_code))
        if not ok:
            return None
        return dict(fvs).get('Value')

    def _is_remote_eeprom_initialized(self):
        """
        Check whether syseepromd on the BMC has finished writing EEPROM_INFO
        to its STATE_DB, i.e. EEPROM_INFO|State:Initialized == '1'.
        """
        from swsscommon import swsscommon
        table = swsscommon.Table(self._get_remote_state_db(), EEPROM_INFO_TABLE)
        ok, fvs = table.get('State')
        if not ok:
            return False
        return dict(fvs).get('Initialized') == '1'

    def _get_eeprom_from_sonic_bmc_redis(self):
        try:
            if not self._is_remote_eeprom_initialized():
                logger.log_notice('BMC EEPROM info is not initialized yet on the remote Redis')
                return {}
            eeprom_info = {}
            for field_name, tlv_code in SONIC_BMC_EEPROM_TLV_MAP.items():
                value = self._read_eeprom_tlv_value(tlv_code)
                if value:
                    eeprom_info[field_name] = value
            eeprom_info['PowerState'] = 'On' if self.get_status() else 'Off'
            return eeprom_info
        except Exception as e:
            logger.log_error(f'Failed to get BMC EEPROM from remote Redis: {str(e)}')
            return {}

    def _get_ip_addr(self):
        """
        Get BMC IP address

        Returns:
            A string containing the BMC IP address
        """
        return self.addr

    def _login(self):
        """
        Generic BMC login, should be called before any Redfish command.
        Vendor-specific BMC class may override this method for custom login behavior.
        This method is used internally and it initializes the session_id and token in RedfishClient.

        Returns:
            An integer RedfishClient return code indicating success (0) or failure
        """
        if self.rf_client.has_login():
            return RedfishClient.ERR_CODE_OK
        return self.rf_client.login()

    def _logout(self):
        """
        Generic BMC logout, should be called after any Redfish command.
        This method is used internally and it clears the session_id and token in RedfishClient.

        Returns:
            An integer RedfishClient return code indicating success (0) or failure
        """
        if self.rf_client.has_login():
            return self.rf_client.logout()
        return RedfishClient.ERR_CODE_OK

    def wait_until_redfish_ready(self, timeout=RedfishClient.READY_POLL_TIMEOUT,
                                 interval=RedfishClient.READY_POLL_INTERVAL):
        """
        Wait until the BMC's Redfish service accepts a login again (e.g. after a
        restart); thin pass-through to RedfishClient. Returns a RedfishClient
        return code (ERR_CODE_OK when ready).

        NOT decorated with @with_session_management -- its _login() would fail
        while the BMC is rebooting and defeat the wait.
        """
        return self.rf_client.wait_until_redfish_ready(timeout, interval)

    def open_session(self):
        """
        Open a session with the BMC via the NOS BMC account credentials.
        This method is used by relevant CLI for opening a session and return the session ID and token.
        It gives the user an option to directly interact with the BMC using Auth-Token.

        Returns: (ret, (msg, credentials)) where:
            ret: An integer return code indicating success (0) or failure
            msg: A string containing success message or error description
            credentials: None or a tuple (session_id, token)

        """
        if self._is_sonic_bmc_os():
            logger.log_notice('open_session is not supported when BMC OS is sonic')
            return (RedfishClient.ERR_CODE_GENERIC_ERROR, ('Operation not supported when BMC OS is sonic', None))
        return self.rf_client.open_session()

    @with_session_management
    def close_session(self, session_id):
        """
        Close a session with the BMC.
        This method is used by relevant CLI for closing a session that was opened before.

        Args:
            session_id: A string containing the session ID

        Returns:
            A tuple (ret, msg) where:
                ret: An integer return code indicating success (0) or failure
                msg: A string containing success message or error description
        """
        return self.rf_client.close_session(session_id)

    def _change_login_password(self, password, user=None):
        """
        Generic login password change.
        If user is None, change password for the default user returned by _get_login_user_callback().

        Args:
            password: A string containing the new password
            user: A string containing the user name whose password is to be changed

        Returns:
            A tuple (ret, msg) where:
                ret: An integer return code indicating success (0) or failure
                msg: A string containing success message or error description
        """
        return self.rf_client.redfish_api_change_login_password(password, user)

    @with_session_management
    def _get_firmware_version(self, fw_id):
        """
        Generic get firmware version

        Args:
            fw_id: A string containing the firmware ID
        
        Returns:
            A tuple (ret, version) where:
                ret: An integer return code indicating success (0) or failure
                version: A string containing the firmware version, or 'N/A' if not available
        """
        return self.rf_client.redfish_api_get_firmware_version(fw_id)

    @with_session_management
    def _get_eeprom_info(self, eeprom_id):
        """
        Generic get EEPROM information

        Args:
            eeprom_id: A string containing the EEPROM ID
        
        Returns:
            A tuple (ret, eeprom_info) where:
                ret: An integer return code indicating success (0) or failure
                eeprom_info: A dictionary containing the EEPROM information
        """
        return self.rf_client.redfish_api_get_eeprom_info(eeprom_id)

    def _is_bmc_eeprom_content_valid(self, eeprom_info):
        """
        Check if the BMC EEPROM content is valid
        Args:
            eeprom_info: A dictionary containing the EEPROM information
        
        Returns:
            A boolean indicating whether the EEPROM content is valid
        """
        if None == eeprom_info or 0 == len(eeprom_info):
            return False
        got_error = eeprom_info.get('error')
        if got_error:
            logger.log_error(f'Got error when querying eeprom: {got_error}')
            return False
        return True

    def get_name(self):
        """
        Get the name of the BMC device

        Returns:
            A string containing the name of the BMC device
        """
        return BMCBase.BMC_NAME

    def get_presence(self):
        """
        Check if the BMC device is present

        Returns:
            A boolean indicating whether the BMC device is present
        """
        from sonic_py_common import device_info
        if device_info.is_switch_host() and device_info.get_bmc_data():
            return True
        return False

    def get_model(self):
        """
        Get the model of the BMC device
        
        Returns:
            A string containing the model of the BMC device
        """
        return self.get_eeprom().get('Model')

    def get_serial(self):
        """
        Get the serial number of the BMC device
        
        Returns:
            A string containing the serial number of the BMC device
        """
        return self.get_eeprom().get('SerialNumber')

    def get_revision(self):
        """
        Get the revision of the BMC device

        Returns:
            A string containing the revision of the BMC device
        """
        if self._is_sonic_bmc_os():
            return self.get_eeprom().get('Revision', 'N/A')
        return 'N/A'

    def get_status(self):
        """
        Get the status of the BMC device

        Returns:
            A boolean indicating whether the BMC device is operational
        """
        if not self.get_presence():
            return False
        try:
            command = ['/usr/bin/ping', '-c', '1', '-W', '1', self._get_ip_addr()]
            subprocess.check_output(command, stderr=subprocess.STDOUT)
            return True
        except subprocess.CalledProcessError:
            return False

    def is_replaceable(self):
        """
        Check if the BMC device is field replaceable

        Returns:
            A boolean indicating whether the BMC device is replaceable
        """
        return False

    def get_eeprom(self):
        """
        Retrieves the BMC EEPROM information

        Returns:
            A dictionary containing the BMC EEPROM information.
            Returns an empty dictionary {} if EEPROM information cannot be retrieved
        """
        try:
            if self._is_sonic_bmc_os():
                return self._get_eeprom_from_sonic_bmc_redis()
            ret, eeprom_info = self._get_eeprom_info(self._get_eeprom_id())
            if not self._is_bmc_eeprom_content_valid(eeprom_info) or ret != RedfishClient.ERR_CODE_OK:
                logger.log_error(f'Failed to get BMC EEPROM info: {ret}')
                return {}
            return eeprom_info
        except Exception as e:
            logger.log_error(f'Failed to get BMC EEPROM info: {str(e)}')
            return {}

    def get_version(self):
        """
        Retrieves the BMC firmware version

        Returns:
            A string containing the BMC firmware version.
            Returns 'N/A' if the BMC firmware version cannot be retrieved
        """
        if self._is_sonic_bmc_os():
            logger.log_notice('get_version is not supported when BMC OS is sonic')
            return 'N/A'
        try:
            ret, version = self._get_firmware_version(self.get_firmware_id())
            if ret != RedfishClient.ERR_CODE_OK:
                logger.log_error(f'Failed to get BMC firmware version: {ret}')
                return 'N/A'
            return version
        except Exception as e:
            logger.log_error(f'Failed to get BMC firmware version: {str(e)}')  
            return 'N/A'

    @with_session_management
    def trigger_bmc_debug_log_dump(self):
        """
        Triggers a BMC debug log dump operation

        Returns:
            A tuple (ret, (task_id, err_msg)) where:
                ret: An integer return code indicating success (0) or failure
                task_id: A string containing the Redfish task ID for monitoring
                         the debug log dump operation. Returns '-1' on failure.
                err_msg: A string containing error message if operation failed,
                        None if successful
        """
        return self.rf_client.redfish_api_trigger_bmc_debug_log_dump()

    @with_session_management
    def get_bmc_debug_log_dump(self, task_id, filename, path, timeout = 120):
        """
        Retrieves the BMC debug log dump for a given task ID and saves it to
        the specified file path

        Args:
            task_id: A string containing the task ID from trigger_bmc_debug_log_dump
            filename: A string containing the filename to save the debug log
            path: A string containing the directory path where to save the debug log
            timeout: An integer, timeout in seconds for the operation (default: 120)

        Returns:
            A tuple (ret, err_msg) where:
                ret: An integer return code indicating success (0) or failure
                err_msg: A string containing error message if operation failed
        """
        return self.rf_client.redfish_api_get_bmc_debug_log_dump(task_id, filename, path, timeout)

    def is_auto_generated_dump_entry(self, entry):
        """
        Whether the BMC created this dump entry on its own: its OriginatorType is not 'Client', the
        value of a dump that a Redfish client requested. A vendor class may override this.

        Args:
            entry: A dictionary, one member of the dump entry listing

        Returns:
            A boolean
        """
        return entry.get('OriginatorType') != 'Client'

    def collect_auto_generated_dumps(self, dest_dir, budget=None, max_total_bytes=None):
        """
        Download the dumps that the BMC created on its own into dest_dir, highest Id first. Nothing is
        deleted on the BMC. Call it before trigger_bmc_debug_log_dump(), whose dump rotates old dumps away.
        A BMC that runs SONiC gets no request: the stage is 'not-supported'.

        Args:
            dest_dir: A string, an existing directory
            budget: Seconds from the login in which a download can start; DUMP_ALLOWANCE_SECONDS if None
            max_total_bytes: The most bytes of dump files to keep; DUMP_MAX_TOTAL_BYTES if None

        Returns:
            A tuple of (ret, result). result holds 'stage', 'members' (the listing as received) and
            'entries' (one record per member, with 'result' and 'reason').
        """
        if budget is None:
            budget = self.DUMP_ALLOWANCE_SECONDS
        if max_total_bytes is None:
            max_total_bytes = self.DUMP_MAX_TOTAL_BYTES
        result = {'stage': 'ok', 'members': [], 'entries': []}
        if self._is_sonic_bmc_os():
            result['stage'] = 'not-supported'
            logger.log_notice('collect_auto_generated_dumps is not supported when BMC OS is sonic')
            return (RedfishClient.ERR_CODE_GENERIC_ERROR, result)
        deadline = time.monotonic() + budget
        try:
            ret = self._login()
            if ret != RedfishClient.ERR_CODE_OK:
                result['stage'] = 'login-failed'
                logger.log_warning(f'BMC dump collection: login failure, code {ret}')
                return (ret, result)
            ret, members, error_msg = self.rf_client.redfish_api_get_dump_entries()
            if ret == RedfishClient.ERR_CODE_URI_NOT_FOUND:
                result['stage'] = 'not-supported'
                logger.log_notice(f'BMC dump collection is not supported by this BMC: {error_msg}')
                return (ret, result)
            if ret != RedfishClient.ERR_CODE_OK:
                result['stage'] = 'listing-failed'
                logger.log_warning(f'Failed to list the BMC dump entries: {error_msg}')
                return (ret, result)
            result['members'] = members
            result['entries'] = [self.__dump_record(member) for member in members]
            room = max_total_bytes
            for record in BMCBase.__dump_order([r for r in result['entries'] if r['selected']]):
                remaining = deadline - time.monotonic()
                if remaining < 1:
                    record['reason'] = 'budget'
                elif room < 1 or (record['size'] is not None and record['size'] > room):
                    record['reason'] = 'cap-bytes'
                else:
                    room -= self.__dump_download(record, dest_dir, int(remaining), room)
                    if record['reason'] == 'auth' or not self.rf_client.has_login():
                        break    # no session for the entries left; they stay not-attempted
            return (RedfishClient.ERR_CODE_OK, result)
        except Exception as e:
            result['stage'] = 'collection-failed'
            logger.log_warning(f'BMC dump collection failed: {type(e).__name__}: {e}')
            return (RedfishClient.ERR_CODE_GENERIC_ERROR, result)
        finally:
            try:
                self._logout()
            except Exception as e:
                logger.log_notice(f'BMC logout failed after the dump collection: {type(e).__name__}')

    def __dump_record(self, member):
        """The record of one listing member. A selected entry stays 'skipped' until its download ends."""
        fields = member if isinstance(member, dict) else {}
        entry_id = fields.get('Id')
        size = fields.get('AdditionalDataSizeBytes')
        record = {'id': entry_id, 'created': fields.get('Created'),
                  'originator_type': fields.get('OriginatorType'),
                  'size': size if isinstance(size, int) and size > 0 else None,
                  'selected': False, 'result': 'not-selected', 'reason': '', 'path': None}
        if not (isinstance(entry_id, str) and BMCBase.DUMP_ENTRY_ID_RE.fullmatch(entry_id)):
            record['result'], record['reason'] = 'skipped', 'invalid-id'
        elif self.is_auto_generated_dump_entry(fields):
            record['selected'], record['result'], record['reason'] = True, 'skipped', 'not-attempted'
        return record

    @staticmethod
    def __dump_order(records):
        """Numeric Ids first, the highest (the newest dump) first; then the other Ids as listed"""
        numeric = sorted([r for r in records if r['id'].isdigit()], key=lambda r: int(r['id']), reverse=True)
        return numeric + [r for r in records if not r['id'].isdigit()]

    def __dump_download(self, record, dest_dir, timeout, room):
        """
        Download one entry into <Id>.part with the time limit and the size limit given, and keep the file
        under its final name when the request succeeded, the file is not empty and it fits the room.
        Sets the result, the reason and the path of the record; returns the bytes kept.
        """
        part = os.path.join(dest_dir, f"{record['id']}.part")
        try:
            ret, size, error_msg = self.rf_client.redfish_api_download_dump_attachment(
                record['id'], part, timeout=timeout, max_bytes=room)
            if ret == RedfishClient.ERR_CODE_FILESIZE_EXCEEDED:
                record['reason'] = 'cap-bytes'
            elif ret != RedfishClient.ERR_CODE_OK:
                record['result'] = 'failed'
                record['reason'] = {RedfishClient.ERR_CODE_URI_NOT_FOUND: 'vanished',
                                    RedfishClient.ERR_CODE_TIMEOUT: 'timeout',
                                    RedfishClient.ERR_CODE_SERVER_UNREACHABLE: 'unreachable',
                                    RedfishClient.ERR_CODE_AUTH_FAILURE: 'auth',
                                    RedfishClient.ERR_CODE_NOT_LOGIN: 'auth'}.get(ret, 'download-failed')
                logger.log_warning(f"Failed to download BMC dump entry {record['id']}: {error_msg}")
            elif size == 0:
                record['result'], record['reason'] = 'failed', 'empty'
            else:
                mismatch = record['size'] is not None and size != record['size']
                if mismatch:
                    logger.log_warning(f"BMC dump entry {record['id']}: {size} bytes received, "
                                       f"{record['size']} advertised")
                if size > room:
                    record['reason'] = 'cap-bytes'
                else:
                    record['path'] = BMCBase.__dump_publish(record['id'], part, dest_dir)
                    record['result'], record['reason'] = 'downloaded', 'size-mismatch' if mismatch else ''
                    return size
        except OSError as e:
            record['result'], record['reason'] = 'failed', 'write'
            logger.log_warning(f"Failed to save BMC dump entry {record['id']}: {e.strerror or e}")
        finally:
            try:
                os.unlink(part)
            except OSError:
                pass    # nothing to remove after a kept download
        return 0

    @staticmethod
    def __dump_publish(entry_id, part, dest_dir):
        """Give a downloaded file its final name, with the extension of its payload; returns the new path"""
        with open(part, 'rb') as f:
            head = f.read(8)
        extension = next((ext for magic, ext in BMCBase.DUMP_PAYLOAD_MAGIC if head.startswith(magic)), '.bin')
        final = os.path.join(dest_dir, f'bmc_auto_generated_dump_{entry_id}{extension}')
        os.replace(part, final)
        return final

    @with_session_management
    def update_firmware(self, fw_image):
        """
        Updates the BMC firmware with the provided firmware image

        Args:
            fw_image: A string containing the path to the firmware image file

        Returns:
            A tuple (ret, (msg, updated_components)) where:
                ret: An integer return code indicating success (0) or failure
                msg: A string containing status message about the firmware update
                updated_components: A list of component IDs that were updated
        """
        logger.log_notice(f'Installing BMC firmware image {fw_image}')
        ret, msg, updated_components = self.rf_client.redfish_api_update_firmware(fw_image, fw_ids=[self.get_firmware_id()])
        logger.log_notice(f'Firmware update result: {ret}')
        if msg:
            logger.log_notice(f'{msg}')
        return (ret, (msg, updated_components))

    @with_session_management
    def request_bmc_reset(self, graceful=True):
        """
        Generic BMC reset request

        Args:
            graceful: A boolean indicating whether to perform a graceful reset (True) or forceful reset (False)

        Returns:
            A tuple (ret, msg) where:
                ret: An integer return code indicating success (0) or failure
                msg: A string containing success message or error description
        """
        bmc_reset_type = RedfishClient.REDFISH_BMC_GRACEFUL_RESTART if graceful else RedfishClient.REDFISH_BMC_FORCE_RESTART
        return self.rf_client.redfish_api_request_bmc_reset(bmc_reset_type)

    @with_session_management
    def reset_root_password(self):
        """
        Resets the BMC root password to default

        1. Saves the current BMC password minimum length
        2. Sets the new BMC password minimum length
        3. Changes the BMC root password to default
        4. Restores the saved BMC password minimum length

        Returns:
            A tuple (ret, msg) where:
                ret: An integer return code indicating success (0) or failure
                msg: A string containing success message or error description
        """
        ret, saved_min_length = self.rf_client.redfish_api_get_min_password_length()
        if ret != RedfishClient.ERR_CODE_OK:
            msg = f'Failed to get current min password length: {saved_min_length}'
            logger.log_error(msg)
            return (ret, msg)

        default_root_password = self._get_default_root_password()
        if not default_root_password:
            logger.log_error("BMC root account default password not found")
            return (RedfishClient.ERR_CODE_GENERIC_ERROR, "BMC root account default password not found")

        new_min_length = len(default_root_password)
        ret, err_msg = self.rf_client.redfish_api_set_min_password_length(new_min_length)
        if ret != RedfishClient.ERR_CODE_OK:
            msg = f'Failed to set min password length to {new_min_length}: {err_msg}'
            logger.log_error(msg)
            return (ret, msg)
        logger.log_notice(f'Set min password length to {new_min_length}')

        ret, err_msg = self._change_login_password(default_root_password, BMCBase.ROOT_ACCOUNT)
        if ret != RedfishClient.ERR_CODE_OK:
            msg = f'Failed to change root password: {err_msg}'
            logger.log_error(msg)
            self.rf_client.redfish_api_set_min_password_length(saved_min_length)
            return (ret, msg)
        logger.log_notice(f'Changed BMC root password to default: {default_root_password}')

        ret, err_msg = self.rf_client.redfish_api_set_min_password_length(saved_min_length)
        if ret != RedfishClient.ERR_CODE_OK:
            msg = f'Failed to restore min password length to {saved_min_length}: {err_msg}'
            logger.log_error(msg)
            return (ret, msg)
        logger.log_notice(f'Restored min password length to {saved_min_length}')

        return (RedfishClient.ERR_CODE_OK, '')

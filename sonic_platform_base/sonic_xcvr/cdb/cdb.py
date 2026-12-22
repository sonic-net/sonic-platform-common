"""
   cdb.py

   CDB Command handler
"""

import time
from sonic_py_common.syslogger import SysLogger
from ..fields import cdb_consts
from ..xcvr_eeprom import XcvrEeprom

SYSLOG_IDENTIFIER = "Cdb"
log = SysLogger(SYSLOG_IDENTIFIER)
log.logger.propagate = False

class CdbCmdHandler(XcvrEeprom):
    def __init__(self, reader, writer, mem_map):
        super(CdbCmdHandler, self).__init__(reader, writer, mem_map)
        self.last_cmd_status = None

    def read_reply(self, cdb_cmd_id):
        """
        Read a reply from the CDB
        """
        cdb_cmd = self.mem_map.get_cdb_cmd(cdb_cmd_id)
        reply_field = cdb_cmd.get_reply_field()
        if reply_field is not None:
            return self.read(reply_field)
        return None

    def write_cmd(self, cdb_cmd_id, payload=None):
        """
        Write CDB command
        """
        cdb_cmd = self.mem_map.get_cdb_cmd(cdb_cmd_id)
        if payload is not None:
            cmd_bytes = cdb_cmd.encode(payload)
        else:
            cmd_bytes = cdb_cmd.encode()
        # TODO Check the module capability CdbCommandTriggerMethod to write in single I2C transaction
        # Write the bytes starting from the 3rd byte(0x9F:130)
        base_addr = cdb_cmd.getaddr()
        body = cmd_bytes[2:]
        max_write_length = getattr(self, "max_write_length", 0)
        if max_write_length > 0 and len(body) > max_write_length:
            for offset in range(0, len(body), max_write_length):
                chunk = body[offset : offset + max_write_length]
                if self.writer(base_addr + 2 + offset, len(chunk), chunk) is not True:
                    return False
        elif self.writer(base_addr + 2, len(body), body) is not True:
            return False
        # Finally write the first two CMD bytes to trigger CDB processing
        return self.writer(base_addr, 2, cmd_bytes[:2])
    
    def write_epl_page(self, page, data, max_write_length=None):
        """
        Write a page of data to the EPL page
        """
        # Write the data to the specified page and offset
        assert len(data) <= cdb_consts.PAGE_SIZE, \
                                    "Data length exceeds page size"
        assert page >= cdb_consts.EPL_PAGE, \
                    "Page number must be greater than or equal to 0xA0"
        base_offset = (page * cdb_consts.PAGE_SIZE) + 128
        if max_write_length is not None and max_write_length <= 0:
            raise ValueError("max_write_length must be positive")
        if max_write_length is None or max_write_length >= len(data):
            return self.write_raw(base_offset, len(data), data)
        for offset in range(0, len(data), max_write_length):
            chunk = data[offset : offset + max_write_length]
            if self.write_raw(base_offset + offset, len(chunk), chunk) is not True:
                return False
        return True


    def wait_for_cdb_status(self, timeout=None):
        """
        Wait for CDB status to be ready
        Returns False if failed to get the status
        True otherwise
        """
        if timeout is None:
            timeout = cdb_consts.CDB_MAX_ACCESS_HOLD_OFF_PERIOD + cdb_consts.CDB_TIMEOUT_SAFETY_MARGIN
        status = None

        assert timeout > 0, "Timeout must be greater than 0"

        deadline = time.monotonic() + (timeout / 1000.0)
        interval_ms = cdb_consts.CDB_POLL_INTERVAL_MIN

        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return [False, status]

            time.sleep(min(interval_ms / 1000.0, remaining))
            interval_ms = min(interval_ms * 2, cdb_consts.CDB_POLL_INTERVAL_MAX)

            status = self.read(cdb_consts.CDB1_CMD_STATUS)
            if (status is None) or \
                    (True == status[cdb_consts.CDB1_IS_BUSY]):
                continue

            if (True == status[cdb_consts.CDB1_HAS_FAILED]):
                return [True, status]

            # A command result of 0 is reserved: the status is not set yet,
            # or was cleared by a module reset (e.g. Run Firmware Image).
            if status[cdb_consts.CDB1_STATUS] == 0:
                continue

            return [True, status]

    def send_cmd(self, cdb_cmd_id, payload=None, timeout=None):
        """
        Send CDB command, wait for completion and check status
        """
        self.last_cmd_status = None
        # Write the command to the CDB
        if True != self.write_cmd(cdb_cmd_id, payload):
            log.log_notice("Failed to write CDB command: {}".format(cdb_cmd_id))
            return None

        # Wait for the command to complete
        ret, status = self.wait_for_cdb_status(timeout)
        self.last_cmd_status = status
        if not ret:
            log.log_notice("CDB command: {} failed to complete or read status".format(cdb_cmd_id))
            return None

        is_busy = status[cdb_consts.CDB1_IS_BUSY]
        if True == is_busy:
            log.log_notice("CDB command: {} is busy with status: {}".format(cdb_cmd_id, status[cdb_consts.CDB1_STATUS]))
            return False

        is_failed = status[cdb_consts.CDB1_HAS_FAILED]
        if True == is_failed:
            log.log_notice("CDB command: {} failed with status: {}".format(cdb_cmd_id, status[cdb_consts.CDB1_STATUS]))
            return False

        return status[cdb_consts.CDB1_STATUS] == 0x1

    def get_last_cmd_status(self):
        """
        Get the status of the last CDB command
        Returns None if Module failed to reply to I2C command
        """
        status = self.read(cdb_consts.CDB1_COMMAND_RESULT)
        return status

    def get_cmd_status_code(self):
        """
        Get the cached status dict from the last send_cmd call.
        Returns None if no command was sent or I2C failed.
        """
        return self.last_cmd_status

    def enter_password(self, password=cdb_consts.CDB_DEFAULT_PASSWORD):
        """
        Enter host password via CDB command 0001h.
        Returns True if password accepted, False/None otherwise.
        """
        if not isinstance(password, int) or password < 0 or password > 0xFFFFFFFF:
            log.log_notice("Invalid password: must be an integer in range 0..0xFFFFFFFF")
            return False
        payload = {"password": password}
        return self.send_cmd(cdb_consts.CDB_ENTER_PASSWORD_CMD, payload)
    
    def write_lpl_block(self, blkaddr, blkdata, timeout=None):
        """
        Write LPL block
        """
        payload = {
            "blkaddr" : blkaddr,
            "blkdata" : blkdata
        }
        # Send the CDB write firmware LPL command
        return self.send_cmd(cdb_consts.CDB_WRITE_FIRMWARE_LPL_CMD, payload, timeout=timeout)

    def write_epl_pages(self, blkdata, max_write_length=None):
        """
        Write EPL pages starting from page 0xA0
        """
        if len(blkdata) > cdb_consts.EPL_MAX_PAGES * cdb_consts.PAGE_SIZE:
            raise ValueError("Data exceeds maximum number of EPL pages")
        pages = len(blkdata) // cdb_consts.PAGE_SIZE

        for page in range(pages):
            page_data = blkdata[page * cdb_consts.PAGE_SIZE : (page + 1) * cdb_consts.PAGE_SIZE]
            if max_write_length is None:
                ok = self.write_epl_page(page + cdb_consts.EPL_PAGE, page_data)
            else:
                ok = self.write_epl_page(
                    page + cdb_consts.EPL_PAGE, page_data, max_write_length=max_write_length
                )
            if ok is not True:
                raise IOError('Failed to write EPL page {:#04x} of the module'.format(page + cdb_consts.EPL_PAGE))

        # Handle any remaining data that doesn't fit into a full page
        if len(blkdata) % cdb_consts.PAGE_SIZE != 0:
            remaining_data = blkdata[pages * cdb_consts.PAGE_SIZE:]
            if max_write_length is None:
                ok = self.write_epl_page(pages + cdb_consts.EPL_PAGE, remaining_data)
            else:
                ok = self.write_epl_page(
                    pages + cdb_consts.EPL_PAGE, remaining_data, max_write_length=max_write_length
                )
            if ok is not True:
                raise IOError('Failed to write EPL page {:#04x} of the module'.format(pages + cdb_consts.EPL_PAGE))

    def write_epl_block(self, blkaddr, blkdata, timeout=None):
        """
        Write EPL block
        """
        payload = {
            "blkaddr" : blkaddr,
            "blkdata" : blkdata
        }

        # Send the CDB write firmware EPL command
        return self.send_cmd(cdb_consts.CDB_WRITE_FIRMWARE_EPL_CMD, payload, timeout=timeout)

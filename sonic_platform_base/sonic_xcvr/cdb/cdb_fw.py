"""
   cdb_fw.py

   CDB Firmware Management Command handler
   CMD : 0100h to 011Fh
"""

from sonic_py_common.syslogger import SysLogger
from ..fields import cdb_consts
from .cdb import CdbCmdHandler

SYSLOG_IDENTIFIER = "CdbFw"
log = SysLogger(SYSLOG_IDENTIFIER)
log.logger.propagate = False

class CdbFwHandler(CdbCmdHandler):
    def __init__(self, reader, writer, mem_map):
        super(CdbFwHandler, self).__init__(reader, writer, mem_map)
        self.start_payload_size = 0
        self.is_lpl_only = False
        self.is_write_supported = True
        self.rw_length_ext = 0
        self.max_write_length = 0
        self.is_abort_supported = False
        self.timeout_start = None
        self.timeout_abort = None
        self.timeout_write = None
        self.timeout_complete = None

        if self.initFwHandler() is not True:
            raise RuntimeError("Failed to initialize firmware handler")

    def _get_epl_max_payload_size(self):
        """
        Return maximum EPL payload size in bytes from Page 01h:163[3:0]
        (CdbMaxPagesEPL), or None if unavailable or unrecognized.
        """
        if self.mem_map.get_field(cdb_consts.CDB_MAX_PAGES_EPL) is None:
            return None
        max_pages_epl = self.read(cdb_consts.CDB_MAX_PAGES_EPL)
        if max_pages_epl is None:
            return None
        epl_pages = cdb_consts.CDB_MAX_PAGES_EPL_MAP.get(max_pages_epl)
        if epl_pages is None:
            return None
        return epl_pages * cdb_consts.PAGE_SIZE

    def initFwHandler(self):
        """
        Initialize the firmware handler
        """
        if True != self.send_cmd(cdb_consts.CDB_GET_FIRMWARE_MGMT_FEATURES_CMD):
            log.log_notice("Failed to get firmware management features")
            return False

        # Read the firmware management features
        reply = self.read_reply(cdb_consts.CDB_GET_FIRMWARE_MGMT_FEATURES_CMD)
        if reply is None:
            log.log_notice("Failed to read firmware management features")
            return False

        mgmt_features_adv = reply.get(cdb_consts.CDB_FIRMWARE_MGMT_ADV, {})
        write_mechanism = reply[cdb_consts.CDB_WRITE_MECHANISM]
        self.start_payload_size = int(reply[cdb_consts.CDB_START_CMD_PAYLOAD_SIZE])
        self.is_lpl_only = write_mechanism == "LPL"
        self.is_write_supported = write_mechanism in ("LPL", "EPL", "LPL and EPL")
        self.max_write_length = int(reply[cdb_consts.CDB_READ_WRITE_LENGTH_EXT]) + 8
        self.rw_length_ext = self.max_write_length
        self.is_abort_supported = bool(mgmt_features_adv.get(cdb_consts.CDB_ABORT_CMD_SUPPORTED, 0))

        if not self.is_write_supported:
            self.rw_length_ext = 0
        elif self.is_lpl_only:
            self.rw_length_ext = min(cdb_consts.LPL_MAX_PAYLOAD_SIZE, self.rw_length_ext)
        else:
            epl_max_payload = self._get_epl_max_payload_size()
            if epl_max_payload == 0:
                if write_mechanism == "LPL and EPL":
                    log.log_warning(
                        "Module advertises LPL and EPL write mechanism but 0 EPL pages; falling back to LPL"
                    )
                    self.is_lpl_only = True
                    self.rw_length_ext = min(cdb_consts.LPL_MAX_PAYLOAD_SIZE, self.rw_length_ext)
                else:
                    log.log_error("Module advertises EPL write mechanism but 0 EPL pages")
                    return False
            elif epl_max_payload is not None:
                self.rw_length_ext = min(cdb_consts.EPL_MAX_PAYLOAD_SIZE, epl_max_payload)
            else:
                self.rw_length_ext = min(cdb_consts.EPL_MAX_PAYLOAD_SIZE, self.rw_length_ext)

        multiplier = 10 if mgmt_features_adv.get(cdb_consts.CDB_MAX_DURATION_ENCODING, 0) else 1
        duration_start = reply.get(cdb_consts.CDB_MAX_DURATION_START, 0)
        duration_abort = reply.get(cdb_consts.CDB_MAX_DURATION_ABORT, 0)
        duration_write = reply.get(cdb_consts.CDB_MAX_DURATION_WRITE, 0)
        duration_complete = reply.get(cdb_consts.CDB_MAX_DURATION_COMPLETE, 0)
        
        self.timeout_start = duration_start * multiplier + cdb_consts.CDB_TIMEOUT_SAFETY_MARGIN if duration_start else None
        self.timeout_abort = duration_abort * multiplier + cdb_consts.CDB_TIMEOUT_SAFETY_MARGIN if duration_abort else None
        self.timeout_write = duration_write * multiplier + cdb_consts.CDB_TIMEOUT_SAFETY_MARGIN if duration_write else None
        self.timeout_complete = duration_complete * multiplier + cdb_consts.CDB_TIMEOUT_SAFETY_MARGIN if duration_complete else None
        
        return True

    def write_epl_pages(self, blkdata, max_write_length=None):
        """
        Write EPL pages while enforcing the module's EPL capacity and single-transaction write limit.
        """
        if not getattr(self, "is_write_supported", True) or getattr(self, "is_lpl_only", False):
            raise ValueError("Module does not support EPL writes")
        epl_limit = getattr(self, "rw_length_ext", 0)
        if epl_limit > 0 and len(blkdata) > epl_limit:
            raise ValueError(
                "Data length {} exceeds module EPL payload limit {}".format(len(blkdata), epl_limit)
            )
        module_limit = getattr(self, "max_write_length", 0)
        if module_limit > 0:
            if max_write_length is None:
                max_write_length = module_limit
            elif max_write_length > 0:
                max_write_length = min(max_write_length, module_limit)
        return super(CdbFwHandler, self).write_epl_pages(blkdata, max_write_length=max_write_length)

    def get_fw_mgmt_features(self):
        """
        Get firmware management features
        """
        if not getattr(self, "is_write_supported", True) or (self.start_payload_size == 0 and self.rw_length_ext == 0):
            return None
        return (self.start_payload_size, self.rw_length_ext, self.is_lpl_only, self.is_abort_supported)

    def get_firmware_info(self):
        """
        Get firmware information
        """
        if True != self.send_cmd(cdb_consts.CDB_GET_FIRMWARE_INFO_CMD):
            log.log_notice("Failed to get firmware info")
            return False

        # Read the firmware info
        return self.read_reply(cdb_consts.CDB_GET_FIRMWARE_INFO_CMD)

    def start_fw_download(self, imgpath):
        """
        Start firmware download
        :param imgpath: path to the firmware image
        """
        with open(imgpath, 'rb') as fw_file:
            fw_file.seek(0, 2)  # Move to the end of the file
            filesize = fw_file.tell() # Get the file size
            fw_file.seek(0, 0)  # Move back to the start of the file
            # Read the image file header bytes
            header_data = b''
            if self.start_payload_size > 0:
                header_data = fw_file.read(self.start_payload_size)
                if len(header_data) < self.start_payload_size:
                    raise ValueError(f"Firmware image file is too small < {self.start_payload_size} bytes for header")

        # Verify the header with the module
        payload = {
            "imgsize" : filesize,
            "imghdr" : header_data
        }

        # Send the CDB start firmware download command
        return self.send_cmd(cdb_consts.CDB_START_FIRMWARE_DOWNLOAD_CMD, payload,
                            timeout=self.timeout_start)

    def download_fw_image(self, imgpath):
        """
        Download firmware image using the CDB command(LPL or EPL)
        :param imgpath: path to the firmware image
        """
        if not getattr(self, "is_write_supported", True):
            log.log_error("Module does not support firmware write mechanism")
            return False, 0

        try:
            with open(imgpath, 'rb') as fw_file:
                # Step 1. Read the initial payload (header)
                # TODO Skip the header using fseek
                header_data = None
                if self.start_payload_size > 0:
                    header_data = fw_file.read(self.start_payload_size)
                    if len(header_data) < self.start_payload_size:
                        raise ValueError(f"Firmware image file is too small: expected at least {self.start_payload_size} bytes for header")

                # 2 Read and write firmware data in chunks, handling partial chunks
                blkaddr = 0
                while True:
                    # Read a chunk of data up to self.rw_length_ext bytes
                    blkdata = fw_file.read(self.rw_length_ext)

                    # Exit loop if no more data
                    if not blkdata:
                        break

                    # TODO Handle LPL only supported case
                    # TODO Handle auto paging for EPL
                    # Write the block data to the EPL
                    if self.is_lpl_only:
                        if True != self.write_lpl_block(blkaddr, blkdata, timeout=self.timeout_write):
                            log.log_error("Failed to write LPL block at address {}".format(blkaddr))
                            return False, blkaddr
                    else:
                        # For EPL, write the data in pages
                        self.write_epl_pages(blkdata)
                        if True != self.write_epl_block(blkaddr, blkdata, timeout=self.timeout_write):
                            log.log_error("Failed to write EPL block at address {}".format(blkaddr))
                            return False, blkaddr

                    # Update address for next chunk by the actual number of bytes written
                    blkaddr += len(blkdata)

                return True, blkaddr  # Return success and total bytes written

        except FileNotFoundError:
            log.log_error("Firmware image file not found: {}".format(imgpath))
            return False, 0
        except ValueError as ve:
            log.log_error("Error: {}".format(ve))
            return False, 0
        except Exception as e:
            log.log_error("Error downloading firmware image: {}".format(e))
            self.abort_fw_download()  # Abort on error
        return False, 0

    def run_fw_image(self, runmode=0x0, resetdelay=512):
        """
        Run the firmware image(default is non-hitless reset)
        :param runmode: 0x0: run the image, 0x1:
        reset the module, 0x2: run and reset
        :param resetdelay: delay in ms before module reset
        """
        payload = {
            "runmode" : runmode,
            "delay" : resetdelay
        }

        # Send the CDB run firmware image command
        return self.send_cmd(cdb_consts.CDB_RUN_FIRMWARE_IMAGE_CMD, payload,
                            timeout=cdb_consts.CDB_RUN_FIRMWARE_CMD_TIMEOUT)

    def complete_fw_download(self):
        """
        Complete the firmware download
        """
        # Send the CDB complete firmware download command
        return self.send_cmd(cdb_consts.CDB_COMPLETE_FIRMWARE_DOWNLOAD_CMD,
                            timeout=self.timeout_complete)

    def commit_fw_image(self):
        return self.send_cmd(cdb_consts.CDB_COMMIT_FIRMWARE_IMAGE_CMD)

    def abort_fw_download(self):
        return self.send_cmd(cdb_consts.CDB_ABORT_FIRMWARE_DOWNLOAD_CMD,
                            timeout=self.timeout_abort)


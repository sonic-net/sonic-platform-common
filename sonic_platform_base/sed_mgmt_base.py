"""
    sed_mgmt_base.py

    Base class for SED (Self-Encrypting Drive) password management.
    Platform-specific SedMgmt implementations override the abstract getters.
"""


import subprocess
from sonic_py_common.syslogger import SysLogger


logger = SysLogger('sed_mgmt_base')


SED_CONFIG_PATH = '/etc/sonic/sed_config.conf'


def _read_sed_config_value(key):
    """Read a key=value from SED config file. Returns value or None."""
    try:
        with open(SED_CONFIG_PATH) as f:
            for line in f:
                line = line.strip()
                if line.startswith(key + '='):
                    return line.split('=', 1)[1].strip() or None
    except Exception:
        pass
    return None


class SedMgmtBase:
    """
    Base class for SED password management.
    Implements change_sed_password, reset_sed_password, and wipe_ssd using abstract getters.
    """

    SED_PW_CHANGE_SCRIPT = '/usr/local/bin/sed_pw_change.sh'
    SED_PW_RESET_SCRIPT = '/usr/local/bin/sed_pw_reset.sh'
    SSD_ERASE_SCRIPT = '/usr/local/bin/ssd_erase.sh'

    def get_min_sed_password_len(self):
        """
        Return minimum allowed SED password length.

        Returns:
            int: Minimum length (e.g. 8).
        """
        raise NotImplementedError

    def get_max_sed_password_len(self):
        """
        Return maximum allowed SED password length.

        Returns:
            int: Maximum length (e.g. 124).
        """
        raise NotImplementedError

    def get_default_sed_password(self):
        """
        Return the platform default SED password.

        Returns:
            str: Default password, or None on failure.
        """
        raise NotImplementedError

    def get_psid(self):
        """
        Return the SED PSID (Physical Security ID) for this platform.

        Returns:
            str: PSID string, or None if it cannot be retrieved.
        """
        raise NotImplementedError

    def get_tpm_bank_a_address(self):
        """
        Return TPM bank A persistent handle for SED password (e.g. 0x81010001).

        Returns:
            str: TPM bank A address.
        """
        return _read_sed_config_value('tpm_bank_a')

    def get_tpm_bank_b_address(self):
        """
        Return TPM bank B persistent handle for SED password (e.g. 0x81010002).

        Returns:
            str: TPM bank B address.
        """
        return _read_sed_config_value('tpm_bank_b')

    def _run_sed_pw_script(self, script, bank_a, bank_b, password, action):
        """
        Run a SED password script, passing the password on stdin.

        The password never goes on argv, which is world-readable, and is
        never written to the log. The script's stderr is discarded rather than
        logged, since it may carry secrets that a redaction cannot match; the
        scripts log their own sanitized context to syslog.

        Returns:
            bool: True if the script succeeded, False otherwise.
        """
        if '\n' in password or '\0' in password:
            logger.log_error(f"SED password contains a newline or NUL character; refusing to {action} it.")
            return False
        result = subprocess.run(
            [script, '-a', bank_a, '-b', bank_b],
            input=f'SED_PW={password}\n',
            universal_newlines=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
        )
        if result.returncode != 0:
            logger.log_error(f"Failed to {action} SED password: {script} exited with status {result.returncode}")
            return False
        return True

    def change_sed_password(self, new_password):
        """
        Change the SED password. Validates length and runs the common script.

        Args:
            new_password (str): The new password to set.

        Returns:
            bool: True if successful, False otherwise.
        """
        try:
            min_len = self.get_min_sed_password_len()
            max_len = self.get_max_sed_password_len()
            if len(new_password) < min_len or len(new_password) > max_len:
                logger.log_error(f"SED password length is not valid: {len(new_password)}. min_len: {min_len}, max_len: {max_len}")
                return False
            bank_a = self.get_tpm_bank_a_address()
            bank_b = self.get_tpm_bank_b_address()
            if not bank_a or not bank_b:
                logger.log_error(f"TPM bank address is not valid: bank_a: {bank_a}, bank_b: {bank_b}. Check {SED_CONFIG_PATH}.")
                return False
            return self._run_sed_pw_script(self.SED_PW_CHANGE_SCRIPT, bank_a, bank_b, new_password, 'change')
        except Exception as e:
            logger.log_error(f"Failed to change SED password: {type(e).__name__}")
            return False

    def reset_sed_password(self):
        """
        Reset the SED password to the platform default.

        Returns:
            bool: True if successful, False otherwise.
        """
        try:
            default_pw = self.get_default_sed_password()
            if not default_pw:
                logger.log_error("Failed to get default SED password.")
                return False
            bank_a = self.get_tpm_bank_a_address()
            bank_b = self.get_tpm_bank_b_address()
            if not bank_a or not bank_b:
                logger.log_error(f"TPM bank address is not valid: bank_a: {bank_a}, bank_b: {bank_b}. Check {SED_CONFIG_PATH}.")
                return False
            return self._run_sed_pw_script(self.SED_PW_RESET_SCRIPT, bank_a, bank_b, default_pw, 'reset')
        except Exception as e:
            logger.log_error(f"Failed to reset SED password: {type(e).__name__}")
            return False

    def wipe_ssd(self):
        """
        Graceful SSD wipe: crypto erase (PSID revert) + NVMe block erase.

        Returns:
            bool: True on success, False otherwise.
        """
        try:
            psid = self.get_psid()
            if not psid:
                logger.log_error("Failed to get PSID from platform.")
                return False
            default_pw = self.get_default_sed_password()
            if not default_pw:
                logger.log_error("Failed to get default SED password.")
                return False
            bank_a = self.get_tpm_bank_a_address()
            bank_b = self.get_tpm_bank_b_address()
            if not bank_a or not bank_b:
                logger.log_error(f"TPM bank address is not valid: bank_a: {bank_a}, bank_b: {bank_b}. Check {SED_CONFIG_PATH}.")
                return False
            # The default password and PSID go to the script on stdin, not on argv which is world-readable
            secrets = {'SED_DEFAULT_PW': default_pw, 'SED_PSID': psid}
            if any('\n' in value for value in secrets.values()):
                logger.log_error("SED secret contains a newline; refusing to start SSD erase.")
                return False
            subprocess.run(
                [self.SSD_ERASE_SCRIPT, '-a', bank_a, '-b', bank_b],
                input=''.join(f'{key}={value}\n' for key, value in secrets.items()),
                universal_newlines=True,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                start_new_session=True,
                check=True,
            )
            return True
        except Exception as e:
            logger.log_error(f"Failed to wipe SSD: {e}")
            return False

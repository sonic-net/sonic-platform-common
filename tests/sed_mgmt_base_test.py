"""
    sed_mgmt_base_test.py

    Unit tests for SedMgmtBase class.
"""

import subprocess
import sys
import pytest
if sys.version_info.major == 3:
    from unittest import mock
else:
    import mock

try:
    from sonic_py_common import syslogger
except ImportError:
    sys.modules['sonic_py_common'] = mock.MagicMock()
    sys.modules['sonic_py_common.syslogger'] = mock.MagicMock()

from sonic_platform_base.sed_mgmt_base import (
    SedMgmtBase,
    _read_sed_config_value,
)


class TestSedMgmtBase:
    """Test class for SedMgmtBase."""

    def test_abstract_methods_raise_not_implemented(self):
        """Test that abstract getters raise NotImplementedError."""
        class IncompleteSedMgmt(SedMgmtBase):
            pass

        sed = IncompleteSedMgmt()
        not_implemented_methods = [
            [sed.get_min_sed_password_len],
            [sed.get_max_sed_password_len],
            [sed.get_default_sed_password],
            [sed.get_psid],
        ]
        for method_list in not_implemented_methods:
            with pytest.raises(NotImplementedError):
                method_list[0]()

    @mock.patch('sonic_platform_base.sed_mgmt_base._read_sed_config_value')
    def test_get_tpm_bank_addresses_from_config(self, mock_read):
        """Test that base get_tpm_bank_a/b use config reader."""
        mock_read.side_effect = lambda k: {'tpm_bank_a': '0x81010001', 'tpm_bank_b': '0x81010002'}.get(k)
        class IncompleteSedMgmt(SedMgmtBase):
            def get_min_sed_password_len(self):
                return 8
            def get_max_sed_password_len(self):
                return 124
            def get_default_sed_password(self):
                return None

        sed = IncompleteSedMgmt()
        assert sed.get_tpm_bank_a_address() == '0x81010001'
        assert sed.get_tpm_bank_b_address() == '0x81010002'
        assert mock_read.call_count == 2


class ConcreteSedMgmt(SedMgmtBase):
    """Concrete implementation of SedMgmtBase for testing."""

    def get_min_sed_password_len(self):
        return 8

    def get_max_sed_password_len(self):
        return 124

    def get_default_sed_password(self):
        return 'default_secret'

    def get_psid(self):
        return 'PSID1234567890ABCDEF1234567890ABCDEF'

    def get_tpm_bank_a_address(self):
        return '0x81010001'

    def get_tpm_bank_b_address(self):
        return '0x81010002'


class TestSedMgmtBaseWithConcrete:
    """Test SedMgmtBase methods that require concrete implementation."""

    def test_change_sed_password_length_too_short(self):
        """Test change_sed_password returns False when password too short."""
        sed = ConcreteSedMgmt()
        assert sed.change_sed_password('short') is False

    def test_change_sed_password_length_too_long(self):
        """Test change_sed_password returns False when password too long."""
        sed = ConcreteSedMgmt()
        long_pw = 'a' * 125
        assert sed.change_sed_password(long_pw) is False

    def test_change_sed_password_missing_bank_a(self):
        """Test change_sed_password returns False when bank_a is missing."""
        sed = ConcreteSedMgmt()
        with mock.patch.object(sed, 'get_tpm_bank_a_address', return_value=None):
            assert sed.change_sed_password('valid_password_123') is False

    def test_change_sed_password_missing_bank_b(self):
        """Test change_sed_password returns False when bank_b is missing."""
        sed = ConcreteSedMgmt()
        with mock.patch.object(sed, 'get_tpm_bank_b_address', return_value=''):
            assert sed.change_sed_password('valid_password_123') is False

    @mock.patch('subprocess.run')
    def test_change_sed_password_success(self, mock_run):
        """Test change_sed_password succeeds and passes the password on stdin, not argv."""
        mock_run.return_value = mock.MagicMock(returncode=0, stderr='')
        sed = ConcreteSedMgmt()
        result = sed.change_sed_password('valid_password_123')
        assert result is True
        mock_run.assert_called_once()
        call_args = mock_run.call_args[0][0]
        assert call_args == [SedMgmtBase.SED_PW_CHANGE_SCRIPT, '-a', '0x81010001', '-b', '0x81010002']
        assert '-p' not in call_args
        assert 'valid_password_123' not in call_args
        assert mock_run.call_args[1]['input'] == 'SED_PW=valid_password_123\n'

    @mock.patch('subprocess.run')
    def test_change_sed_password_script_fails(self, mock_run):
        """Test change_sed_password returns False when the script fails, logging only the exit status."""
        mock_run.return_value = mock.MagicMock(returncode=1, stderr='bad pw valid_password_123 old_tpm_secret')
        sed = ConcreteSedMgmt()
        with mock.patch('sonic_platform_base.sed_mgmt_base.logger') as mock_logger:
            assert sed.change_sed_password('valid_password_123') is False
        logged = ' '.join(str(c) for c in mock_logger.log_error.call_args_list)
        assert 'valid_password_123' not in logged
        assert 'old_tpm_secret' not in logged
        assert 'status 1' in logged
        assert mock_run.call_args[1]['stderr'] == subprocess.DEVNULL

    @mock.patch('subprocess.run')
    def test_change_sed_password_newline_rejected(self, mock_run):
        """Test change_sed_password refuses a password containing a newline."""
        sed = ConcreteSedMgmt()
        assert sed.change_sed_password('valid_pass' + '\n' + 'word_123') is False
        mock_run.assert_not_called()

    @mock.patch('subprocess.run')
    def test_change_sed_password_exception_not_logged(self, mock_run):
        """Test an unexpected exception does not log its message, which may carry the password."""
        mock_run.side_effect = ValueError('valid_password_123')
        sed = ConcreteSedMgmt()
        with mock.patch('sonic_platform_base.sed_mgmt_base.logger') as mock_logger:
            assert sed.change_sed_password('valid_password_123') is False
        logged = ' '.join(str(c) for c in mock_logger.log_error.call_args_list)
        assert 'valid_password_123' not in logged

    @mock.patch('subprocess.run')
    def test_change_sed_password_nul_rejected(self, mock_run):
        """Test change_sed_password refuses a password containing a NUL character."""
        sed = ConcreteSedMgmt()
        assert sed.change_sed_password('valid_pass' + '\0' + 'word_123') is False
        mock_run.assert_not_called()

    @mock.patch('subprocess.run')
    def test_reset_sed_password_exception_not_logged(self, mock_run):
        """Test an unexpected exception during reset does not log its message."""
        mock_run.side_effect = ValueError('default_secret')
        sed = ConcreteSedMgmt()
        with mock.patch('sonic_platform_base.sed_mgmt_base.logger') as mock_logger:
            assert sed.reset_sed_password() is False
        logged = ' '.join(str(c) for c in mock_logger.log_error.call_args_list)
        assert 'default_secret' not in logged

    def test_reset_sed_password_no_default(self):
        """Test reset_sed_password returns False when default password is None."""
        sed = ConcreteSedMgmt()
        with mock.patch.object(sed, 'get_default_sed_password', return_value=None):
            assert sed.reset_sed_password() is False

    def test_reset_sed_password_missing_bank_a(self):
        """Test reset_sed_password returns False when bank_a is missing."""
        sed = ConcreteSedMgmt()
        with mock.patch.object(sed, 'get_tpm_bank_a_address', return_value=None):
            assert sed.reset_sed_password() is False

    @mock.patch('subprocess.run')
    def test_reset_sed_password_success(self, mock_run):
        """Test reset_sed_password succeeds and passes the default password on stdin, not argv."""
        mock_run.return_value = mock.MagicMock(returncode=0, stderr='')
        sed = ConcreteSedMgmt()
        result = sed.reset_sed_password()
        assert result is True
        mock_run.assert_called_once()
        call_args = mock_run.call_args[0][0]
        assert call_args == [SedMgmtBase.SED_PW_RESET_SCRIPT, '-a', '0x81010001', '-b', '0x81010002']
        assert '-p' not in call_args
        assert 'default_secret' not in call_args
        assert mock_run.call_args[1]['input'] == 'SED_PW=default_secret\n'

    @mock.patch('subprocess.run')
    def test_reset_sed_password_script_fails(self, mock_run):
        """Test reset_sed_password returns False when the script fails, logging only the exit status."""
        mock_run.return_value = mock.MagicMock(returncode=1, stderr='error default_secret old_tpm_secret')
        sed = ConcreteSedMgmt()
        with mock.patch('sonic_platform_base.sed_mgmt_base.logger') as mock_logger:
            assert sed.reset_sed_password() is False
        logged = ' '.join(str(c) for c in mock_logger.log_error.call_args_list)
        assert 'default_secret' not in logged
        assert 'old_tpm_secret' not in logged
        assert 'status 1' in logged
        assert mock_run.call_args[1]['stderr'] == subprocess.DEVNULL


class TestSedMgmtBaseWipeSsd:
    """Test SedMgmtBase.wipe_ssd."""

    @mock.patch('subprocess.run')
    def test_wipe_ssd_success(self, mock_run):
        """wipe_ssd puts the TPM banks on argv, the secrets on stdin, and returns True."""
        sed = ConcreteSedMgmt()
        assert sed.wipe_ssd() is True
        mock_run.assert_called_once()
        call_args = mock_run.call_args[0][0]
        kwargs = mock_run.call_args[1]
        assert call_args[0] == SedMgmtBase.SSD_ERASE_SCRIPT
        assert call_args[call_args.index('-a') + 1] == '0x81010001'
        assert call_args[call_args.index('-b') + 1] == '0x81010002'
        assert kwargs['input'] == ('SED_DEFAULT_PW=default_secret\n'
                                   'SED_PSID=PSID1234567890ABCDEF1234567890ABCDEF\n')
        # start_new_session=True is critical: wipe must survive SSH drop.
        assert kwargs.get('start_new_session') is True
        assert kwargs.get('check') is True

    @mock.patch('subprocess.run')
    def test_wipe_ssd_keeps_secrets_off_argv(self, mock_run):
        """Secrets must not reach argv: /proc/<pid>/cmdline is world-readable."""
        sed = ConcreteSedMgmt()
        assert sed.wipe_ssd() is True
        call_args = mock_run.call_args[0][0]
        assert 'default_secret' not in call_args
        assert 'PSID1234567890ABCDEF1234567890ABCDEF' not in call_args
        assert '-p' not in call_args
        assert '-s' not in call_args

    @mock.patch('subprocess.run')
    def test_wipe_ssd_rejects_newline_in_secret(self, mock_run):
        """A newline in a secret would forge extra KEY=VALUE lines on stdin."""
        sed = ConcreteSedMgmt()
        with mock.patch.object(sed, 'get_psid', return_value='PSID\nSED_DEFAULT_PW=forged'):
            assert sed.wipe_ssd() is False
        mock_run.assert_not_called()

    @mock.patch('subprocess.run')
    def test_wipe_ssd_preserves_quotes_and_backslashes(self, mock_run):
        """Newline is the only rejected byte; the KEY=VALUE form quotes nothing, so
        quotes and backslashes must reach the script verbatim rather than mangled."""
        awkward = r'a\"b\\c "d" $e `f` g=h'
        sed = ConcreteSedMgmt()
        with mock.patch.object(sed, 'get_psid', return_value=awkward):
            assert sed.wipe_ssd() is True
        assert f'SED_PSID={awkward}\n' in mock_run.call_args[1]['input']

    def test_wipe_ssd_no_psid(self):
        """wipe_ssd returns False when PSID is not available."""
        sed = ConcreteSedMgmt()
        with mock.patch.object(sed, 'get_psid', return_value=None):
            assert sed.wipe_ssd() is False

    def test_wipe_ssd_no_default_password(self):
        """wipe_ssd returns False when default password is not available."""
        sed = ConcreteSedMgmt()
        with mock.patch.object(sed, 'get_default_sed_password', return_value=None):
            assert sed.wipe_ssd() is False

    def test_wipe_ssd_missing_bank_a(self):
        """wipe_ssd returns False when bank_a is missing."""
        sed = ConcreteSedMgmt()
        with mock.patch.object(sed, 'get_tpm_bank_a_address', return_value=None):
            assert sed.wipe_ssd() is False

    def test_wipe_ssd_missing_bank_b(self):
        """wipe_ssd returns False when bank_b is missing."""
        sed = ConcreteSedMgmt()
        with mock.patch.object(sed, 'get_tpm_bank_b_address', return_value=''):
            assert sed.wipe_ssd() is False

    @mock.patch('subprocess.run')
    def test_wipe_ssd_script_fails(self, mock_run):
        """wipe_ssd returns False when ssd_erase.sh exits non-zero."""
        import subprocess
        mock_run.side_effect = subprocess.CalledProcessError(11, 'ssd_erase.sh')
        sed = ConcreteSedMgmt()
        assert sed.wipe_ssd() is False


class TestReadSedConfigValue:
    """Test _read_sed_config_value helper."""

    def test_read_sed_config_value_missing_file(self):
        """Test _read_sed_config_value returns None when file is missing."""
        with mock.patch('builtins.open', side_effect=OSError(2, 'No such file')):
            assert _read_sed_config_value('tpm_bank_a') is None

    def test_read_sed_config_value_found(self):
        """Test _read_sed_config_value returns value when key present."""
        with mock.patch('builtins.open', mock.mock_open(read_data='tpm_bank_a=0x81010001\ntpm_bank_b=0x81010002\n')):
            assert _read_sed_config_value('tpm_bank_a') == '0x81010001'
            assert _read_sed_config_value('tpm_bank_b') == '0x81010002'

    def test_read_sed_config_value_key_missing(self):
        """Test _read_sed_config_value returns None when key not in file."""
        with mock.patch('builtins.open', mock.mock_open(read_data='other=value\n')):
            assert _read_sed_config_value('tpm_bank_a') is None

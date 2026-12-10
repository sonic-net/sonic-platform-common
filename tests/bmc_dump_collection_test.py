"""
    bmc_dump_collection_test.py

    Unit tests for BMCBase.collect_auto_generated_dumps() and the dump entry calls of
    RedfishClient. In most tests, a fake BMC replaces curl at subprocess.Popen: it answers each
    command as curl would (the status line on stdout, the --output file, the exit code) and
    records the argument lists. The last class runs the real curl against a local HTTP server.
"""

import http.server
import json
import os
import subprocess
import sys
import threading
from unittest import mock

import pytest

try:
    from sonic_py_common import logger  # noqa: F401
except ImportError:
    sys.modules['sonic_py_common'] = mock.MagicMock()
    sys.modules['sonic_py_common.logger'] = mock.MagicMock()

from sonic_platform_base.bmc_base import BMCBase
from sonic_platform_base.redfish_client import RedfishClient


BMC_IP = '169.254.0.1'
SESSIONS = '/redfish/v1/SessionService/Sessions'
SESSION_ID = 'session1'
DUMP_SERVICE = '/redfish/v1/Managers/BMC_0/LogServices/Dump'
ENTRIES = f'{DUMP_SERVICE}/Entries'
OK = RedfishClient.ERR_CODE_OK
CURL_TIMED_OUT = RedfishClient.CURL_ERR_OPERATION_TIMEDOUT
CURL_NO_CONNECTION = RedfishClient.CURL_ERR_FAILED_CONNECT_TO_HOST
CURL_FILESIZE_EXCEEDED = RedfishClient.CURL_ERR_FILESIZE_EXCEEDED

ZSTD = b'\x28\xb5\x2f\xfd' + b'zstd-dump-payload'
XZ = b'\xfd\x37\x7a\x58\x5a\x00' + b'xz-dump-payload'
GZIP = b'\x1f\x8b' + b'gzip-dump-payload'
PLAIN = b'plain-dump-payload'


class Reply:
    """One curl answer: the body (bytes, str or JSON-able), its HTTP status, curl's exit code and the
    seconds the transfer takes on the fake clock. A non-zero exit code answers with no status line.
    unlimited: curl does not apply --max-filesize to this reply, as an old curl does not for a reply
    without Content-Length."""

    def __init__(self, body=b'', status=200, exit_code=0, seconds=0, unlimited=False):
        if isinstance(body, (dict, list)):
            body = json.dumps(body)
        self.body = body.encode() if isinstance(body, str) else body
        self.status, self.exit_code, self.seconds, self.unlimited = status, exit_code, seconds, unlimited


def login_ok():
    headers = '\r\n'.join(['HTTP/1.1 201 Created', 'X-Auth-Token: token1', f'Location: {SESSIONS}/{SESSION_ID}',
                           'Content-Type: application/json'])
    return Reply(headers + '\r\n\r\n' + json.dumps({'Id': SESSION_ID}), 201)


def logout_ok():
    return Reply({'@Message.ExtendedInfo': [{'MessageId': 'Base.1.0.Success'}]})


def redfish_error(status, code, message):
    return Reply({'error': {'code': f'Base.1.19.{code}', 'message': message,
                            '@Message.ExtendedInfo': [{'MessageId': f'Base.1.19.{code}', 'Message': message}]}},
                 status)


def member(entry_id, originator_type='absent', size=None, created='2026-10-05T15:10:01+00:00'):
    """One dump entry as bmcweb lists it; 'absent' leaves OriginatorType out, as for a crash dump"""
    entry = {'@odata.id': f'{ENTRIES}/{entry_id}', 'Id': entry_id, 'Created': created,
             'DiagnosticDataType': 'Manager', 'EntryType': 'Event',
             'AdditionalDataURI': f'{ENTRIES}/{entry_id}/attachment'}
    if originator_type != 'absent':
        entry['OriginatorType'] = originator_type
    if size is not None:
        entry['AdditionalDataSizeBytes'] = size
    return entry


def collection(*members):
    return Reply({'@odata.id': ENTRIES, 'Members': list(members), 'Members@odata.count': len(members)})


class Call:
    """One curl run: its argument list, with the method, path, limits, headers and output file picked out"""

    def __init__(self, argv):
        self.argv = argv
        self.method = next((argv[i + 1] for i, a in enumerate(argv) if a in ('-X', '--request')), 'GET')
        self.path = next(a for a in argv if a.startswith('https://')).split(BMC_IP, 1)[1]
        self.timeout = int(argv[argv.index('-m') + 1]) if '-m' in argv else None
        self.max_filesize = int(argv[argv.index('--max-filesize') + 1]) if '--max-filesize' in argv else None
        self.headers = [argv[i + 1] for i, a in enumerate(argv) if a == '-H']
        self.output = argv[argv.index('--output') + 1] if '--output' in argv else None


class FakeBmc:
    """Answers curl runs per (method, path), in order, repeating the last. Like curl, it does not start a
    transfer that is larger than --max-filesize. The clock advances by each reply's seconds."""

    def __init__(self):
        self.routes = {('POST', SESSIONS): [login_ok()], ('DELETE', f'{SESSIONS}/{SESSION_ID}'): [logout_ok()]}
        self.calls = []
        self.now = 1000.0

    def on(self, method, path, *replies):
        self.routes[(method, path)] = list(replies)

    def entries(self, *members):
        self.on('GET', ENTRIES, collection(*members))
        return self

    def dump(self, entry_id, payload, **kwargs):
        self.on('GET', f'{ENTRIES}/{entry_id}/attachment', Reply(payload, **kwargs))
        return self

    def popen(self, argv, **kwargs):
        call = Call(list(argv))
        self.calls.append(call)
        queue = self.routes.get((call.method, call.path))
        reply = (queue.pop(0) if len(queue) > 1 else queue[0]) if queue else Reply(status=404)
        self.now += reply.seconds
        process = mock.Mock()
        stdout, stderr, process.returncode = b'', b'', reply.exit_code
        if not reply.exit_code and not reply.unlimited and call.max_filesize is not None \
                and len(reply.body) > call.max_filesize:
            process.returncode = CURL_FILESIZE_EXCEEDED
        if process.returncode:
            stderr = f'curl: ({process.returncode}) failed'.encode()
        elif call.output is None:
            stdout = reply.body
        elif os.path.isdir(os.path.dirname(call.output)):
            with open(call.output, 'wb') as f:
                f.write(reply.body)
        else:
            stderr, process.returncode = b'curl: (23) Failure writing output to destination', 23
        if not process.returncode:
            stdout += f'\nHTTP Status Code: {reply.status}'.encode()
        process.communicate.return_value = (stdout, stderr)
        return process

    def sent(self, method, path=None):
        return [c for c in self.calls if c.method == method and (path is None or c.path == path)]

    def downloads(self):
        return [c.path.split('/')[-2] for c in self.sent('GET') if c.path.endswith('/attachment')]


class FakeBMCDevice(BMCBase):

    def _get_login_user_callback(self):
        return 'testuser'

    def _get_login_password_callback(self):
        return 'TestPass123!'

    def _get_default_root_password(self):
        return 'default'

    def get_firmware_id(self):
        return 'FW_BMC_0'

    def _get_eeprom_id(self):
        return 'BMC_0'


@pytest.fixture
def bmc():
    fake = FakeBmc()
    with mock.patch('subprocess.Popen', side_effect=fake.popen), \
         mock.patch('sonic_platform_base.bmc_base.time', mock.Mock(monotonic=lambda: fake.now)):
        yield fake


@pytest.fixture(autouse=True)
def openbmc():
    """The BMC of these tests runs OpenBMC, unless a test says otherwise"""
    with mock.patch.object(BMCBase, '_is_sonic_bmc_os', return_value=False):
        yield


@pytest.fixture
def device(bmc):
    return FakeBMCDevice(BMC_IP)


@pytest.fixture
def dest(tmp_path):
    path = tmp_path / 'auto_generated_dumps'
    path.mkdir()
    return str(path)


def files(dest):
    return sorted(os.listdir(dest))


def record(result, entry_id):
    return next(r for r in result['entries'] if r['id'] == entry_id)


def outcome(result, entry_id):
    return (record(result, entry_id)['result'], record(result, entry_id)['reason'])


def logged(log_method):
    return [str(call.args[0]) for call in log_method.call_args_list]


class TestSelectionAndNaming:

    def test_collects_every_entry_that_is_not_client_highest_id_first(self, bmc, device, dest):
        bmc.entries(member('7', size=len(ZSTD)), member('12', 'Internal', len(XZ)), member('9', 'Client', 4096),
                    member('10', size=len(GZIP)), member('3', size=len(PLAIN)))
        bmc.dump('7', ZSTD).dump('12', XZ).dump('10', GZIP).dump('3', PLAIN)
        ret, result = device.collect_auto_generated_dumps(dest)
        assert (ret, result['stage']) == (OK, 'ok')
        assert sorted(result) == ['entries', 'members', 'stage']
        assert bmc.downloads() == ['12', '10', '7', '3']
        assert files(dest) == ['bmc_auto_generated_dump_10.tar.gz', 'bmc_auto_generated_dump_12.tar.xz',
                               'bmc_auto_generated_dump_3.bin', 'bmc_auto_generated_dump_7.tar.zst']
        with open(os.path.join(dest, 'bmc_auto_generated_dump_7.tar.zst'), 'rb') as f:
            assert f.read() == ZSTD
        assert record(result, '9') == {'id': '9', 'created': '2026-10-05T15:10:01+00:00', 'originator_type': 'Client',
                                       'size': 4096, 'selected': False, 'result': 'not-selected', 'reason': '',
                                       'path': None}
        assert record(result, '12') == {'id': '12', 'created': '2026-10-05T15:10:01+00:00',
                                        'originator_type': 'Internal', 'size': len(XZ), 'selected': True,
                                        'result': 'downloaded', 'reason': '',
                                        'path': os.path.join(dest, 'bmc_auto_generated_dump_12.tar.xz')}
        assert [m['Id'] for m in result['members']] == ['7', '12', '9', '10', '3']    # as listed
        assert len(bmc.sent('POST', SESSIONS)) == 1
        assert len(bmc.sent('DELETE', f'{SESSIONS}/{SESSION_ID}')) == 1

    def test_the_curl_commands_of_the_two_calls(self, bmc, device, dest):
        bmc.entries(member('7', size=len(ZSTD))).dump('7', ZSTD)
        device.collect_auto_generated_dumps(dest)
        listing = bmc.sent('GET', ENTRIES)[0]
        assert (listing.argv[0], listing.timeout, listing.max_filesize, listing.output) == \
            (BMCBase.CURL_PATH, RedfishClient.DEFAULT_TIMEOUT, 4 * 1024 * 1024, None)
        download = bmc.sent('GET', f'{ENTRIES}/7/attachment')[0]
        assert (download.output, download.timeout, download.max_filesize) == \
            (os.path.join(dest, '7.part'), BMCBase.DUMP_ALLOWANCE_SECONDS, BMCBase.DUMP_MAX_TOTAL_BYTES)
        assert (BMCBase.DUMP_ALLOWANCE_SECONDS, BMCBase.DUMP_MAX_TOTAL_BYTES) == (30, 32 * 1024 * 1024)
        for call in (listing, download):
            assert 'X-Auth-Token: token1' in call.headers
            assert '--location' not in call.argv and '-L' not in call.argv
            assert '--compressed' not in call.argv
            assert not any(h.startswith('Accept-Encoding') for h in call.headers)

    @pytest.mark.parametrize('size', [None, 0, -5, '17'], ids=['absent', 'zero', 'negative', 'string'])
    def test_an_entry_without_a_size_above_zero_is_downloaded(self, bmc, device, dest, size):
        bmc.entries(member('7', size=size)).dump('7', ZSTD)
        ret, result = device.collect_auto_generated_dumps(dest)
        assert (ret, outcome(result, '7'), record(result, '7')['size']) == (OK, ('downloaded', ''), None)
        assert files(dest) == ['bmc_auto_generated_dump_7.tar.zst']

    def test_a_file_of_the_same_name_is_replaced(self, bmc, device, dest):
        with open(os.path.join(dest, 'bmc_auto_generated_dump_7.tar.zst'), 'wb') as f:
            f.write(b'older')
        bmc.entries(member('7', size=len(ZSTD))).dump('7', ZSTD)
        device.collect_auto_generated_dumps(dest)
        assert files(dest) == ['bmc_auto_generated_dump_7.tar.zst']
        with open(os.path.join(dest, 'bmc_auto_generated_dump_7.tar.zst'), 'rb') as f:
            assert f.read() == ZSTD

    def test_non_numeric_ids_follow_the_numeric_ones_as_listed(self, bmc, device, dest):
        bmc.entries(member('b', created='2026-10-05T15:00:00+00:00'), member('2'),
                    member('a', created='2026-10-06T15:00:00+00:00'), member('10'))
        bmc.dump('b', PLAIN).dump('2', PLAIN).dump('a', PLAIN).dump('10', PLAIN)
        device.collect_auto_generated_dumps(dest)
        assert bmc.downloads() == ['10', '2', 'b', 'a']

    @pytest.mark.parametrize('originator_type, selected', [('absent', True), (None, True), ('Internal', True),
                                                           ('SupportingService', True), ('client', True),
                                                           ('Client', False)])
    def test_every_originator_type_but_client_is_selected(self, bmc, device, dest, originator_type, selected):
        bmc.entries(member('7', originator_type, len(ZSTD))).dump('7', ZSTD)
        _, result = device.collect_auto_generated_dumps(dest)
        assert record(result, '7')['selected'] is selected
        assert bmc.downloads() == (['7'] if selected else [])

    def test_nothing_to_collect(self, bmc, device, dest):
        bmc.entries(member('9', 'Client', 4096))
        ret, result = device.collect_auto_generated_dumps(dest)
        assert (ret, result['stage'], bmc.downloads(), files(dest)) == (OK, 'ok', [], [])

    def test_vendor_override_of_the_defaults(self, bmc, dest):
        class LargerStoreBMC(FakeBMCDevice):
            DUMP_ALLOWANCE_SECONDS = 20
            DUMP_MAX_TOTAL_BYTES = 64 * 1024 * 1024
        bmc.entries(member('7', size=len(ZSTD))).dump('7', ZSTD)
        LargerStoreBMC(BMC_IP).collect_auto_generated_dumps(dest)
        download = bmc.sent('GET', f'{ENTRIES}/7/attachment')[0]
        assert (download.timeout, download.max_filesize) == (20, 64 * 1024 * 1024)

    def test_vendor_override_of_the_selection(self, bmc, dest):
        class InternalOnlyBMC(FakeBMCDevice):
            def is_auto_generated_dump_entry(self, entry):
                return entry.get('OriginatorType') == 'Internal'
        bmc.entries(member('7', size=len(ZSTD)), member('8', 'Internal', len(XZ))).dump('7', ZSTD).dump('8', XZ)
        _, result = InternalOnlyBMC(BMC_IP).collect_auto_generated_dumps(dest)
        assert (record(result, '7')['result'], record(result, '8')['result']) == ('not-selected', 'downloaded')
        assert bmc.downloads() == ['8']


class TestFailures:

    def test_login_failure(self, bmc, device, dest):
        bmc.on('POST', SESSIONS, Reply(status=401))
        with mock.patch('sonic_platform_base.bmc_base.logger') as log:
            ret, result = device.collect_auto_generated_dumps(dest)
        assert (ret, result['stage']) == (RedfishClient.ERR_CODE_AUTH_FAILURE, 'login-failed')
        assert logged(log.log_warning) == [f'BMC dump collection: login failure, code {ret}']
        assert not bmc.sent('GET')
        assert not bmc.sent('DELETE')

    @pytest.mark.parametrize('reply, message', [
        (redfish_error(404, 'ResourceNotFound', 'The requested resource was not found.'),
         'The requested resource was not found.'),
        (Reply('<html>Not Found</html>', 404), 'HTTP 404'),
        (Reply('', 404), 'HTTP 404')], ids=['redfish-error', 'not-json', 'empty'])
    def test_not_supported(self, bmc, device, dest, reply, message):
        bmc.on('GET', ENTRIES, reply)
        with mock.patch('sonic_platform_base.bmc_base.logger') as log:
            ret, result = device.collect_auto_generated_dumps(dest)
        assert (ret, result['stage']) == (RedfishClient.ERR_CODE_URI_NOT_FOUND, 'not-supported')
        assert (bmc.downloads(), result['members'], result['entries']) == ([], [], [])
        assert logged(log.log_notice) == [f'BMC dump collection is not supported by this BMC: {message}']
        assert not log.log_warning.called
        assert len(bmc.sent('DELETE', f'{SESSIONS}/{SESSION_ID}')) == 1

    def test_a_bmc_that_runs_sonic_is_not_supported_and_gets_no_request(self, bmc, device, dest):
        with mock.patch.object(BMCBase, '_is_sonic_bmc_os', return_value=True), \
             mock.patch('sonic_platform_base.bmc_base.logger') as log:
            ret, result = device.collect_auto_generated_dumps(dest)
        assert (ret, result) == (RedfishClient.ERR_CODE_GENERIC_ERROR,
                                 {'stage': 'not-supported', 'members': [], 'entries': []})
        assert logged(log.log_notice) == ['collect_auto_generated_dumps is not supported when BMC OS is sonic']
        assert bmc.calls == []
        assert files(dest) == []

    def test_a_missing_resource_reported_with_400_is_not_supported(self, bmc, device, dest):
        bmc.on('GET', ENTRIES, redfish_error(400, 'ResourceMissingAtURI', 'The resource at the URI was not found.'))
        ret, result = device.collect_auto_generated_dumps(dest)
        assert (ret, result['stage']) == (RedfishClient.ERR_CODE_URI_NOT_FOUND, 'not-supported')

    def test_listing_error(self, bmc, device, dest):
        bmc.on('GET', ENTRIES, redfish_error(500, 'InternalError', 'Internal error'))
        with mock.patch('sonic_platform_base.bmc_base.logger') as log:
            ret, result = device.collect_auto_generated_dumps(dest)
        assert (ret, result['stage']) == (RedfishClient.ERR_CODE_GENERIC_ERROR, 'listing-failed')
        assert logged(log.log_warning) == ['Failed to list the BMC dump entries: Internal error']
        assert len(bmc.sent('DELETE', f'{SESSIONS}/{SESSION_ID}')) == 1

    @pytest.mark.parametrize('body, code', [({}, RedfishClient.ERR_CODE_UNEXPECTED_RESPONSE),
                                            ({'Members': 'none'}, RedfishClient.ERR_CODE_UNEXPECTED_RESPONSE),
                                            ('not json', RedfishClient.ERR_CODE_INVALID_JSON_FORMAT),
                                            ('', RedfishClient.ERR_CODE_UNEXPECTED_RESPONSE)],
                             ids=['no-members', 'not-a-list', 'not-json', 'empty'])
    def test_listing_without_a_member_list(self, bmc, device, dest, body, code):
        bmc.on('GET', ENTRIES, Reply(body))
        ret, result = device.collect_auto_generated_dumps(dest)
        assert (ret, result['stage']) == (code, 'listing-failed')

    @pytest.mark.parametrize('body', ['', 'busy'], ids=['empty', 'not-json'])
    def test_a_listing_status_without_a_redfish_error_body(self, bmc, device, dest, body):
        bmc.on('GET', ENTRIES, Reply(body, 503))
        ret, result = device.collect_auto_generated_dumps(dest)
        assert (ret, result['stage']) == (RedfishClient.ERR_CODE_UNEXPECTED_RESPONSE, 'listing-failed')

    def test_an_authentication_failure_of_the_listing(self, bmc, device, dest):
        bmc.on('GET', ENTRIES, Reply(status=401))
        ret, result = device.collect_auto_generated_dumps(dest)
        assert (ret, result['stage']) == (RedfishClient.ERR_CODE_AUTH_FAILURE, 'listing-failed')
        assert len(bmc.sent('GET', ENTRIES)) == 2    # once, and once more after the client's re-login
        assert len(bmc.sent('POST', SESSIONS)) == 2
        assert bmc.downloads() == []

    def test_a_timed_out_listing_is_resent(self, bmc, device, dest):
        bmc.on('GET', ENTRIES, Reply(exit_code=CURL_TIMED_OUT))
        ret, result = device.collect_auto_generated_dumps(dest)
        assert (ret, result['stage']) == (RedfishClient.ERR_CODE_TIMEOUT, 'listing-failed')
        assert [c.timeout for c in bmc.sent('GET', ENTRIES)] == [3, 5, 7]    # the client's own resend rule

    def test_a_listing_above_its_size_limit(self, bmc, device, dest):
        bmc.on('GET', ENTRIES, Reply(b'x' * (RedfishClient.DUMP_ENTRIES_MAX_BYTES + 1)))
        ret, result = device.collect_auto_generated_dumps(dest)
        assert (ret, result['stage']) == (RedfishClient.ERR_CODE_FILESIZE_EXCEEDED, 'listing-failed')
        assert len(bmc.sent('GET', ENTRIES)) == 1

    @pytest.mark.parametrize('entry_id', ['../7', '..', '7.part', '7 8', 'x' * 65, '', 7],
                             ids=['path', 'dots', 'dot', 'space', 'long', 'empty', 'int'])
    def test_an_unusable_id_is_skipped(self, bmc, device, dest, entry_id):
        bmc.entries(member(entry_id, size=len(ZSTD)), member('7', size=len(ZSTD))).dump('7', ZSTD)
        ret, result = device.collect_auto_generated_dumps(dest)
        assert ret == OK
        bad = result['entries'][0]
        assert (bad['id'], bad['selected'], bad['result'], bad['reason']) == (entry_id, False, 'skipped', 'invalid-id')
        assert bmc.downloads() == ['7']

    def test_a_member_without_an_id_or_that_is_not_an_object(self, bmc, device, dest):
        bmc.on('GET', ENTRIES, collection({'Created': 'x'}, 'junk'))
        ret, result = device.collect_auto_generated_dumps(dest)
        assert ret == OK
        assert [(r['id'], r['result'], r['reason']) for r in result['entries']] == [(None, 'skipped', 'invalid-id')] * 2
        assert bmc.downloads() == []

    def test_empty_body_is_not_kept(self, bmc, device, dest):
        bmc.entries(member('7')).dump('7', b'')
        with mock.patch('sonic_platform_base.bmc_base.logger') as log:
            _, result = device.collect_auto_generated_dumps(dest)
        assert outcome(result, '7') == ('failed', 'empty')
        assert files(dest) == []
        assert not log.log_warning.called    # an empty body is only recorded

    def test_vanished_entry(self, bmc, device, dest):
        bmc.entries(member('7', size=len(ZSTD)))
        bmc.on('GET', f'{ENTRIES}/7/attachment', redfish_error(404, 'ResourceNotFound', 'gone'))
        _, result = device.collect_auto_generated_dumps(dest)
        assert outcome(result, '7') == ('failed', 'vanished')
        assert files(dest) == []    # the error body curl wrote to the .part file is removed

    def test_download_transport_errors(self, bmc, device, dest):
        bmc.entries(member('7', size=len(ZSTD)), member('6', size=len(ZSTD)), member('5', size=len(ZSTD)))
        bmc.on('GET', f'{ENTRIES}/7/attachment', Reply(exit_code=CURL_NO_CONNECTION))
        bmc.on('GET', f'{ENTRIES}/6/attachment', Reply(exit_code=CURL_TIMED_OUT))
        bmc.dump('5', ZSTD)
        with mock.patch('sonic_platform_base.bmc_base.logger') as log:
            ret, result = device.collect_auto_generated_dumps(dest)
        assert ret == OK
        assert outcome(result, '7') == ('failed', 'unreachable')
        assert outcome(result, '6') == ('failed', 'timeout')
        assert len(bmc.sent('GET', f'{ENTRIES}/6/attachment')) == 1    # a timed-out download is not resent
        assert outcome(result, '5') == ('downloaded', '')    # a failed entry does not stop the next
        assert files(dest) == ['bmc_auto_generated_dump_5.tar.zst']
        assert len(log.log_warning.call_args_list) == 2

    def test_a_download_status_without_a_redfish_error_body(self, bmc, device, dest):
        bmc.entries(member('7', size=len(ZSTD)))
        bmc.on('GET', f'{ENTRIES}/7/attachment', Reply('busy', 503))
        _, result = device.collect_auto_generated_dumps(dest)
        assert outcome(result, '7') == ('failed', 'download-failed')
        assert files(dest) == []

    def test_an_authentication_failure_stops_the_collection(self, bmc, device, dest):
        bmc.entries(member('9', size=len(ZSTD)), member('8', size=len(ZSTD)), member('7', size=len(ZSTD)))
        bmc.on('GET', f'{ENTRIES}/9/attachment', Reply(status=401))
        bmc.dump('8', ZSTD).dump('7', ZSTD)
        ret, result = device.collect_auto_generated_dumps(dest)
        assert ret == OK
        assert outcome(result, '9') == ('failed', 'auth')
        assert [outcome(result, i) for i in ('8', '7')] == [('skipped', 'not-attempted')] * 2
        assert bmc.downloads() == ['9', '9']    # once, and once more after the client's re-login
        assert len(bmc.sent('POST', SESSIONS)) == 2
        assert files(dest) == []

    def test_a_lost_session_stops_the_collection(self, bmc, device, dest):
        """A 401 on a download, and the client's re-login fails for a reason other than authentication"""
        bmc.entries(member('9', size=len(ZSTD)), member('8', size=len(ZSTD)))
        bmc.on('POST', SESSIONS, login_ok(), Reply(exit_code=CURL_TIMED_OUT))
        bmc.on('GET', f'{ENTRIES}/9/attachment', Reply(status=401))
        bmc.dump('8', ZSTD)
        ret, result = device.collect_auto_generated_dumps(dest)
        assert ret == OK
        assert [outcome(result, i) for i in ('9', '8')] == [('failed', 'timeout'), ('skipped', 'not-attempted')]
        assert bmc.downloads() == ['9']    # no request without a session
        assert not bmc.sent('DELETE')

    def test_an_unexpected_error_keeps_the_records_and_logs_out(self, bmc, device, dest):
        bmc.entries(member('9', size=len(ZSTD)), member('8', size=len(ZSTD)), member('7', size=len(ZSTD)))
        bmc.dump('9', ZSTD).dump('8', ZSTD).dump('7', ZSTD)
        download = device.rf_client.redfish_api_download_dump_attachment

        def failing(entry_id, *args, **kwargs):
            if entry_id == '8':
                raise RuntimeError('boom')
            return download(entry_id, *args, **kwargs)
        with mock.patch.object(device.rf_client, 'redfish_api_download_dump_attachment', side_effect=failing), \
             mock.patch('sonic_platform_base.bmc_base.logger') as log:
            ret, result = device.collect_auto_generated_dumps(dest)
        assert (ret, result['stage']) == (RedfishClient.ERR_CODE_GENERIC_ERROR, 'collection-failed')
        assert logged(log.log_warning) == ['BMC dump collection failed: RuntimeError: boom']
        assert [outcome(result, i) for i in ('9', '8', '7')] == \
            [('downloaded', ''), ('skipped', 'not-attempted'), ('skipped', 'not-attempted')]
        assert files(dest) == ['bmc_auto_generated_dump_9.tar.zst']
        assert len(bmc.sent('DELETE', f'{SESSIONS}/{SESSION_ID}')) == 1

    def test_an_exit_during_a_download_removes_the_part_file_and_logs_out(self, bmc, device, dest):
        """A caller can end the call with SystemExit from a SIGTERM handler, as the techsupport helper does"""
        bmc.entries(member('9', size=len(ZSTD)), member('8', size=len(ZSTD)))
        bmc.dump('9', ZSTD).dump('8', ZSTD)

        def popen(argv, **kwargs):
            process = bmc.popen(argv, **kwargs)
            if any(a.endswith('/8/attachment') for a in argv):
                process.communicate.side_effect = SystemExit(143)    # the handler runs while curl runs
            return process
        with mock.patch('subprocess.Popen', side_effect=popen), pytest.raises(SystemExit):
            device.collect_auto_generated_dumps(dest)
        assert bmc.downloads() == ['9', '8']
        assert files(dest) == ['bmc_auto_generated_dump_9.tar.zst']
        assert len(bmc.sent('DELETE', f'{SESSIONS}/{SESSION_ID}')) == 1

    def test_an_unexpected_error_in_the_listing_logs_out(self, bmc, device, dest):
        with mock.patch.object(device.rf_client, 'redfish_api_get_dump_entries', side_effect=RuntimeError('boom')):
            ret, result = device.collect_auto_generated_dumps(dest)
        assert (ret, result['stage'], result['entries']) == (RedfishClient.ERR_CODE_GENERIC_ERROR,
                                                             'collection-failed', [])
        assert len(bmc.sent('DELETE', f'{SESSIONS}/{SESSION_ID}')) == 1

    def test_the_logout_runs_once_within_its_time_limit(self, bmc, device, dest):
        bmc.entries(member('7', size=len(ZSTD))).dump('7', ZSTD)
        bmc.on('DELETE', f'{SESSIONS}/{SESSION_ID}', Reply(exit_code=CURL_TIMED_OUT))
        ret, result = device.collect_auto_generated_dumps(dest)
        assert (ret, result['stage'], files(dest)) == (OK, 'ok', ['bmc_auto_generated_dump_7.tar.zst'])
        logouts = bmc.sent('DELETE', f'{SESSIONS}/{SESSION_ID}')
        assert [c.timeout for c in logouts] == [RedfishClient.DEFAULT_LOGOUT_TIMEOUT]    # one attempt, not resent

    def test_a_logout_that_raises_does_not_change_the_result(self, bmc, device, dest):
        bmc.entries(member('7', size=len(ZSTD))).dump('7', ZSTD)
        with mock.patch.object(device, '_logout', side_effect=RuntimeError('boom')), \
             mock.patch('sonic_platform_base.bmc_base.logger') as log:
            ret, result = device.collect_auto_generated_dumps(dest)
        assert (ret, result['stage'], outcome(result, '7')) == (OK, 'ok', ('downloaded', ''))
        assert logged(log.log_notice) == ['BMC logout failed after the dump collection: RuntimeError']

    def test_write_failure(self, bmc, device, dest):
        bmc.entries(member('7', size=len(ZSTD))).dump('7', ZSTD)
        with mock.patch('sonic_platform_base.bmc_base.os.replace', side_effect=OSError(28, 'No space left on device')):
            ret, result = device.collect_auto_generated_dumps(dest)
        assert ret == OK
        assert outcome(result, '7') == ('failed', 'write')
        assert files(dest) == []

    def test_a_part_file_that_cannot_be_removed_fails_nothing_else(self, bmc, device, dest):
        bmc.entries(member('8', size=len(ZSTD)), member('7', size=len(ZSTD)))
        bmc.on('GET', f'{ENTRIES}/8/attachment', redfish_error(404, 'ResourceNotFound', 'gone'))
        bmc.dump('7', ZSTD)
        with mock.patch('sonic_platform_base.bmc_base.os.unlink', side_effect=OSError(1, 'Operation not permitted')):
            ret, result = device.collect_auto_generated_dumps(dest)
        assert (ret, result['stage']) == (OK, 'ok')
        assert [outcome(result, i) for i in ('8', '7')] == [('failed', 'vanished'), ('downloaded', '')]

    def test_a_directory_curl_cannot_write_to(self, bmc, device, tmp_path):
        bmc.entries(member('7', size=len(ZSTD))).dump('7', ZSTD)
        ret, result = device.collect_auto_generated_dumps(str(tmp_path / 'missing'))
        assert ret == OK
        assert outcome(result, '7') == ('failed', 'download-failed')


class TestSizeRules:

    def test_a_file_with_a_size_other_than_advertised_is_kept_and_marked(self, bmc, device, dest):
        bmc.entries(member('7', size=len(ZSTD) + 5)).dump('7', ZSTD)
        with mock.patch('sonic_platform_base.bmc_base.logger') as log:
            _, result = device.collect_auto_generated_dumps(dest)
        assert outcome(result, '7') == ('downloaded', 'size-mismatch')
        assert record(result, '7')['path'] == os.path.join(dest, 'bmc_auto_generated_dump_7.tar.zst')
        assert files(dest) == ['bmc_auto_generated_dump_7.tar.zst']
        assert logged(log.log_warning) == [f'BMC dump entry 7: {len(ZSTD)} bytes received, '
                                           f'{len(ZSTD) + 5} advertised']

    def test_a_file_larger_than_advertised_that_does_not_fit_is_removed(self, bmc, device, dest):
        """A reply without Content-Length on a curl that does not stop it at the size limit"""
        bmc.entries(member('7', size=5), member('6', size=5))
        bmc.dump('7', b'7' * 20, unlimited=True).dump('6', b'6' * 5)
        _, result = device.collect_auto_generated_dumps(dest, max_total_bytes=10)
        assert outcome(result, '7') == ('skipped', 'cap-bytes')
        assert outcome(result, '6') == ('downloaded', '')
        assert files(dest) == ['bmc_auto_generated_dump_6.bin']

    def test_a_download_that_curl_stops_at_the_size_limit(self, bmc, device, dest):
        bmc.entries(member('7'), member('6', size=5)).dump('7', b'7' * 20).dump('6', b'6' * 5)
        with mock.patch('sonic_platform_base.bmc_base.logger') as log:
            _, result = device.collect_auto_generated_dumps(dest, max_total_bytes=10)
        assert bmc.downloads() == ['7', '6']
        assert outcome(result, '7') == ('skipped', 'cap-bytes')
        assert outcome(result, '6') == ('downloaded', '')
        assert files(dest) == ['bmc_auto_generated_dump_6.bin']
        assert not log.log_warning.called

    def test_the_size_cap(self, bmc, device, dest):
        bmc.entries(member('3', size=20), member('2', size=20), member('1', size=5))
        bmc.dump('3', b'3' * 20).dump('2', b'2' * 20).dump('1', b'1' * 5)
        _, result = device.collect_auto_generated_dumps(dest, max_total_bytes=30)
        assert bmc.downloads() == ['3', '1']    # entry 2 advertises more than the 10 bytes that remain
        assert outcome(result, '2') == ('skipped', 'cap-bytes')
        assert files(dest) == ['bmc_auto_generated_dump_1.bin', 'bmc_auto_generated_dump_3.bin']
        # each download has the remaining size cap as its size limit
        assert [c.max_filesize for c in bmc.sent('GET') if c.path.endswith('/attachment')] == [30, 10]

    def test_an_entry_that_fills_the_cap_exactly_is_kept(self, bmc, device, dest):
        bmc.entries(member('3', size=30)).dump('3', b'3' * 30)
        _, result = device.collect_auto_generated_dumps(dest, max_total_bytes=30)
        assert outcome(result, '3') == ('downloaded', '')

    def test_no_download_starts_when_no_size_cap_remains(self, bmc, device, dest):
        bmc.entries(member('3', size=30), member('2'), member('1', size=1))
        bmc.dump('3', b'3' * 30).dump('2', b'2').dump('1', b'1')
        _, result = device.collect_auto_generated_dumps(dest, max_total_bytes=30)
        assert bmc.downloads() == ['3']    # also not the entry without an advertised size
        assert [outcome(result, i) for i in ('2', '1')] == [('skipped', 'cap-bytes')] * 2


class TestAllowance:

    def test_no_download_starts_after_the_allowance(self, bmc, device, dest):
        bmc.entries(member('3', size=len(ZSTD)), member('2', size=len(ZSTD)), member('1', size=len(ZSTD)))
        bmc.dump('3', ZSTD, seconds=30).dump('2', ZSTD, seconds=30).dump('1', ZSTD, seconds=30)
        ret, result = device.collect_auto_generated_dumps(dest, budget=45)
        assert ret == OK
        assert bmc.downloads() == ['3', '2']
        # each download has the remaining seconds of the allowance as its time limit
        assert [c.timeout for c in bmc.sent('GET') if c.path.endswith('/attachment')] == [45, 15]
        assert outcome(result, '1') == ('skipped', 'budget')
        assert files(dest) == ['bmc_auto_generated_dump_2.tar.zst', 'bmc_auto_generated_dump_3.tar.zst']

    def test_less_than_a_second_left_starts_no_download(self, bmc, device, dest):
        bmc.entries(member('3', size=len(ZSTD)), member('2', size=len(ZSTD)))
        bmc.dump('3', ZSTD, seconds=9.5).dump('2', ZSTD)
        _, result = device.collect_auto_generated_dumps(dest, budget=10)
        assert bmc.downloads() == ['3']
        assert outcome(result, '2') == ('skipped', 'budget')

    def test_the_login_and_the_listing_use_the_allowance(self, bmc, device, dest):
        bmc.on('POST', SESSIONS, Reply(login_ok().body, 201, seconds=4))
        bmc.on('GET', ENTRIES, Reply(collection(member('7', size=len(ZSTD))).body, seconds=6))
        bmc.dump('7', ZSTD)
        device.collect_auto_generated_dumps(dest, budget=30)
        assert bmc.sent('GET', f'{ENTRIES}/7/attachment')[0].timeout == 20


class TestRedfishClientCalls:

    def test_get_dump_entries_returns_the_members(self, bmc, device):
        bmc.entries(member('7'), member('8', 'Client'))
        device._login()
        ret, members, error = device.rf_client.redfish_api_get_dump_entries()
        assert (ret, [m['Id'] for m in members], error) == (OK, ['7', '8'], '')

    def test_get_dump_entries_does_not_log_the_reply_body(self, bmc, device):
        bmc.entries(member('7'))
        device._login()
        with mock.patch('sonic_platform_base.redfish_client.logger') as log:
            ret, _, _ = device.rf_client.redfish_api_get_dump_entries()
        lines = logged(log.log_notice)
        assert ret == OK
        assert 'HTTP status code: 200' in lines
        assert any(line.startswith('Execute cURL command:') and ENTRIES in line for line in lines)
        assert not any('Members' in line or '2026-10-05' in line for line in lines)

    def test_other_requests_still_log_the_reply_body_and_follow_redirects(self, bmc, device):
        uri = f'{RedfishClient.REDFISH_URI_FW_INVENTORY}/FW_BMC_0'
        bmc.on('GET', uri, Reply({'Version': '88.0070.2153'}))
        device._login()
        with mock.patch('sonic_platform_base.redfish_client.logger') as log:
            device.rf_client.redfish_api_get_firmware_version('FW_BMC_0')
        assert any('88.0070.2153' in line for line in logged(log.log_notice))
        call = bmc.sent('GET', uri)[0]
        assert '--location' in call.argv and call.max_filesize is None

    def test_get_dump_entries_notes_a_paged_listing(self, bmc, device):
        bmc.on('GET', ENTRIES, Reply({'Members': [member('7')], 'Members@odata.nextLink': f'{ENTRIES}?$skip=1'}))
        device._login()
        with mock.patch('sonic_platform_base.redfish_client.logger') as log:
            ret, members, _ = device.rf_client.redfish_api_get_dump_entries()
        assert (ret, len(members)) == (OK, 1)
        assert 'The BMC dump entry collection is paged; only its first page is read' in logged(log.log_notice)

    def test_download_dump_attachment_writes_the_file(self, bmc, device, dest):
        bmc.dump('7', XZ)
        device._login()
        path = os.path.join(dest, '7.part')
        ret, size, error = device.rf_client.redfish_api_download_dump_attachment('7', path, timeout=12, max_bytes=99)
        assert (ret, size, error) == (OK, len(XZ), '')
        with open(path, 'rb') as f:
            assert f.read() == XZ
        call = bmc.sent('GET', f'{ENTRIES}/7/attachment')[0]
        assert (call.timeout, call.max_filesize, call.output, '--location' in call.argv) == (12, 99, path, False)

    def test_download_dump_attachment_quotes_the_output_path(self, bmc, device, tmp_path):
        spaced = tmp_path / 'a b'
        spaced.mkdir()
        bmc.dump('7', XZ)
        device._login()
        path = os.path.join(str(spaced), '7.part')
        ret, size, _ = device.rf_client.redfish_api_download_dump_attachment('7', path, 12, 99)
        assert (ret, size, bmc.sent('GET', f'{ENTRIES}/7/attachment')[0].output) == (OK, len(XZ), path)

    def test_download_dump_attachment_above_the_size_limit(self, bmc, device, dest):
        bmc.dump('7', XZ)
        device._login()
        ret, size, _ = device.rf_client.redfish_api_download_dump_attachment(
            '7', os.path.join(dest, '7.part'), 12, len(XZ) - 1)
        assert (ret, size) == (RedfishClient.ERR_CODE_FILESIZE_EXCEEDED, 0)

    def test_download_dump_attachment_error(self, bmc, device, dest):
        bmc.on('GET', f'{ENTRIES}/7/attachment', Reply(status=401))
        device._login()
        ret, size, _ = device.rf_client.redfish_api_download_dump_attachment('7', os.path.join(dest, '7.part'), 12, 99)
        assert (ret, size) == (RedfishClient.ERR_CODE_AUTH_FAILURE, 0)

    def test_download_dump_attachment_leaves_the_reply_for_the_caller(self, bmc, device, dest):
        bmc.on('GET', f'{ENTRIES}/7/attachment', redfish_error(404, 'ResourceNotFound', 'gone'))
        device._login()
        path = os.path.join(dest, '7.part')
        ret, size, error = device.rf_client.redfish_api_download_dump_attachment('7', path, 12, 4096)
        assert (ret, size, error) == (RedfishClient.ERR_CODE_URI_NOT_FOUND, os.path.getsize(path), 'HTTP 404')

    @pytest.mark.parametrize('entry_id', ['../7', '7 8', '7;id', 'x' * 65, '', None, 7],
                             ids=['dot-dot', 'space', 'semicolon', 'too-long', 'empty', 'none', 'integer'])
    def test_download_dump_attachment_refuses_an_invalid_id(self, bmc, device, dest, entry_id):
        device._login()
        path = os.path.join(dest, '7.part')
        ret, size, error = device.rf_client.redfish_api_download_dump_attachment(entry_id, path, 12, 99)
        assert (ret, size, error) == (RedfishClient.ERR_CODE_UNSUPPORTED_PARAMETER, 0, 'Invalid dump entry id')
        assert not [c for c in bmc.calls if c.method == 'GET']
        assert not os.path.exists(path)

    @pytest.mark.parametrize('dest_path', ['', None, 7], ids=['empty', 'none', 'integer'])
    def test_download_dump_attachment_refuses_an_invalid_path(self, bmc, device, dest_path):
        device._login()
        ret, size, error = device.rf_client.redfish_api_download_dump_attachment('7', dest_path, 12, 99)
        assert (ret, size, error) == (RedfishClient.ERR_CODE_UNSUPPORTED_PARAMETER, 0, 'Invalid download parameter')
        assert not [c for c in bmc.calls if c.method == 'GET']

    @pytest.mark.parametrize('timeout, max_bytes', [
        (0, 99), (-1, 99), (1.5, 99), (True, 99), ('12', 99), (None, 99),
        (12, 0), (12, -1), (12, 99.5), (12, True), (12, '99'), (12, None)],
        ids=['zero-timeout', 'neg-timeout', 'float-timeout', 'bool-timeout', 'str-timeout', 'none-timeout',
             'zero-max-bytes', 'neg-max-bytes', 'float-max-bytes', 'bool-max-bytes', 'str-max-bytes',
             'none-max-bytes'])
    def test_download_dump_attachment_refuses_an_invalid_limit(self, bmc, device, dest, timeout, max_bytes):
        device._login()
        path = os.path.join(dest, '7.part')
        ret, size, error = device.rf_client.redfish_api_download_dump_attachment('7', path, timeout, max_bytes)
        assert (ret, size, error) == (RedfishClient.ERR_CODE_UNSUPPORTED_PARAMETER, 0, 'Invalid download parameter')
        assert not [c for c in bmc.calls if c.method == 'GET']
        assert not os.path.exists(path)

    def test_download_dump_attachment_accepts_the_smallest_limits(self, bmc, device, dest):
        bmc.dump('7', b'x')
        device._login()
        path = os.path.join(dest, '7.part')
        ret, size, error = device.rf_client.redfish_api_download_dump_attachment('7', path, timeout=1, max_bytes=1)
        assert (ret, size, error) == (OK, 1, '')
        call = bmc.sent('GET', f'{ENTRIES}/7/attachment')[0]
        assert (call.timeout, call.max_filesize) == (1, 1)

    def test_the_base_class_accepts_the_ids_of_the_client(self):
        assert BMCBase.DUMP_ENTRY_ID_RE is RedfishClient.DUMP_ENTRY_ID_RE

    def test_dump_action_path_is_unchanged(self):
        assert RedfishClient.REDFISH_BMC_DUMP_SERVICE == DUMP_SERVICE
        assert RedfishClient.REDFISH_BMC_LOG_DUMP == f'{DUMP_SERVICE}/Actions'


class LocalBmcHandler(http.server.BaseHTTPRequestHandler):
    """A plain HTTP stand-in for bmcweb: a session, and the GET replies that the test sets per path as
    (status, headers, body). A reply without Content-Length ends when the connection closes."""

    def log_message(self, *args):
        pass

    def reply(self, status, headers, body):
        self.send_response(status)
        for name, value in headers.items():
            self.send_header(name, value)
        self.end_headers()
        try:
            self.wfile.write(body)
        except OSError:
            pass    # curl stopped the transfer

    def do_POST(self):
        self.rfile.read(int(self.headers.get('Content-Length', 0)))
        body = json.dumps({'Id': SESSION_ID}).encode()
        self.reply(201, {'X-Auth-Token': 'token1', 'Location': f'{SESSIONS}/{SESSION_ID}',
                         'Content-Type': 'application/json', 'Content-Length': len(body)}, body)

    def do_DELETE(self):
        body = logout_ok().body
        self.reply(200, {'Content-Type': 'application/json', 'Content-Length': len(body)}, body)

    def do_GET(self):
        self.server.requested.append(self.path)
        self.reply(*self.server.replies.get(self.path, (404, {'Content-Length': 0}, b'')))


@pytest.mark.skipif(not os.path.exists(BMCBase.CURL_PATH), reason='this environment has no curl')
class TestWithTheRealCurl:
    """The size limits and the redirect rule depend on curl itself, so these tests run the curl of the
    build. Only the scheme of the URL changes, because the local server speaks plain HTTP."""

    @pytest.fixture
    def server(self):
        server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), LocalBmcHandler)
        server.replies, server.requested = {}, []
        thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.05}, daemon=True)
        thread.start()
        real_popen = subprocess.Popen

        def popen(argv, **kwargs):
            return real_popen([a.replace('https://', 'http://', 1) for a in argv], **kwargs)
        # A proxy from the environment of the build must not take the requests to 127.0.0.1
        with mock.patch('subprocess.Popen', side_effect=popen), \
             mock.patch.dict(os.environ, {'no_proxy': '127.0.0.1', 'NO_PROXY': '127.0.0.1'}):
            yield server
        server.shutdown()
        server.server_close()
        thread.join()

    @pytest.fixture
    def device(self, server):
        return FakeBMCDevice(f'127.0.0.1:{server.server_address[1]}')

    @staticmethod
    def listing(*members):
        body = collection(*members).body
        return (200, {'Content-Type': 'application/json', 'Content-Length': len(body)}, body)

    def test_a_dump_within_the_limits_is_kept(self, server, device, dest):
        server.replies[ENTRIES] = self.listing(member('7', size=len(ZSTD)), member('9', 'Client', 4096))
        server.replies[f'{ENTRIES}/7/attachment'] = (200, {'Content-Type': 'application/octet-stream',
                                                           'Content-Length': len(ZSTD)}, ZSTD)
        ret, result = device.collect_auto_generated_dumps(dest, max_total_bytes=len(ZSTD))    # exactly the limit
        assert (ret, result['stage'], outcome(result, '7')) == (OK, 'ok', ('downloaded', ''))
        with open(os.path.join(dest, 'bmc_auto_generated_dump_7.tar.zst'), 'rb') as f:
            assert f.read() == ZSTD
        assert server.requested == [ENTRIES, f'{ENTRIES}/7/attachment']

    def test_a_content_length_above_the_limit_starts_no_transfer(self, server, device, dest):
        server.replies[f'{ENTRIES}/7/attachment'] = (200, {'Content-Length': 4096}, b'x' * 4096)
        assert device._login() == OK
        path = os.path.join(dest, '7.part')
        ret, size, _ = device.rf_client.redfish_api_download_dump_attachment('7', path, timeout=5, max_bytes=4095)
        assert (ret, size) == (RedfishClient.ERR_CODE_FILESIZE_EXCEEDED, 0)

    def test_a_dump_without_a_content_length_above_the_limit_is_not_kept(self, server, device, dest):
        """curl 8.4.0 or later stops such a transfer at the limit; with an older curl the stage removes
        the file after the download. The entry is recorded and no file stays in both cases."""
        server.replies[ENTRIES] = self.listing(member('7'), member('6', size=len(ZSTD)))
        server.replies[f'{ENTRIES}/7/attachment'] = (200, {}, b'x' * 65536)
        server.replies[f'{ENTRIES}/6/attachment'] = (200, {'Content-Length': len(ZSTD)}, ZSTD)
        ret, result = device.collect_auto_generated_dumps(dest, max_total_bytes=1024)
        assert (ret, outcome(result, '7'), outcome(result, '6')) == (OK, ('skipped', 'cap-bytes'), ('downloaded', ''))
        assert files(dest) == ['bmc_auto_generated_dump_6.tar.zst']

    def test_a_redirected_download_is_not_followed(self, server, device, dest):
        elsewhere = f'http://127.0.0.1:{server.server_address[1]}/elsewhere'
        server.replies[ENTRIES] = self.listing(member('7', size=len(ZSTD)))
        server.replies[f'{ENTRIES}/7/attachment'] = (302, {'Location': elsewhere, 'Content-Length': 0}, b'')
        server.replies['/elsewhere'] = (200, {'Content-Length': len(ZSTD)}, ZSTD)
        ret, result = device.collect_auto_generated_dumps(dest)
        assert (ret, outcome(result, '7')) == (OK, ('failed', 'download-failed'))
        assert '/elsewhere' not in server.requested
        assert files(dest) == []

    def test_a_redirected_listing_is_not_followed(self, server, device, dest):
        elsewhere = f'http://127.0.0.1:{server.server_address[1]}/elsewhere'
        server.replies[ENTRIES] = (302, {'Location': elsewhere, 'Content-Length': 0}, b'')
        server.replies['/elsewhere'] = self.listing(member('7', size=len(ZSTD)))
        ret, result = device.collect_auto_generated_dumps(dest)
        assert (ret, result['stage']) == (RedfishClient.ERR_CODE_UNEXPECTED_RESPONSE, 'listing-failed')
        assert server.requested == [ENTRIES]

    def test_a_listing_above_its_size_limit_is_not_read(self, server, device, dest):
        server.replies[ENTRIES] = (200, {'Content-Type': 'application/json',
                                         'Content-Length': RedfishClient.DUMP_ENTRIES_MAX_BYTES + 1}, b'{}')
        ret, result = device.collect_auto_generated_dumps(dest)
        assert (ret, result['stage']) == (RedfishClient.ERR_CODE_FILESIZE_EXCEEDED, 'listing-failed')

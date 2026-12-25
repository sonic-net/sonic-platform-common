# Bazel wheel and source tests

`//:sonic_platform_common_wheel` builds `sonic_platform_common-1.0-py3-none-any.whl`
from this repository's complete Python package payload. It uses the standard
`rules_python` wheel rule, reads its runtime requirements from
`install-requirements.txt`, as `setup.py` does, and includes both license files.
It does not execute `setup.py`, produce a Debian package, or include dependencies
inside the wheel. The existing Make/setuptools path remains available.

The CI configuration is native Linux AMD64, Debian Trixie and Python
3.13, with Bazel 8.5.1. The wheel is pure Python; no artificial debug-symbol TAR
is produced. Other architectures are not covered by this new CI job.

## Build and consume

```sh
bazel build //:sonic_platform_common_wheel
```

Applications may use `//:sonic_platform_common` as a Python source library. Its
public modules also need the SONiC runtime declared in the wheel's
`Requires-Dist`: `sonic-py-common` and `sonic-config-engine`, including their
Common/native dependencies. Consumers supply those existing owner targets or
installed owner wheels; this repository does not compile another owner's code.
Optional hardware-specific dependencies retain their existing platform contract.
The source library also declares `psutil` for its storage modules; the wheel
retains the legacy metadata, whose builder supplied that dependency separately.

For the selected image, the existing source targets are
`//src/sonic-py-common:sonic_py_common` and
`//src/sonic-config-engine:sonic_config_engine` in `sonic-buildimage`.
The image installs the owner wheel directly; it does not require a DEB adapter.
SNMP uses this wheel at runtime. The existing eventd/MACsec Make paths use it
through sonic-utilities in their builder, which does not imply installing it in
those runtime containers.

## Test the installed wheel and original suite

```sh
cd tests/bazel
bazel test //:unit_tests //:installed_wheel_test --local_test_jobs=1
```

The test application uses buildimage revision `c743d752` for its wheel rules and
fixtures. Consumers of the BMC API need a `sonic-py-common` wheel that provides
`device_info.get_bmc_os()` and `BMC_OS_SONIC`. The fixture builds that wheel
from the package sources at upstream revision `a3a2921f` and checks both
interfaces after installation. [Upstream BMC support](https://github.com/sonic-net/sonic-buildimage/pull/29206).

The original `tests/` suite and root `test_credo_aec_800g.py` run together. Existing
hardware mocks, assertions and skip markers remain intact. The runner copies
declared fixtures to a writable test directory rather than modifying the source
checkout. It records every collected case, outcomes, coverage, interpreter and
architecture.
The EEPROM fixture decodes its existing hex file with Python's standard library
instead of requiring the execution host's `xxd` and `rm` programs.
The port-file tests use a private database configuration pointing to an absent
test socket, exercising config-engine's existing file fallback without touching
the agent's live Redis configuration.

The installation test uses the existing image-owned wheel fixture. It installs
this exact wheel together with source-built py-common, config-engine and YANG
wheels, compares every declared owner Python file and dependency metadata against
`setup.py`, and imports installed EEPROM/SFP/chassis/PSU/thermal/Y-cable interfaces
with those owners' source directories removed. Declared third-party/native
runtime dependencies are borrowed from test runfiles; this proves the installed
owner wheel boundary, not an independently installed complete image environment.
Full SNMP container/service validation is tracked separately by buildimage #124.

## Check incremental wheel builds

Run this check from an idle checkout after the owner wheel build:

```sh
python3 -B tests/bazel/wheel_incremental.py
```

The check temporarily changes the public Y-cable switch-counter constant, builds
the wheel and imports that API from an isolated extracted installation. Only the
edited Python file and its wheel RECORD may change; all other payloads and file
modes must match. A no-op must execute no uncached processes and no actions beyond
Bazel's single workspace-status bookkeeping action. The check restores the
original source even when the edited build or probe fails, and requires the
restored wheel to match the original SHA-256. Existing caches are retained.

CI runs this separately from the original source/runtime tests and retains each
phase's wheel, build events, execution log, timing and installed-API result under
`bazel-evidence/incremental`. Receipts separate logged/uncached spawns from Bazel's
total action count, every mnemonic and runner counts. Bazel's action count
includes disk/remote-cache-served work and excludes local action-cache hits;
a cached wheel action is not an uncached wheel process. Missing or incomplete
action accounting fails the check. This tests source-to-wheel invalidation and
cache restoration; it does not replace the full runtime or hardware tests.

## Dependency locks and evidence

The committed `requirements_lock.txt` files pin Python packages and hashes.
Regenerate intentionally with uv for Python 3.13, from the repository root. uv keeps the pins already in a lock and writes the command into its header, which Renovate reads to update the lock with its source file, so keep the options Renovate accepts: `--option=value`, and no `--no-header` or `--no-annotate`:

```sh
uv pip compile --generate-hashes --python-version=3.13 requirements.in --output-file=requirements_lock.txt
uv pip compile --generate-hashes --python-version=3.13 tests/bazel/requirements.in --output-file=tests/bazel/requirements_lock.txt
```

`MODULE.bazel.lock` is generated in each root and ignored. CI retains both locks,
resolved module graphs, the exact wheel, wheel hashes, test inventories/results,
coverage and source provenance in `sonic-platform-common-amd64`. Ordinary builds
may reuse Bazel's caches. No cache cleanup or whole-image rebuild is required to
validate this owner wheel.

To add an owner Python module, follow the existing package layout and update
`setup.py` where a new package is introduced. Bazel selects those directories
with a readable source glob; the independent package-contract test detects
missing or accidentally added wheel payload.

## Bazel-only merge queue

`Merge readiness` preserves the existing required PR checks, including their
configured app bindings, but requires only `Bazel queue validation` on
`gh-readonly-queue/master/*` commits. The queue check succeeds only after every
job in the existing Bazel workflow succeeds; skipped, cancelled, missing, or
failed jobs do not pass. Bazel remains optional on ordinary PRs.

The trusted reporter runs from the default branch, never from PR or queue
code. It checks both PR-head and test-merge results, preferring matching
test-merge results per producer when present, and reconciles on
check/status and relevant workflow events. Head results from producers
absent on the test-merge commit remain required. Only the event's affected PRs or queue SHA are
reconciled; there are no scheduled or full-repository scans. Manual runs
require a `pull_request` number; rerun the relevant CI workflow to retry
queue reconciliation. A read-only job resolves the publication SHAs first. Report jobs serialize
fresh evaluation and publication by destination SHA across PR-head,
test-merge, and manual events, with independent jobs for unrelated SHAs. Existing PR pipelines,
tests, coverage reporting, Semgrep, and CodeQL remain unchanged. Queue refs
do not run those legacy pipelines or scans; no coverage-app changes are needed.

### Administrator activation after merging

**Activation blocked:** GitHub Actions does not uniquely identify this reporter.
Another workflow can emit a check named `Merge readiness`. Do not replace
existing required checks or activate aggregate enforcement until a separately
trusted reporter identity is configured. This decision is deferred; the steps
below describe the intended rollout, not permission to activate it now.

PRs associated with the same event combine test-merge results conservatively.
Actions checks are bound to their workflow, and independent producers
cannot mask failures. PR reconciliation failures revoke known PR-head statuses without invalidating
independently evaluated queue commits; queue errors are isolated per SHA.
Event PR metadata and an independent associated-PR lookup identify affected
heads without repository-wide discovery, including test-merge-to-head mapping.
Queue readiness requires the latest Bazel merge-group run/attempt to complete
successfully and all configured gates to pass; unfinished or missing gates
cannot reuse an earlier run's success. Run metadata is rechecked after reading
the latest jobs. Delayed events from older executions cannot override
verified completion of the current run. A queue SHA also identified as a PR head in the event payload is blocked
because one status cannot represent both policies independently.
Revocation remains best effort if all target discovery or status writes fail.

1. Run the `Merge readiness` workflow on `master` with a `pull_request`
   number and verify its status on that PR. The new trusted workflow cannot be exercised from this fork PR.
2. In **every** branch protection and ruleset applying to `master`, replace
   the individual required-status entries with only `Merge readiness`, using
   GitHub Actions as the expected source. Keeping the old individual entries
   would make the queue wait for checks that intentionally do not run there.
3. Preserve required reviews and other non-CI protections, then enable
   **Require merge queue**. Use a status-check timeout that accommodates the
   longest existing Bazel job plus runner waiting and reporter reconciliation.
4. Exclude `refs/heads/gh-readonly-queue/master/*` from unrelated broad
   branch-lifecycle rulesets, or provide a suitable queue bypass, so GitHub can
   create, update, and delete its temporary refs.

Azure CI must honor the YAML branch filters, not an override that includes
queue refs.

Keep `PR_CHECKS` in `.github/scripts/merge_readiness.py` synchronized with
future changes to the mandatory PR policy. This is aggregate enforcement:
the original individual required-status settings must be replaced, not retained.

When adding Bazel jobs, also update `queue-validation.needs` in
`.github/workflows/bazel.yml` so the queue gate still requires all of them.

Recommended queue status-check timeout: **180 minutes**.

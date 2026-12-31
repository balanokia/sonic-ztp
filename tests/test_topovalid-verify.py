"""
SPDX-License-Identifier: Apache-2.0

Unit tests for the topovalid-verify ZTP plugin.  They use an injected reader and
clock, so no Redis, swsscommon or real sleeping is involved.
"""

import sys
import pytest

from ztp.ZTPLib import getCfg
from .testlib import createPySymlink
sys.path.append(getCfg('plugins-dir'))

createPySymlink(getCfg('plugins-dir') + '/topovalid-verify')
from topovalid_verify import TopovalidVerify, judge, PASS, FAIL, WAIT


def _summary(admission="pass", ports="8", suspect="false", **extra):
    s = {"admission": admission, "ports": ports, "intent_suspect": suspect,
         "topology_score": "99.0", "last_update": "1000"}
    s.update(extra)
    return s


class FakeClock:
    """Monotonic clock that only advances when sleep() is called."""
    def __init__(self):
        self.t = 0.0

    def monotonic(self):
        return self.t

    def sleep(self, secs):
        self.t += secs

    def wall(self):
        return 1000.0 + self.t


def _run(tmpdir, section, summaries):
    fh = tmpdir.join("input.json")
    fh.write('{"02-topovalid-verify": %s}' % section)
    seq = list(summaries)
    clock = FakeClock()

    def reader():
        return seq.pop(0) if len(seq) > 1 else seq[0]

    plugin = TopovalidVerify(str(fh), reader=reader, sleep=clock.sleep,
                             monotonic=clock.monotonic, wall=clock.wall)
    with pytest.raises(SystemExit) as e:
        plugin.main()
    return e.value.code


class TestJudge(object):
    def test_pass(self):
        assert judge(_summary())[0] == PASS

    def test_fail(self):
        assert judge(_summary("fail"))[0] == FAIL

    def test_intent_suspect_fails_even_if_admission_pass(self):
        assert judge(_summary("pass", suspect="true"))[0] == FAIL

    def test_quarantine_waits_or_is_accepted(self):
        assert judge(_summary("quarantine"))[0] == WAIT
        assert judge(_summary("quarantine"), accept_quarantine=True)[0] == PASS

    def test_no_summary_or_no_ports_waits(self):
        assert judge(None)[0] == WAIT
        assert judge(_summary(ports="0"))[0] == WAIT

    def test_stale_summary_waits(self):
        assert judge(_summary(), max_age=30, now=1100)[0] == WAIT
        assert judge(_summary(), max_age=30, now=1010)[0] == PASS


class TestPlugin(object):
    def test_pass_exits_zero(self, tmpdir):
        assert _run(tmpdir, "{}", [_summary()]) == 0

    def test_waits_then_passes(self, tmpdir):
        assert _run(tmpdir, '{"timeout": 30, "poll-interval": 5}',
                    [None, _summary("quarantine"), _summary("pass")]) == 0

    def test_fail_exits_one_immediately(self, tmpdir):
        assert _run(tmpdir, "{}", [_summary("fail")]) == 1

    def test_quarantine_times_out(self, tmpdir):
        assert _run(tmpdir, '{"timeout": 10, "poll-interval": 5}', [_summary("quarantine")]) == 1

    def test_quarantine_accepted(self, tmpdir):
        assert _run(tmpdir, '{"accept-quarantine": true}', [_summary("quarantine")]) == 0

    def test_no_data_fails_by_default(self, tmpdir):
        assert _run(tmpdir, '{"timeout": 10, "poll-interval": 5}', [None]) == 1

    def test_no_data_allowed(self, tmpdir):
        assert _run(tmpdir, '{"timeout": 10, "poll-interval": 5, "allow-no-data": true}', [None]) == 0

    def test_empty_input_fails(self, tmpdir):
        fh = tmpdir.join("input.json")
        fh.write("{}")
        with pytest.raises(SystemExit) as e:
            TopovalidVerify(str(fh), reader=lambda: None).main()
        assert e.value.code == 1

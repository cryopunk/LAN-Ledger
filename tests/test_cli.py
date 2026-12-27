"""End-to-end CLI tests with artificial leases; never inspect real networks."""
import json
import os
from pathlib import Path
import stat
import subprocess
import tempfile
import unittest

CLI = Path(__file__).resolve().parents[1] / "lan-ledger"
A = "02:00:00:00:00:01"
B = "02:00:00:00:00:02"
C = "02:00:00:00:00:03"
NOW = "1000"


class CliTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.source = self.base / "leases"
        self.state = self.base / "baseline.json"

    def run_cli(self, action, fmt="dnsmasq", report="json", state=None, source=None):
        cp = subprocess.run(
            [str(CLI), action, "--source", str(source or self.source), "--state", str(state or self.state),
             "--format", fmt, "--as-of", NOW, "--report", report], text=True, capture_output=True)
        return cp

    def parse(self, cp, expected):
        self.assertEqual(cp.returncode, expected, cp.stderr)
        return json.loads(cp.stdout)

    def dns(self, devices):
        self.source.write_text("".join(f"{e} {m} {i} {h} *\n" for e, m, i, h in devices))

    def test_baseline_is_explicit_private_and_no_overwrite(self):
        self.dns([(2000, A, "192.0.2.10", "alpha")])
        self.assertEqual(self.run_cli("check").returncode, 2)
        self.assertFalse(self.state.exists())
        self.parse(self.run_cli("init"), 0)
        self.assertEqual(stat.S_IMODE(self.state.stat().st_mode), 0o600)
        before = self.state.read_bytes()
        self.dns([(2000, B, "192.0.2.11", "beta")])
        self.assertEqual(self.run_cli("init").returncode, 2)
        self.assertEqual(before, self.state.read_bytes())

    def test_new_changed_missing_expired_and_explicit_accept(self):
        self.dns([(2000, A, "192.0.2.10", "alpha"), (0, B, "192.0.2.11", "beta")])
        self.parse(self.run_cli("init"), 0)
        before = self.state.read_bytes()
        self.dns([(2000, A, "192.0.2.12", "changed"), (999, B, "192.0.2.11", "beta"),
                  (2000, C, "192.0.2.13", "new")])
        report = self.parse(self.run_cli("check"), 1)
        self.assertEqual(list(report["new"]), [C])
        self.assertEqual(list(report["changed"]), [A])
        self.assertEqual(list(report["missing"]), [B])
        self.assertEqual(before, self.state.read_bytes())
        self.parse(self.run_cli("accept"), 0)
        report = self.parse(self.run_cli("check"), 0)
        self.assertEqual(list(report["missing"]), [B])
        self.assertFalse(report["alert"])
        self.assertEqual(stat.S_IMODE(self.state.stat().st_mode), 0o600)

    def test_many_current_addresses_one_device(self):
        self.dns([(2000, A, "192.0.2.10", "z"), (2000, A.upper(), "192.0.2.11", "a")])
        report = self.parse(self.run_cli("init"), 0)
        self.assertEqual(report["unchanged"][A], {"ips": ["192.0.2.10", "192.0.2.11"], "hostnames": ["a", "z"]})

    def test_isc_last_revision_and_quoted_hostname(self):
        self.source.write_text(f'''
# exported leases: synthetic
lease 192.0.2.10 {{
  starts 0 1970/01/01 00:00:00;
  ends 0 1970/01/02 00:00:00;
  binding state active;
  hardware ethernet {A};
  client-hostname "alpha # {{}}";
  on release {{ set x = "nested }}"; }}
}}
lease 192.0.2.10 {{ ends never; binding state free; }}
lease 192.0.2.11 {{
  ends epoch 2000;
  binding state active;
  hardware ethernet {B};
  client-hostname "beta";
}}
lease 192.0.2.12 {{
  ends never;
  binding state active;
  hardware ethernet {C};
  client-hostname "gamma {{#}}";
}}
''')
        report = self.parse(self.run_cli("init", "isc"), 0)
        self.assertEqual(list(report["unchanged"]), [B, C])
        self.assertEqual(report["unchanged"][C]["hostnames"], ["gamma {#}"])

    def test_kea_memfile_updates_delete_and_lease_state(self):
        self.source.write_text(
            "address,hwaddr,client_id,valid_lifetime,expire,subnet_id,fqdn_fwd,fqdn_rev,hostname,state,user_context\n"
            f'192.0.2.10,{A},,3600,2000,1,0,0,alpha,0,\n'
            f'192.0.2.10,{A},,0,500,1,0,0,alpha,0,\n'
            f'192.0.2.11,{B},,3600,2000,1,0,0,"beta, lab",0,\n'
            f'192.0.2.12,{C},,3600,2000,1,0,0,gamma,1,\n')
        report = self.parse(self.run_cli("init", "kea"), 0)
        self.assertEqual(list(report["unchanged"]), [B])
        self.assertEqual(report["unchanged"][B]["hostnames"], ["beta, lab"])

    def test_bad_lease_refuses_to_modify_baseline(self):
        self.dns([(2000, A, "192.0.2.10", "alpha")])
        self.parse(self.run_cli("init"), 0)
        before = self.state.read_bytes()
        for bad, fmt in (("truncated", "dnsmasq"), ("lease 192.0.2.11 {", "isc"),
                         ("address,hwaddr\n192.0.2.1,x\n", "kea"),
                         ("duid 01:01:01", "dnsmasq")):
            self.source.write_text(bad)
            self.assertEqual(self.run_cli("accept", fmt).returncode, 2)
            self.assertEqual(before, self.state.read_bytes())

    def test_refuse_nonprivate_state_and_symlink(self):
        self.dns([(2000, A, "192.0.2.10", "alpha")])
        self.parse(self.run_cli("init"), 0)
        self.state.chmod(0o644)
        self.assertEqual(self.run_cli("check").returncode, 2)
        self.state.chmod(0o600)
        link = self.base / "link"
        link.symlink_to(self.state)
        self.assertEqual(self.run_cli("check", state=link).returncode, 2)

    def test_refuse_source_as_state(self):
        self.dns([(2000, A, "192.0.2.10", "alpha")])
        before = self.source.read_bytes()
        self.assertEqual(self.run_cli("init", state=self.source).returncode, 2)
        self.assertEqual(before, self.source.read_bytes())

    def test_escape_html_and_terminal_output(self):
        self.dns([(2000, A, "192.0.2.10", "alpha")])
        self.parse(self.run_cli("init"), 0)
        self.dns([(2000, A, "192.0.2.10", "<script>alert(1)</script>"), (2000, B, "192.0.2.11", "\x1b[31mB")])
        result = self.run_cli("check", report="html")
        self.assertEqual(result.returncode, 1, result.stderr)
        self.assertNotIn("<script>", result.stdout)
        self.assertIn("&lt;script&gt;", result.stdout)
        self.assertIn("default-src 'none'", result.stdout)
        result = self.run_cli("check", report="text")
        self.assertNotIn("\x1b", result.stdout)
        self.assertIn("\\u001b", result.stdout)

    def test_empty_initial_snapshot_refused_missing_check_works(self):
        self.source.write_text("")
        self.assertEqual(self.run_cli("init").returncode, 2)
        self.assertFalse(self.state.exists())
        self.dns([(2000, A, "192.0.2.10", "alpha")])
        self.parse(self.run_cli("init"), 0)
        self.source.write_text("")
        self.assertEqual(list(self.parse(self.run_cli("check"), 0)["missing"]), [A])


if __name__ == "__main__":
    unittest.main()

# LAN Ledger

A small, offline DHCP lease inventory. Compare current leases from a router you administer against an explicitly approved baseline, flag unfamiliar devices and changed lease attributes, and generate a local HTML report. Nothing is scanned on the network, sent to an external service, or automatically blocked.

## Requirements

* Linux or another POSIX system with Python 3.11+ (standard library only).
* A **local copy or export** of the DHCPv4 lease file from your own router. Read permission is enough; the tool never changes the lease file.
* A private state directory owned by your account. No root installation or background service is required.

Download the repository, enter its folder, and run `./lan-ledger --help` (or `python3 lan-ledger --help`). If downloads lost the executable bit, use the Python form.

## Quick start

Create a state directory and initialize the baseline only when the known devices are present. Replace the example path with your own lease export.

```sh
mkdir -p -m 700 "$HOME/.local/state/lan-ledger"
./lan-ledger init --format dnsmasq --source "$HOME/router.leases" \
  --state "$HOME/.local/state/lan-ledger/baseline.json"
```

Initialization is explicit and will not overwrite an existing baseline or accept an empty active lease snapshot. State is written atomically as an owner-only JSON file (mode 0600); symlinks, nonprivate existing state, and state directories writable by other users are refused.

After refreshing your local export:

```sh
./lan-ledger check --format dnsmasq --source "$HOME/router.leases" \
  --state "$HOME/.local/state/lan-ledger/baseline.json"
```

A check is read-only. Results are classified as:

| Category | Meaning |
|---|---|
| New | An active MAC not in the baseline. |
| Changed | An existing MAC has different IP address(es) or reported hostname(s). |
| Missing | Previously approved MAC is not in this active snapshot; informational only. |
| Unchanged | Active MAC and attributes agree with the baseline. |

Exit status is **0** if there are no new or changed devices, **1** on a new or changed device (the local alert), or **2** on configuration, parsing or file errors. New or changed devices warrant investigation, not automatic blocking. Missing devices may simply be offline or have expired leases.

After you have independently verified any unfamiliar devices and changes, accept them explicitly:

```sh
./lan-ledger accept --format dnsmasq --source "$HOME/router.leases" \
  --state "$HOME/.local/state/lan-ledger/baseline.json"
```

This accepts all currently visible records and updates their attributes while retaining missing approved devices. It does not silently forget them. `init` and `accept` exit 0 on a successful baseline write; use `check` to detect alerts. Review before accepting. Do not run overlapping baseline writes: atomic writes prevent partial state, but simultaneous administrators can otherwise overwrite one another's approvals. To start over, deliberately move your old baseline aside, then initialize from a known-good snapshot.

## Local reports

For machine processing, add `--report json`. For a standalone dashboard, write HTML to a **private** file using a restrictive umask, then open the file locally:

```sh
umask 077
./lan-ledger check --format dnsmasq --source "$HOME/router.leases" \
  --state "$HOME/.local/state/lan-ledger/baseline.json" --report html \
  > "$HOME/.local/state/lan-ledger/report.html"
```

The HTML is escaped, script-free, and uses no external assets. A report contains local IPs, MAC addresses, and hostnames. Keep it private. The CLI never sends a notification through email or chat; its exit status and output allow a local scheduler or desktop notification tool you configure to detect an alert. Example, using a Bash shell and an absolute path to the installed CLI:

```sh
if /path/to/lan-ledger check --format dnsmasq \
    --source "$HOME/router.leases" --state "$HOME/.local/state/lan-ledger/baseline.json" >/dev/null; then
  printf 'No new or changed devices\n'
else
  code=$?
  case "$code" in
    1) printf 'LAN Ledger: new or changed DHCP lease!\n' ;;
    *) printf 'LAN Ledger: check failed (status %s)\n' "$code" >&2 ;;
  esac
fi
```

Use your router's documented export mechanism. Do not grant extra permissions to its service or expose the lease file on the public Internet simply to automate the export. The tool does not fetch the file; a scheduled comparison is only as fresh as your local snapshot.

## Supported formats

Format must be selected explicitly. IPv4 DHCP leases only; DHCPv6, arbitrary router log formats, and API/service integrations are not supported. Bad or unsupported records cause a failure rather than silently updating the baseline.

* **dnsmasq:** standard five whitespace-separated fields: absolute expiry in Unix seconds, colon-separated six-byte MAC, IPv4, hostname (or `*`), client ID (or `*`). A zero expiry means an infinite lease. Blank lines and comment lines are ignored. The last record of an address wins.
* **ISC DHCP dhcpd:** DHCPv4 text lease database. Top-level `lease IPv4 { ... }` declarations; `binding state active;`, `hardware ethernet MAC;`, `ends WEEKDAY YYYY/MM/DD HH:MM:SS;` (UTC), `ends epoch UNIX;`, or `ends never;`; optional quoted `client-hostname`. Last block for an IP wins, so subsequent releases supersede older active entries. Other complete top-level declarations and nested statements are ignored. DHCPv6 and unsupported date formats are rejected.
* **Kea DHCPv4 memfile CSV:** export including unique headers `address,hwaddr,valid_lifetime,expire,hostname,state`; extra well-formed columns allowed. Last row for address wins. Only state 0, positive lifetime, unexpired leases are active; zero lifetime deletes the lease. The tool does **not** query Kea's database or import a lease journal without a header.
* For repeatable test snapshots, `--as-of UNIX_SECONDS` uses an explicit comparison time; default is the current clock. Times equal to expiry are considered expired.

Duplicate active leases for a MAC are grouped into sorted IP and hostname sets. DHCP client IDs and other lease metadata are not stored. Baseline records preserve locally observed attributes, not proof of a device's owner.

## Privacy and limitations

LAN Ledger makes no network requests, uses no telemetry or cloud APIs and performs no packet capture, active scans, MAC-vendor lookups, or firewall changes. It reads the user-selected file and writes only an explicitly requested baseline (and output to stdout). The baseline and reports still contain sensitive local device metadata; protect the host filesystem and output of any scheduled tasks.

MAC addresses can be randomized, reused, or spoofed. A newly randomized MAC can look like an unfamiliar device even if the physical device is known. Hostnames and IPs can legitimately change or be false. Static-IP clients, unexpired but disconnected clients, separate subnets, clients not using your DHCP server, and lease-server clock mistakes all affect coverage. Absence of an alert is not proof the network is secure. This tool is inventory assistance, not intrusion detection or device authentication.

## Verification

Run the synthetic end-to-end tests:

```sh
python3 -m unittest discover -s tests -v
```

The tests create temporary lease snapshots and baseline files, exercise the actual CLI, and cover all three supported formats, malformed input, permissions and immutability, unknown/changed/missing state, and HTML/text escaping. No real LAN or router is needed. There is a standard GitHub Actions test workflow. Real router exports were not used during development.

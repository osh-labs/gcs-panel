# Proposal: limit the WFB-ng statistics ports to loopback

Status: [PROPOSED, not applied]. This is a document for the owner's decision (PRD F-310). Nothing
in this repository applies it, and the panel never changes firewall state.

## Finding

The WFB-ng ground profile serves its statistics on TCP port 8103 (JSON lines) and 8003 (msgpack,
used by `wfb-cli`). Both listen on all interfaces, and neither asks for authentication [SOURCE:
WFB-ng `server.py`, the two listen calls take no `interface=` argument; research file
`docs/research/2026-12-27-findings.md` section 1.1].

Any host that can reach the ground station on a network interface can therefore read the link
statistics and settings that these ports publish. The panel reads port 8103 over loopback only and
does not need either port on another interface.

Not checked on the ground station: whether a firewall is already active there, and which other
interfaces the ground station has. [PROPOSED until observed]

## Proposed rule

Accept these two ports on the loopback interface, and drop them on every other interface. The rule
is written for nftables in its own table, so that it can be removed without touching any other
rule.

```
table inet gcspanel_stats {
    chain input {
        type filter hook input priority filter; policy accept;
        iifname "lo" tcp dport { 8003, 8103 } accept
        tcp dport { 8003, 8103 } drop
    }
}
```

The chain policy is `accept`, so the table changes nothing except these two ports. To apply it for
a trial, the owner saves the text above as a file and loads it by hand:

```sh
sudo nft -f gcspanel-stats.nft
```

This does not survive a reboot. Making it permanent (for example by adding the file to the
system's nftables configuration) is a separate owner decision, after the trial.

An alternative with the same effect, if WFB-ng is changed rather than the firewall: bind both
listeners to loopback in WFB-ng. That needs a WFB-ng change or configuration option and is not
proposed here.

## How to check it

From the ground station:

```sh
sudo nft list table inet gcspanel_stats    # the table is loaded
ss -ltn '( sport = :8003 or sport = :8103 )'   # still listening (the firewall does not change this)
```

The panel still shows live link values (it reads port 8103 over loopback), and `wfb-cli gs` on the
ground station still works.

From another host on the same network, with `<gcs-host>` the ground station's address:

```sh
nc -z -w 3 <gcs-host> 8103; echo "exit $?"   # nonzero: not reachable
nc -z -w 3 <gcs-host> 8003; echo "exit $?"   # nonzero: not reachable
```

Run the same two commands before applying the rule, so the change is observed and not assumed.

## How to remove it

```sh
sudo nft delete table inet gcspanel_stats
```

If it was made permanent, also remove it from the system's nftables configuration.

## What it does not cover

- Other WFB-ng ports: the air unit profile (8102, 8002) on the air unit, and the WFB-ng data and
  tunnel ports. Only the two ground statistics ports are in scope.
- The air unit. Its statistics ports are a separate proposal, on a separate system.
- Local users and processes: any program on the ground station can still read both ports over
  loopback. The rule limits network exposure, not local access.
- IPv6 and IPv4 are both covered by the `inet` table; a listener on another transport (UDP) is not.
- Another firewall manager (for example firewalld or ufw) that reloads the ruleset and removes
  this table. Whether one runs on the ground station is not known.
- Authentication. The ports still have none; the rule only removes the network path.

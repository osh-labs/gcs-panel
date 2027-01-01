# Root helper: manual install

[PROPOSED] None of this has been run on the ground station. The commands are for the owner to run
by hand at build plan 6.4 (stage 3: ground controls), with the props off, the vehicle disarmed,
and bench power only. No script in this repository runs them, and the build installs nothing.

Which launch method the ground station provides, `pkexec` (polkit) or `sudo -n`, is not known
(gap G10). The panel uses `pkexec` by default; `[controls] launch = "sudo"` in the local
configuration selects `sudo -n`. Install only the launch file for the method you use.

All commands run from the root of the repository checkout. `sudo` here is the owner typing a
command at the terminal, not the panel.

## Files

| Template | Installed as | Owner | Mode |
|---|---|---|---|
| `src/gcspanel/control/helper.py`, with a first line added | `/usr/local/libexec/gcspanel-helper` | root | 0755 |
| (directory) | `/etc/gcspanel` | root | 0755 |
| `packaging/helper/helper.toml` | `/etc/gcspanel/helper.toml` | root | 0644 |
| `packaging/helper/org.gcspanel.helper.policy` (pkexec only) | `/usr/share/polkit-1/actions/org.gcspanel.helper.policy` | root | 0644 |
| `packaging/helper/gcspanel-helper.sudoers.in` (sudo only) | `/etc/sudoers.d/gcspanel-helper` | root | 0440 |

The helper refuses to run unless the helper, `/etc/gcspanel`, and `/etc/gcspanel/helper.toml` are
each owned by root and not writable by group or others.

## 1. Helper

The installed file is the helper source with the first line `#!/usr/bin/python3 -I`. It uses only
the standard library and must run under the system Python (3.12 or 3.14) [PROPOSED until stage 3].

```sh
sudo install -d -o root -g root -m 0755 /usr/local/libexec
{ printf '#!/usr/bin/python3 -I\n'; cat src/gcspanel/control/helper.py; } \
  | sudo tee /usr/local/libexec/gcspanel-helper > /dev/null
sudo chown root:root /usr/local/libexec/gcspanel-helper
sudo chmod 0755 /usr/local/libexec/gcspanel-helper
```

Check:

```sh
stat -c '%U:%G %a %n' /usr/local/libexec/gcspanel-helper    # root:root 755
head -n 1 /usr/local/libexec/gcspanel-helper                 # #!/usr/bin/python3 -I
tail -n +2 /usr/local/libexec/gcspanel-helper | cmp - src/gcspanel/control/helper.py && echo same
/usr/bin/python3 --version
```

## 2. Configuration

Review `packaging/helper/helper.toml` first. If a value differs on this ground station, edit the
installed copy, not the tracked template. `power_allowlist` changes only by owner decision.

```sh
sudo install -d -o root -g root -m 0755 /etc/gcspanel
sudo install -o root -g root -m 0644 packaging/helper/helper.toml /etc/gcspanel/helper.toml
```

Check:

```sh
stat -c '%U:%G %a %n' /etc/gcspanel /etc/gcspanel/helper.toml    # root:root 755, root:root 644
cat /etc/gcspanel/helper.toml
```

## 3a. Launch with pkexec (default)

The action lets the user of an active local session run the helper without a password (PRD Q6,
accepted by the owner). Inactive and remote sessions are refused.

```sh
sudo install -o root -g root -m 0644 packaging/helper/org.gcspanel.helper.policy \
  /usr/share/polkit-1/actions/org.gcspanel.helper.policy
```

Check:

```sh
stat -c '%U:%G %a %n' /usr/share/polkit-1/actions/org.gcspanel.helper.policy   # root:root 644
pkaction --action-id org.gcspanel.helper --verbose   # implicit active: yes, inactive: no, any: no
```

## 3b. Launch with sudo -n (only if pkexec is not used)

Replace `<panel-user>` below with the login name of the user who runs the panel (not
necessarily the user running these commands). The result holds a local user name: keep it out
of the repository.

The file is staged in a new private temporary file (`mktemp` gives it a unique name and mode
0600), so no other local user can create or change it between the check and the install. Each
step runs only if the one before it succeeded: a failed check installs nothing. The installed
file is checked again, and the temporary file is removed in every case.

```sh
panel_user='<panel-user>'
tmp=$(mktemp) && (
  id -u "$panel_user" > /dev/null \
  && sed "s/@USER@/$panel_user/" packaging/helper/gcspanel-helper.sudoers.in > "$tmp" \
  && sudo visudo -c -f "$tmp" \
  && sudo install -o root -g root -m 0440 "$tmp" /etc/sudoers.d/gcspanel-helper \
  && sudo visudo -c -f /etc/sudoers.d/gcspanel-helper
); status=$?; rm -f "$tmp"; echo "exit $status"
```

`exit 0` means the rule is installed and valid. If the final check fails, remove
`/etc/sudoers.d/gcspanel-helper` at once (see Removal).

Then set `launch = "sudo"` under `[controls]` in the local configuration file (`*.local.toml`).

Check:

```sh
stat -c '%U:%G %a %n' /etc/sudoers.d/gcspanel-helper   # root:root 440
sudo visudo -c
sudo -n -l /usr/local/libexec/gcspanel-helper           # prints the helper path
```

## 4. Checks of build plan 6.4 step 2

Confirm the helper is root-owned (the `stat` checks above), then that it refuses when called
directly. None of these calls runs a system command: each refusal comes before the first step.
Use `sudo -n` in place of `pkexec` if that is the launch method.

```sh
/usr/local/libexec/gcspanel-helper link-stop; echo "exit $?"
#   not root: one JSON line with "code": "CONFIG" ("must run as root"), exit 3
pkexec /usr/local/libexec/gcspanel-helper set-power 2; echo "exit $?"
#   index outside the allowlist: "code": "NOT_ALLOWED", exit 4
pkexec /usr/local/libexec/gcspanel-helper set-power 0; echo "exit $?"
#   index 0 is always refused: "code": "NOT_ALLOWED", exit 4
pkexec /usr/local/libexec/gcspanel-helper set-power 1 --force; echo "exit $?"
#   any extra argument: "code": "USAGE", exit 2
```

Stop if any of these behaves otherwise, and do not go on to step 3.

## Removal

```sh
sudo rm -f /usr/local/libexec/gcspanel-helper /etc/gcspanel/helper.toml \
  /usr/share/polkit-1/actions/org.gcspanel.helper.policy /etc/sudoers.d/gcspanel-helper
sudo rmdir /etc/gcspanel
```

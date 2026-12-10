# MQA

MQA is a Windows automation bot for the career modes in **Umamusume: Pretty Derby**. It serves a local
FastAPI web UI, captures the active game's authentication with Frida, calls the live game API, and
drives career decisions through scenario-specific strategies. Windows is its home; an optional Linux
mode (an always-on Linux machine at home or a VPS, no screen needed) is set up step by step in
[Setup on Linux / a VPS](#setup-on-linux--a-vps-optional) and described in full in [LINUX.md](LINUX.md).

**Discord:** questions, help and updates on the MQA server: https://discord.gg/UaqaVd8USa

Supported scenarios, as numbered in MQA's startup menu (the `--scenario` name is in brackets):

1. MANT/Trackblazer (`mant`)
2. Unity/Aoharu (`unity`)
3. URA Finale (`ura`)
4. Grand Live/Grand Concert (`grand`)
5. Grandmasters (`gm`)

## Setup on Windows (normal)

**You need** the Steam version of Umamusume (installed and fully updated), plus:

- **Python 3.10 to 3.14.** On [python.org](https://www.python.org/downloads/windows/) pick a
  **3.13.x "Windows installer (64-bit)"** (not a newer version than 3.14), and tick
  **"Add python.exe to PATH"** in the installer.
- **Node.js and Git.** Open **PowerShell** (Start menu, type PowerShell) and run:

  ```powershell
  winget install -e --id OpenJS.NodeJS
  winget install -e --id Git.Git
  ```

When everything is installed, **close PowerShell and open a new one** (so it sees the new programs).

**1. Get MQA and install it** (git asks you to sign in to GitHub the first time):

```powershell
git clone https://github.com/Mcqueenkel/lmao-repo.git MQA
cd MQA
python -m pip install -r requirements.txt
npm.cmd install
```

(`npm.cmd` instead of `npm` avoids PowerShell's "running scripts is disabled" error.)

**2. Start it:**

```powershell
python main.py
```

1. Type the scenario number from the menu (or skip the menu with `python main.py --scenario mant`).
2. MQA opens Umamusume through Steam. Reach the in-game **home menu within 3 minutes**; MQA captures
   your login there and closes the game. (If it times out, close the game and run it again.)
3. Open **http://127.0.0.1:1616**, log in with your **Steam username and password** (and the Steam
   Guard code if asked), pick the trainee, deck, friend and parents, and start.

Leave the PowerShell window open while MQA runs; press **Ctrl+C** in it to stop. Next time: open
PowerShell, `cd MQA`, `python main.py`.

**Handy options:**

```powershell
python main.py 8080        # another port (then open http://127.0.0.1:8080)
python main.py --no-game   # start without opening the game (see below)
```

**Without the game (`--no-game`):** the first `--no-game` start still opens the game once; when you
log in, MQA saves the login to `%USERPROFILE%\.mqa\` (`auth_config.json` and
`steam_refresh_token`). Every later `--no-game` start skips the game and Frida and logs in by itself,
and it reads the game version from the App Store, so a game update needs no game run. That folder
lets anyone sign in as your account: never share or sync it. To start over (another in-game account,
or a 1055 error), delete it and run `--no-game` once with the game again.

Optional command-line driver, in a 2nd PowerShell window while MQA runs (no browser needed):

```powershell
cd MQA
python mqa_cli.py status                          # what MQA is doing (also: account, log, history, presets)
python mqa_cli.py start --preset fan --runs 3     # uses the team you last picked in the web UI
python mqa_cli.py stop
```

Run `python mqa_cli.py --help` for all commands (`pause`, `resume`, `watch`, `login` with MQA's saved
Steam login, `--json` output).

Optional Discord remote, in a 2nd PowerShell window (setup steps are at the top of the file):

```powershell
cd MQA
python discord_remote.py
```

Run one MQA per Steam account at a time.

**Updating:**

```powershell
cd MQA
# MQA rewrites these game-data files on every run; this resets them (your presets are kept)
git checkout -- ':(glob)data/*.json' public/assets/data/uma_race_data.json
git pull
python -m pip install -r requirements.txt
npm.cmd install
```

## Setup on Linux / a VPS (optional)

Only for when the laptop can't stay on. **Stay on Windows if you can.** [LINUX.md](LINUX.md) is the
full reference and has the error-code table. Every command below runs **on the PC, in PowerShell, in
the MQA folder**: `ssh mqa-box "..."` runs the quoted part on the VPS.

**Rules**

- **Never** run the game (on any device with this Steam account) or Windows MQA while the VPS MQA
  runs. Stop the VPS first (section E). An error 391 means this rule was broken.
- One in-game account at a time.
- Never open port 1616 to the internet. Reach the web UI only through the ssh tunnel (section D).

### A. PC shortcut (once per PC)

`mqa-box` is a shortcut for the VPS's address, port and user, so you never type them. You need an
SSH key: if `$HOME\.ssh\id_ed25519.pub` doesn't exist, make one with `ssh-keygen -t ed25519` (press
Enter at every question). Then add the shortcut with your VPS's IP and SSH port:

```powershell
Add-Content "$HOME\.ssh\config" "`nHost mqa-box`n    HostName <VPS IP>`n    Port <SSH port>`n    User mqa"
```

`ssh root@mqa-box` uses the same shortcut as `root`.

### B. Install on a fresh VPS (once; again only after a VPS rebuild)

Ubuntu 24.04 or newer, or Debian 12, x86-64, with root. (Ubuntu 22.04 needs a newer Node first: see
LINUX.md section 1.)

1. **Let your key in as root.** ssh first asks you to type `yes` for the new host, then the root
   password, once. Paste it with right-click; nothing shows while you type. It must print
   `KEY-ADDED`; after that no password is needed.

   ```powershell
   $k = Get-Content "$HOME\.ssh\id_ed25519.pub"
   ssh root@mqa-box "mkdir -p ~/.ssh && chmod 700 ~/.ssh && echo '$k' >> ~/.ssh/authorized_keys && chmod 600 ~/.ssh/authorized_keys && echo KEY-ADDED"
   ```

2. **System packages and the `mqa` user.** It gets no password and no sudo, your key logs in as it,
   and its services start at boot:

   ```powershell
   ssh root@mqa-box "apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y git ca-certificates python3 python3-venv nodejs npm && adduser --disabled-password --gecos '' mqa && install -d -m 700 -o mqa -g mqa /home/mqa/.ssh && install -m 600 -o mqa -g mqa ~/.ssh/authorized_keys /home/mqa/.ssh/ && loginctl enable-linger mqa"
   ```

3. **Send the code and install MQA** (Python venv + steam-user; a few minutes). `git push` sends only
   **committed** code, never uncommitted edits. It must end with `linux_setup: done`. If it stops with
   a `sudo` error, a package is missing: run step 2 again (ignore `user 'mqa' already exists`), then
   the last line again.

   ```powershell
   ssh mqa-box "git init -b main ~/mqa"
   git push mqa-box:mqa main:pc
   ssh mqa-box "cd ~/mqa && git merge --ff-only pc && bash scripts/linux_setup.sh"
   ```

4. **Copy the timing seed**, before MQA's first start (otherwise the account's play rhythm changes):

   ```powershell
   scp career_bot\.timing_dna mqa-box:mqa/career_bot/
   ssh mqa-box "chmod 600 ~/mqa/career_bot/.timing_dna"
   ```

5. **Install the services.** In the second line, put your scenario (`mant`, `unity`, `ura` or
   `grand`) and time zone (only changes log timestamps). It prints the two lines it set. Run the
   second line again any time to switch scenario (with MQA stopped). **Don't start MQA yet.**

   ```powershell
   ssh mqa-box "mkdir -p ~/.config/systemd/user && cp ~/mqa/deploy/mqa.service ~/mqa/deploy/mqa-discord.service ~/.config/systemd/user/ && ([ -f ~/.config/mqa/mqa.env ] || install -m 600 ~/mqa/deploy/mqa.env.example ~/.config/mqa/mqa.env)"
   ssh mqa-box "sed -i -e 's/--scenario [a-z]*/--scenario mant/' -e 's|^#*Environment=TZ=.*|Environment=TZ=Asia/Jakarta|' ~/.config/systemd/user/mqa.service && systemctl --user daemon-reload && grep -E '^(ExecStart|Environment=TZ)' ~/.config/systemd/user/mqa.service"
   ```

### C. Move your login to the VPS (first time, and after every game update or in-game account switch)

1. **Stop the VPS MQA** if it runs: `ssh mqa-box "systemctl --user stop mqa"`.
2. **Pick the account.** In the game, make the in-game account you want on the VPS the active one,
   then close the game.
3. **Export it.** In a new PowerShell window in the MQA folder (the setting lives only in this window):

   ```powershell
   $env:UMA_AUTH_CONFIG = "$HOME\.mqa\auth_config.json"
   python main.py
   ```

   MQA opens the game and captures auth as usual. Log in at http://127.0.0.1:1616 and wait for
   `[identity] saved to C:\Users\...\.mqa\auth_config.json` in the console.

   *Optional, first time only: the AI brain* (without it the VPS learns from scratch). While this MQA
   still runs, in a **second** window, with any one-off passphrase without spaces:

   ```powershell
   curl.exe -fsS -X POST -F "password=<passphrase>" http://127.0.0.1:1616/api/ai/export -o "$HOME\ai-brain.aibrain"
   scp "$HOME\ai-brain.aibrain" mqa-box:
   Remove-Item "$HOME\ai-brain.aibrain"
   ```

   Then press **Ctrl+C** in the first window, check that the game is closed, and **close that
   window**. Never set `UMA_AUTH_CONFIG` for good (`setx`): every Windows login would rewrite the file.
4. **Copy it, then delete the PC copy.** The file signs game requests as your account: treat it like
   a password.

   ```powershell
   scp "$HOME\.mqa\auth_config.json" mqa-box:.mqa/
   ssh mqa-box "chmod 600 ~/.mqa/auth_config.json"
   Remove-Item "$HOME\.mqa\auth_config.json"
   ```

5. *Optional, first time only: your other saved state.* Discord webhook and remote, event choices and
   learned outcomes, career history, and your current presets. scp prints an error for any file you
   don't have and copies the rest. Afterwards this state drifts apart on the two machines: the one
   that ran last is newest.

   ```powershell
   ssh mqa-box "mkdir -p ~/mqa/uma_runtime && chmod 700 ~/mqa/uma_runtime"
   scp uma_runtime\discord.json uma_runtime\discord_remote.json uma_runtime\event_overrides.json uma_runtime\event_choice_outcomes.json uma_runtime\events_seen.json uma_runtime\career_history.json mqa-box:mqa/uma_runtime/
   ssh mqa-box "chmod 600 ~/mqa/uma_runtime/*.json"
   scp -r data\presets mqa-box:mqa/data/
   ```

### D. Start, log in, use

```powershell
ssh mqa-box "systemctl --user enable --now mqa"
ssh mqa-box "journalctl --user -u mqa -n 20 --no-pager"
```

A good start shows `[auth] using the carried identity ...` and `Access the Web UI at:
http://127.0.0.1:1616`. If you exported the AI brain (C3), import it now with the same passphrase;
the reply must contain `"imported":true`:

```powershell
ssh mqa-box "curl -fsS -F file=@ai-brain.aibrain -F password=<passphrase> http://127.0.0.1:1616/api/ai/import && rm ai-brain.aibrain"
```

**Open the web UI.** Keep this window open; it prints nothing, which is normal:

```powershell
ssh -N -L 1616:127.0.0.1:1616 mqa-box
```

Browse to **http://127.0.0.1:1616**, log in with your Steam username and password (plus the STEAM
GUARD CODE if asked), pick trainee, deck, friend and parents, and start. Then you can close the
tunnel and the laptop; the run carries on. If the tunnel says `Address already in use`, Windows MQA
is running: stop it (rule 1).

| What | Command |
|---|---|
| Is it running? | `ssh mqa-box "systemctl --user status mqa --no-pager"` |
| Follow the log (Ctrl+C only stops watching) | `ssh mqa-box "journalctl --user -u mqa -f"` |
| Last hour of log | `ssh mqa-box "journalctl --user -u mqa --since '1 hour ago' --no-pager"` |
| Stop (a career resumes later) | `ssh mqa-box "systemctl --user stop mqa"` |
| Restart (logs itself back in) | `ssh mqa-box "systemctl --user restart mqa"` |
| Get the last career's decision log | `scp mqa-box:mqa/uma_runtime/bot_logs/latest_career_log.json .` |
| It crashed 4 times in 15 min and stays failed | read the log, fix the cause, then `ssh mqa-box "systemctl --user reset-failed mqa && systemctl --user start mqa"` |

- **Your first login saves the Steam login** (`~/.mqa/steam_refresh_token`, not your password).
  After any restart or reboot MQA logs itself back in with it, no password or Guard code; the log
  shows `[auth] auto-login with the saved Steam login: ok`. A run started with runs = 0 (forever)
  starts again by itself (`[auth] auto-start of preset 'fan' ...: ok`), saved in
  `uma_runtime/autostart_run.json`. Pressing Stop, or the loop giving up on an error, forgets it:
  then start again through the tunnel. NO CD and CAREER (MIN) are kept too
  (`uma_runtime/turn_delay.json`).
- If the log says `auto-login ... FAILED` (Steam revoked it, or months went by), log in once through
  the tunnel with password and Guard code: that saves a new one.

### E. Going back to Windows

```powershell
ssh mqa-box "systemctl --user disable --now mqa"
ssh mqa-box "systemctl --user is-active mqa"
```

The second line must **not** print `active`. Then use Windows MQA as usual. To come back: close
Windows MQA and the game, redo section C if you switched in-game accounts or the game updated in the
meantime, then section D.

### F. After a game update

1. `ssh mqa-box "systemctl --user stop mqa"`.
2. On Windows, open the game to the title screen, let it finish downloading, and close it.
3. Section C (export and copy `auth_config.json`), then section D.

### G. Update MQA on the VPS (after committing on the PC)

```powershell
ssh mqa-box "systemctl --user stop mqa"
git push mqa-box:mqa main:pc
ssh mqa-box "cd ~/mqa && git merge --ff-only pc && bash scripts/linux_setup.sh && diff deploy/mqa.service ~/.config/systemd/user/mqa.service"
```

The diff shows the lines you set in B5 (time zone, scenario). If it shows anything else, the service
file changed: redo B5, which copies the new file and sets those lines again. Then start it and log in
again (D):

```powershell
ssh mqa-box "systemctl --user daemon-reload && systemctl --user start mqa"
```

If the merge refuses because files changed on the VPS, reset the generated data (your presets are
kept) and run the merge line again:

```powershell
ssh mqa-box "git -C ~/mqa checkout -- ':(glob)data/*.json' public/assets/data/uma_race_data.json"
```

If it still refuses over `data/presets/...`, the VPS copy of a preset differs from the commit:
`ssh mqa-box "git -C ~/mqa checkout -- data/presets"` resets the VPS presets to the committed ones;
copy yours again afterwards (C5).

### H. Lock down the VPS (recommended, once)

Once `ssh mqa-box "echo ok"` and `ssh root@mqa-box "echo ok"` both work without a password, turn off
password logins so only your key gets in. The last line must print `passwordauthentication no` and
`permitrootlogin without-password`. If you ever lose the key, your VPS provider's web console still
gets you in. Also change the root password, and never keep it in a file in the MQA folder or OneDrive.

```powershell
ssh root@mqa-box "printf 'PasswordAuthentication no\nKbdInteractiveAuthentication no\nPermitRootLogin prohibit-password\n' > /etc/ssh/sshd_config.d/00-mqa.conf && sshd -t && systemctl restart ssh"
ssh root@mqa-box "sshd -T | grep -E '^(passwordauthentication|permitrootlogin)'"
```

## Good to know

- The web UI only listens on this computer (`127.0.0.1`).
- On Windows, starting `main.py` really launches the game and logs in, and it force-closes any program
  already using the chosen port. Don't start it just to check that it works.
- Don't delete `uma_runtime/device_seed` (created on the first run): it keeps MQA looking like the same
  device to the game server. It is random per install and never committed. (When you first update to
  the version that added it, the game server sees a new device once.)

## Tests

Tests are offline and can be run directly without the game or network:

```powershell
python tests/test_event_scorer.py
python tests/test_stabilization_guards.py
```

For the whole suite, install the test-only extras (pytest, and httpx for the API tests) once:

```powershell
python -m pip install -r requirements-dev.txt
python -m pytest tests
```

## Project map

- `main.py` — startup, auth capture, FastAPI state, and career-control endpoints
- `discord_remote.py` — optional Discord slash-command remote that calls MQA's local web API
- `uma_api/client.py` — encrypted live-game API boundary, retries, and circuit breaker
- `career_bot/runner.py` — career turn loop and action dispatch
- `career_bot/core/` — reusable decision, race, event, skill, learning, and reporting logic
- `career_bot/scenarios/` — URA, Unity, Grand Live, and MANT-specific behavior
- `public/` — browser UI
- `data/*.json` — generated reference data
- `data/presets/` — personal run presets; preserve these unless intentionally editing a preset
- `uma_runtime/` — gitignored logs and local runtime configuration
- `deploy/`, `scripts/linux_setup.sh` — optional Linux host (see `LINUX.md`)

See `CLAUDE.md`, `STRUCTURE.md`, `DEPENDENCIES.md`, and `LINUX.md` for deeper implementation and setup notes.

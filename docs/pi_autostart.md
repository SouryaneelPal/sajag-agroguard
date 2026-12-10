# Auto-start on the Pi

Normally you start the backend and the data logger by hand, and they stop when you log
out or the Pi reboots. With the two **systemd services** in `raspberry_pi/deploy/`, the
Pi does it for you:

- both programs **start by themselves at boot**,
- they **restart if they crash**,
- the backend **restarts if it freezes** (the watchdog, explained below).

| Service | What it runs |
|---|---|
| `sajag-backend` | the web API, the UI and the valve (`uvicorn app.main:app`, port 8000) |
| `sajag-logger` | `data_logger.py` (sensors to CSV and the database) |

The backend listens on **127.0.0.1 only**. That means only programs on the Pi itself can
reach it, not other computers on the Wi-Fi. This matters because the API has no login yet.
From the Mac you reach it through an SSH tunnel (see [Open the UI from the Mac](#open-the-ui-from-the-mac)).

## Install

Run these commands on the Pi (log in with `ssh souryaneel@agroguard.local`):

```bash
cd ~/sajag-agroguard
git checkout main
git pull
source ~/agroguard-venv/bin/activate
pip install -r raspberry_pi/requirements.txt
bash raspberry_pi/deploy/install_services.sh
```

Run the script as yourself, **not** with `sudo` in front. It asks for your password
because a few steps need root, and it prints why before each one. It:

1. checks that the user, the repo folder and the venv match the unit files, and that no
   backend or logger is already running by hand (if one is, it tells you how to stop it);
2. copies `sajag-backend.service` and `sajag-logger.service` to `/etc/systemd/system/`;
3. copies `sajag.env.example` to `/etc/sajag/sajag.env`, **only if that file does not
   exist yet**, so your own settings are never overwritten;
4. turns both services on at boot and starts them now;
5. prints their status.

You can run it again at any time, for example after a `git pull` that changed the unit
files. It just updates and restarts the services.

## Settings: `/etc/sajag/sajag.env`

Both services read the same settings file:

| Setting | Value | Meaning |
|---|---|---|
| `SAJAG_DB_PATH` | `.../raspberry_pi/data/sajag.db` | where the database is |
| `SAJAG_VALVE` | `uno` | the real valve through the Uno (the logger then skips the Uno) |
| `SAJAG_DEMO_MODE` | `1` | **demo mode ON**: every dose runs for a few seconds only |
| `SAJAG_DEMO_VALVE_SECONDS` | `10` | how long a demo dose runs |

Because both services read `SAJAG_VALVE=uno`, **only the backend opens the Uno's serial
port**. The logger leaves the Uno alone, and the backend saves the Uno's water readings
itself. The port is also opened in exclusive mode, so a second program would get an
error instead of sharing it.

### Turn demo mode off

Demo mode starts ON on purpose. To turn it off:

```bash
sudo nano /etc/sajag/sajag.env
#   put a # in front of the line:  # SAJAG_DEMO_MODE=1
#   save with Ctrl+O, Enter, and leave with Ctrl+X
sudo systemctl restart sajag-backend sajag-logger
```

To turn it back on, remove the `#` and restart again. With demo mode off, a dose runs
for its full planned time on a real valve. That is still for bench testing only, because the API
has no login yet.

## Check that it works

```bash
systemctl status sajag-backend sajag-logger     # "active (running)" in green is good
curl -s http://127.0.0.1:8000/health; echo       # the backend answers
curl -s http://127.0.0.1:8000/api/valve/state; echo   # the valve state, as JSON
```

Press `q` to leave the status screen.

## Read the logs

The services print into the system journal (no extra log files):

```bash
journalctl -u sajag-backend -f        # follow the backend live (Ctrl+C to stop watching)
journalctl -u sajag-logger -f         # follow the logger live
journalctl -u sajag-backend -b        # everything since the last boot
journalctl -u sajag-backend --since "10 min ago"
```

Watching the logs does not stop the service. Ctrl+C only stops `journalctl`.

## Stop, start, restart

```bash
sudo systemctl stop sajag-backend sajag-logger      # stop now (starts again at next boot)
sudo systemctl start sajag-backend sajag-logger     # start again
sudo systemctl restart sajag-backend                # stop + start, e.g. after a git pull
sudo systemctl disable sajag-backend sajag-logger   # do not start at boot any more
sudo systemctl enable sajag-backend sajag-logger    # start at boot again
```

Stopping the backend is safe while the valve is open. systemd sends it SIGTERM, and the
backend then sends `STOP` to the Uno before it exits. The logger gets SIGINT (like
Ctrl+C), so it closes its sensors and files properly.

If you want to run the backend or logger **by hand** for a test, stop the service first
(`sudo systemctl stop sajag-backend sajag-logger`). Two copies would fight over port
8000 and over the Uno.

## Open the UI from the Mac

On the **Mac**, open a tunnel and leave it running:

```bash
ssh -N -L 8001:127.0.0.1:8000 souryaneel@agroguard.local
```

Then open <http://127.0.0.1:8001/ui/ui-prototype.html> in the browser. We use port 8001
on the Mac because something else on the Mac already uses 8000. Ctrl+C closes the tunnel.

## What happens when something goes wrong

- **It crashes.** systemd starts it again after a few seconds (5 s for the backend,
  10 s for the logger).
- **It keeps crashing.** After 5 failed starts in 5 minutes, systemd stops trying, so it
  does not loop forever. Read why with `journalctl -u sajag-backend -b`, fix the
  problem, then:

  ```bash
  sudo systemctl reset-failed sajag-backend sajag-logger
  sudo systemctl start sajag-backend sajag-logger
  ```

- **The backend freezes (the watchdog).** While the backend is healthy, it tells systemd
  "I'm alive" (`WATCHDOG=1`) every 15 s. Healthy means the valve loop is still running and
  the database answers. If 30 s pass with no message, systemd kills the backend and starts
  it again. In the journal this shows as `Watchdog timeout`.
- **The Pi itself freezes or loses power.** Then nothing on the Pi can help. The Uno is
  the **last safety net**: it closes the valve by itself 10 s after the last `HEARTBEAT`
  from the Pi. So a stuck Pi can never leave the valve open.
- **The Uno is not plugged in at boot.** The backend waits up to 30 s for its USB port,
  then starts anyway and shows the valve as "unavailable". Plug the Uno in, then run
  `sudo systemctl restart sajag-backend`.

## Remove everything

```bash
bash ~/sajag-agroguard/raspberry_pi/deploy/uninstall_services.sh
```

This stops both services (the valve gets `STOP` first), turns off auto-start and deletes
the unit files. Your settings file `/etc/sajag/sajag.env` is kept. To delete it too:

```bash
bash ~/sajag-agroguard/raspberry_pi/deploy/uninstall_services.sh --remove-settings
```

The database and the CSV logs are never deleted by either script.

## The files

| File | What it does |
|---|---|
| `raspberry_pi/deploy/sajag-backend.service` | systemd unit for the backend |
| `raspberry_pi/deploy/sajag-logger.service` | systemd unit for the data logger |
| `raspberry_pi/deploy/sajag.env.example` | starting settings (copied to `/etc/sajag/sajag.env`) |
| `raspberry_pi/deploy/wait_for_uno.sh` | waits up to 30 s for the Uno's port before the backend starts |
| `raspberry_pi/deploy/install_services.sh` | installs or updates the services |
| `raspberry_pi/deploy/uninstall_services.sh` | removes them |
| `raspberry_pi/app/systemd_notify.py` | tells systemd "ready" and "alive" (the watchdog) |

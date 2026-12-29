# Options, testing and code

[← Back to the README](../README.md)

## Options

Options go after `app`. For example, to ignore the weight in Rouvy or Zwift:

```powershell
python -m virtual_gear_bridge app --weight 87
```

| To | Use |
| --- | --- |
| list all options | `python -m virtual_gear_bridge app --help` |
| change the name Rouvy or Zwift shows | `--name` after `app`, `virtual` or `ride` |
| log every message | `-v` before the step: `python -m virtual_gear_bridge -v app` |

## Test one link at a time

These steps run without the window. **Ctrl+C** stops any of them and, where the KICKR is
used, restores its normal wheel size.

### 1. Rouvy to the virtual trainer

Start this before Rouvy, then choose `KICKR V5 Virtual` as the smart trainer.

```powershell
python -m virtual_gear_bridge virtual
```

> [!WARNING]
> Don't ride with this step: there is no real trainer behind it.

### 2. The KICKR alone

Close other apps that use it, then pedal and compare gears.

```powershell
python -m virtual_gear_bridge kickr --grade 2 --ratio 1.5
```

### 3. A full ride

`--gear` is the chainring and cog your chain sits on. Without it, the window's setting is used.

```powershell
python -m virtual_gear_bridge ride --gear 42x14
```

## Code

| Module | Job |
| --- | --- |
| `apps/` | one module per training app: how it recognises the trainer, and its help texts |
| `virtual_trainer.py`, `services.py` | the trainer the app sees |
| `dircon.py` | Bluetooth services over the network |
| `zwift.py`, `ftms.py` | messages to and from the training app |
| `model.py` | the commands and readings passed between modules |
| `gears.py` | gear ratio to wheel size |
| `bridge.py` | keeps the KICKR in the state the training app asked for |
| `kickr.py`, `wahoo.py` | KICKR connection and commands |
| `controller.py` | what the window shows, and what you can change in it |
| `window.py`, `window.html` | the window, a page served only to this computer |
| `settings.py` | remembers the gear, the training app and which apps are turned off in `.virtual-gear-bridge.json` in your home folder |
| `cli.py` | the commands above |

### Add a training app

1. Add `apps/<app>.py` with a `TrainingApp`. `apps/rouvy.py` is the example and `apps/base.py`
   lists what it needs. If the app talks differently, give it its own `session`.
2. Put it in the list in `apps/__init__.py`. The window, its help and `--for <app>` follow.

Zwift has had one short, almost flat ride, with shifts up to its hardest gear. **Real hills in
Zwift haven't been ridden yet.**

Run the tests:

```powershell
python -m unittest
```

They need no trainer and no training app:

- **Each module** has its own tests.
- **The window's page** runs in Edge, without showing it (`test_page.py`).
- **The whole app** runs with a pretend KICKR, training app and window (`test_whole_app.py`). The
  pretend parts are in `pretend.py`.
- **A recorded Rouvy ride** is played back, with the real KICKR's answers (`test_rouvy_ride.py`).
- **A Zwift ride** is played back from the app's log, with a pretend KICKR (`test_zwift_ride.py`).

## Build the installer

Needs 64-bit Python and [Inno Setup](https://jrsoftware.org/isinfo.php) 6.7 or newer:

```powershell
winget install JRSoftware.InnoSetup
powershell -ExecutionPolicy Bypass -File packaging\build.ps1
```

The result is `dist\VirtualGearBridge-Setup-x64.exe`. The version comes from `pyproject.toml`.

- Its background, `packaging\background.png`, is drawn from `background.svg` at three times the size.
- It installs for the current user only, so it needs no administrator rights.
- It asks which training apps to show, and saves that with `virtual_gear_bridge choose`.
- It refuses to install while the app is running, so a ride is never cut off.
- The installed app has no terminal. It shows errors in a message box and writes
  `virtual-gear-bridge.log` in the `%TEMP%` folder.

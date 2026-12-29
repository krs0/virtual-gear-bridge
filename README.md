# Virtual Gear Bridge

**Virtual shifting in Rouvy or Zwift for the Wahoo KICKR V5**, the premium trainer Wahoo couldn't be bothered to add it to.

**No fuss:** run the installer, pick your training app, enter your bike's gear, and ride.

<p align="center">
  <img src="docs/app.gif" width="380" alt="The app during a Zwift ride: the virtual gear goes from 4.84 to 3.74 while the chain turns and power, cadence and hill change">
</p>

![Zwift Click to Rouvy or Zwift over Bluetooth, Rouvy or Zwift to this app over a network link inside the laptop, and this app to the KICKR over Bluetooth](docs/how-it-works.svg)

## Why this exists

I tried two other apps first. Both do a lot more than this one, and that created all kinds of
problems, from overly complicated setup to unjustified costs:

- **[BikeControl](https://bikecontrol.app)** locks its virtual shifting behind the paid Pro
  version: a subscription, or a much bigger one-time payment.
- **[QZ](https://github.com/cagnulein/qdomyos-zwift)** was way too complex when I tried it. I
  never got to a simple, working setup. But its open source code taught me how the Bluetooth
  protocols work, and inspired how this app talks to the trainer. Thank you!

So this app does **one thing**: virtual shifting in Rouvy or Zwift on a KICKR V5. It's free, and there
is almost nothing to set up. If you need more than that, I recommend either of the two apps
above.

## You need

- **64-bit Windows** 10 or 11 with Bluetooth turned on
- **Rouvy** or **Zwift** on the same computer
- **Wahoo KICKR V5** and **Zwift Click V2**

> [!NOTE]
> Don't add the KICKR or the Clicks in Windows' Bluetooth settings. The app finds the
> KICKR, and Rouvy or Zwift finds the Clicks.

## Install

### Option 1: the installer

For most people.

1. Download **`VirtualGearBridge-Setup-x64.exe`** from the [latest release](https://github.com/krs0/virtual-gear-bridge/releases/latest).
2. Run it. The installer isn't signed, so Windows may say "Windows protected your PC".
   Choose **More info**, then **Run anyway**.
3. Choose the apps you ride in. You can change this later in **Settings**, the cog wheel in the app.
4. Open **Virtual Gear Bridge** from the Start menu.

### Option 2: from Git

For those who want to run or change the code. Needs [Python](https://www.python.org/downloads/)
3.11 or newer and [Git](https://git-scm.com/downloads).

```powershell
git clone https://github.com/krs0/virtual-gear-bridge.git
cd virtual-gear-bridge
python -m pip install -e .
python -m virtual_gear_bridge
```

You can also [build the installer yourself](docs/development.md#build-the-installer).

## Ride

1. **Plug in the KICKR.** Close other apps that use it, also on your phone.
2. **Start this app**, choose Rouvy or Zwift at the top if you use both, and wait until KICKR turns green.
3. **Start Rouvy or Zwift**, always after this app.
4. **Wake the Clicks:** press a button on each.

The app then shows the gear you feel, and your power, cadence and hill:

<img src="docs/app.png" width="300" alt="The app in a Zwift ride: chain on 39x14, virtual gear 4.54, 340 W, 71 rpm, 0.9% hill">

### First time only

- **Windows Firewall** may ask about Virtual Gear Bridge. Click **Allow**.
- **In the app**, click the front ring and rear cog numbers on the gear picture and enter the teeth your chain sits on. This doesn't shift: it tells the app what your bike has, so the virtual gears feel right.
- **In Rouvy or Zwift**, choose the devices below.

#### In Rouvy

| Rouvy slot | Choose |
| --- | --- |
| Smart trainer | `KICKR V5 Virtual`, not the KICKR itself |
| Power, Cadence | `KICKR V5 Virtual`, or your bike's own sensors |
| Remote control | Zwift Click V2 |

Don't choose the real KICKR here: the app is already using it, and its power and cadence come
through `KICKR V5 Virtual`.

Then, on the smart trainer, turn on **Virtual Shifting** (it needs a paired Click) and open
**Customize** next to it:

| Setting | Choose |
| --- | --- |
| Shifting style | **Sequential:** one button for harder, one for easier |
| Gear range | **Mixed Terrain (1x24):** has the easiest climbing gear, even easier than Climbing |
| On-screen | On, to see the gear controls while you ride |

#### In Zwift

On the pairing screen, choose:

| Zwift slot | Choose |
| --- | --- |
| Power, Cadence, Controllable | `Wahoo KICKR 0000`, the one with the network icon |
| Controls | Zwift Click V2 |

If Zwift picked the KICKR itself, unpair it: this app can't control it while Zwift holds it.

### Good to know

- **ERG workouts** don't work through this app: it only does gears and hills. Close it and pair the KICKR directly for those.
- **Still grinding in gear 1 on steep hills?** Leave your chain where it is and enter a rear cog a few teeth smaller than your real one (for example 11 instead of 14): the app makes up for it by making every gear easier, including your hardest one.
- **Weight** comes from your Rouvy or Zwift profile. To set it yourself, start the app from a command line with `--weight`, for example `python -m virtual_gear_bridge app --weight 87`.
- **Closing the window** stops the app.
- **Settings** (the cog wheel) turns off a training app you don't use.
- **Help** (the question mark) in the app has more on the settings in Rouvy or Zwift, the Click buttons and versions.

## How it works

The [diagram at the top](#virtual-gear-bridge) shows the whole system. Follow the arrows from
left to right, and back:

1. **You shift.** The Click tells Rouvy or Zwift.
2. **Rouvy or Zwift picks the gear** and sends it, with the hill and your weight, to the virtual trainer in this app.
3. **The app turns the gear into a wheel size.** With a smaller wheel, the KICKR thinks you ride slower, so pedalling gets easier.
4. **Your power goes back** from the KICKR, through the app, to Rouvy or Zwift.

**[Read the full explanation](docs/how-it-works.md)**, with examples, protocols and limits.

## More

- [How it works in detail](docs/how-it-works.md)
- [Options, testing and code](docs/development.md)

Licensed under [MIT](LICENSE).

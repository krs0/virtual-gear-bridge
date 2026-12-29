# How it works in detail

[← Back to the README](../README.md)

![The Click and optional sensors talk to Rouvy or Zwift, Rouvy or Zwift to this app, and this app to the KICKR](how-it-works.svg)

The app stands between your training app, Rouvy or Zwift, and the KICKR. The training app sees
a trainer that supports gears; the KICKR only gets commands it understands.

- [What happens when you shift](#what-happens-when-you-shift)
- [Why send a wheel size?](#why-send-a-wheel-size)
- [From gear to wheel size](#from-gear-to-wheel-size)
- [Using your own sensors](#using-your-own-sensors)
- [Protocols](#protocols)
- [Limits](#limits)

## What happens when you shift

1. **You press + or −.** The Zwift Click talks to Rouvy or Zwift over Bluetooth. This app
   never sees the buttons.
2. **Rouvy or Zwift picks the gear.** It sends the gear ratio, the hill and your weight to
   the trainer this app pretends to be: `KICKR V5 Virtual` in Rouvy, `Wahoo KICKR 0000` in Zwift.
3. **The app turns the gear into a wheel size** and sends it to the KICKR. The chain stays
   where it is.
4. **The KICKR sets the load** for the hill by itself, using that wheel size.
5. **Your power goes back.** The KICKR reports power, cadence and speed, and the app passes
   them to Rouvy or Zwift unchanged.

The training app and this app run on the same computer, so their messages stay inside it. The computer
must still be connected to your network, by cable or Wi-Fi.

## Why send a wheel size?

The KICKR V5 has no "change gear" command, but it does have a wheel size setting, and
changing that has the same effect.

On a hill, the KICKR sets the load from the slope, your weight and your speed. It only sees
how fast its axle turns, so it works the speed out:

```text
speed = axle turns × wheel size
```

With a smaller wheel it thinks you are riding slower. Climbing slower takes less power, so
pedalling gets easier, just like in an easier gear.

**Example:** chain on 39x14, 70 rpm, 5% hill, 87 kg for rider and bike.

| Virtual gear | Wheel sent to the KICKR | Speed the KICKR works out | Power for the climb |
| --- | --- | --- | --- |
| **2.79**, same as 39x14 | 2070 mm | 24 km/h | about 290 W |
| **1.20**, easier | 892 mm | 10 km/h | about 125 W |

These numbers are calculated, and leave out rolling and air resistance.

The KICKR still gets the real hill and your real weight; only the gear is translated.

## From gear to wheel size

```text
wheel = 2070 mm × virtual gear ÷ real gear
```

- **2070 mm** is the distance around a normal road wheel.
- **Virtual gear** is the ratio Rouvy or Zwift sends: wheel turns per pedal turn.
- **Real gear** is the chainring divided by the cog your chain sits on. For 39x14 it is 2.79.

**Example:** chain on 39x14.

| Virtual gear | Wheel sent to the KICKR | On a hill it feels |
| --- | --- | --- |
| **0.75**, the easiest | 557 mm | very light |
| **1.20** | 892 mm | like 34x28 on a road bike |
| **2.79** | 2070 mm | like the real 39x14 |
| **3.67** | 2727 mm | heavy: a gear for fast, flat roads |

> [!IMPORTANT]
> The app needs your real chainring and cog. If they are wrong, every virtual gear is off
> by the same factor.

## Using your own sensors

Power and cadence don't have to come from the KICKR. If your bike has its own Bluetooth power
meter or cadence sensor, choose it for **Power** or **Cadence** in Rouvy.

- It talks to Rouvy directly, not through this app, and needs no translation.
- Don't choose the real KICKR here: the app is already using it, and its power and cadence come
  through `KICKR V5 Virtual`.
- `KICKR V5 Virtual` must stay the **Smart trainer**, or hills and gears won't work.
- The app's window always shows the KICKR's own numbers.

## Protocols

| Link | Carries | Protocol |
| --- | --- | --- |
| Zwift Click → Rouvy or Zwift | button presses | Zwift's own, over Bluetooth |
| Your own sensors → Rouvy or Zwift | power, cadence | standard Bluetooth sensor profiles |
| Rouvy or Zwift → app | gear, hill, weight | Zwift's trainer messages and FTMS, inside DirCon |
| App → Rouvy or Zwift | power, cadence, speed | Zwift's trainer messages and FTMS, inside DirCon |
| App → KICKR | wheel size, hill, weight | Wahoo's own commands, over Bluetooth |
| KICKR → app | power, cadence, speed | FTMS, over Bluetooth |

- **FTMS** (Fitness Machine Service) is the Bluetooth standard for trainers.
- **DirCon** is Wahoo's way of sending Bluetooth trainer messages over a network.

## Limits

- **Same computer:** Rouvy or Zwift must run on the same computer as this app.
- **New network address (Rouvy only):** the trainer's hidden ID follows this computer's IP address. If
  the address changes, remove `KICKR V5 Virtual` in Rouvy and add it again.
- **Fixed resistance:** rolling and wind resistance don't follow Rouvy or Zwift. Only the hill, gear
  and weight are passed on.
- **No ERG workouts:** target watts are ignored. Pair the KICKR directly for those.
- **Closing properly:** closing the window restores the KICKR's normal wheel size. If the app
  was killed instead, start it again, wait until KICKR turns green, and close the window.

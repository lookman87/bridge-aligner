# Bridge Aligner

A small app for aiming Ubiquiti airMAX antennas (LiteBeam 5AC, Lite AP GPS and other airOS 8 radios).
It finds every radio on the network, shows each pole's signal as a percentage and tells you out loud which way to turn the antenna.

## Install with one command (Windows 10/11)

Open PowerShell and paste:

```powershell
irm https://raw.githubusercontent.com/lookman87/bridge-aligner/main/install.ps1 | iex
```

The script installs Python if it's missing, downloads the app, puts a "Bridge Aligner" shortcut on the desktop and opens it in your browser. Run the same command again to update.

Try it without any radios: `python app.py --demo`

## What it does

- Finds Ubiquiti radios on the local network (same discovery protocol as UISP Discovery)
- Logs in to all radios with one username and password. The password is kept in memory only and never written to disk
- Shows each sector with its poles sorted from weakest to strongest: percent, dBm, chain levels, distance, airMAX capacity
- Flags poles whose two chains differ by more than 5 dB, and poles that aren't connected to any sector
- Alignment screen: big signal gauge, both link directions, a right/left/up/down calibration routine, voice prompts and beeps that speed up as the signal improves
- Works from a phone on the same network (the address is shown in the app window)
- Report for all poles, downloadable as CSV

Scale: 0% = -80 dBm, 100% = -45 dBm. Excellent is -55 dBm or better, good down to -65, fair down to -72, weak below that.

## Requirements

Windows 10/11 and Python 3.8+ (installed automatically by the script). No third-party libraries.

## Status

Early version. Tested in demo mode, testing on real hardware is in progress. airFiber 60 support is planned.

Made by DAGTECH Incorporated. MIT License.

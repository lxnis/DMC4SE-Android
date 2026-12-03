# Devil May Cry 4 Special Edition — Android (experimental)

An experimental Android port of **Devil May Cry 4 Special Edition** (PS4, CUSA01708), built on the
Android launcher and runtime of [**gow3_android**](https://github.com/zFitness/gow3_android) by
**zFitness**. All credit for the launcher, the runtime and the Android pipeline goes to that project;
this repository only adds the Devil May Cry 4 SE changes on top of it.

> **No game files are included.** You need your own legally obtained copy of the game, dumped from
> your own console. Do not ask for game files.

## Status: work in progress

The game boots, plays and saves on Android. Known issues:

- Slight screen flicker in some scenes.
- Sound in some cutscenes is quieter than the rest of the game.
- At **540p** and **720p**, some cutscenes are cropped (only the top-left part is shown).
  Use **1080p** for those scenes for now.

Tested on Snapdragon 8 Gen 2 (Adreno 740) with the **Turnip v27.0.0-R3** driver.

## What is here

| Path | What it does |
| --- | --- |
| `scripts/dmc_android_patch.py` | Base changes on gow3_android shared with the DmC port (runtime, launcher). |
| `scripts/dmc4_android_patch.py` | DMC4 SE: imports, Ngs2 host mixer (ATRAC9), GPU fixes, Android settings. |
| `scripts/dmc4_launcher.py` | Builds the DMC4 SE launcher (`com.lxnis.dmc4`) from the gow3_android launcher. |
| `scripts/dmc*_android_apk.sh`, `dmc_android_build.sh` | Build the runtime and the APK on Linux. |
| `scripts/dmc4_assets_release/` | Original, generated launcher art (no game artwork). |

The launcher's optional resolution patches contain a few short byte patterns used to locate code in
the game's executable, as is usual for emulator patch files; no game code or data is included.

## Building

1. Clone gow3_android at the commit listed in `UPSTREAM.txt` into `scripts/dmc_android/`.
2. `cd scripts && bash dmc4_android_apk.sh release` (or `release install` to install over adb).

## License

GPL-2.0-or-later, like gow3_android. See `LICENSE`. Devil May Cry is a trademark of Capcom; this
project is not affiliated with or endorsed by Capcom or Sony.

---

### Bahasa Indonesia

Port eksperimental DMC4 SE untuk Android, berbasis launcher dan runtime
[gow3_android](https://github.com/zFitness/gow3_android) oleh zFitness. Tidak berisi file game;
pakai dump milikmu sendiri. Bug yang diketahui: sedikit flicker, suara beberapa cutscene kecil,
dan beberapa cutscene terpotong di 540p/720p (pakai 1080p untuk sementara).

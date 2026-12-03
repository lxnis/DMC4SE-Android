#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Devil May Cry 4 Special Edition launcher for Android: a copy of dmc_android's launcher
(android-launcher, as dmc_android_patch.py left it) in android-launcher-dmc4, with
  - app id com.lxnis.dmc4 (installs next to DmC and Worms), name "Devil May Cry 4 Special Edition";
  - CUSA01708 accepted as a game folder (v01.00), every DmC / God of War text renamed;
  - the launcher's own layout and settings as zFitness/gow3_android ships them (git HEAD): Home with
    the game card, preset, GPU driver panel, skip-animations and frame-generation cards, the Mods tab,
    the default touch layout, no DmC-only options; Vergil's blue theme (dmc4-android-vergil; the DmC launcher's red mapped to blue) and its
    fixes (restart, Sony pad buttons, folder dialog, games without patches);
  - home screen: "DEVIL MAY CRY 4 / SPECIAL EDITION", player Nero with his portrait as the profile
    picture, Nero as the wallpaper;
  - icon, adaptive icon, wallpaper and profile picture from dmc4_assets/ (made from the game's own
    sce_sys/icon0.png and pic0.png: the APK contains the game's artwork, so it is for your own use).
The DmC launcher is not touched. Every run copies it again and redoes all of this.
    python3 dmc4_launcher.py /path/to/dmc_android /path/to/dmc4_assets
"""
import re
import shutil
import subprocess
import sys
from pathlib import Path

APP_ID = 'com.lxnis.dmc4'
APP_NAME = 'Devil May Cry 4 Special Edition'
SHORT = 'Devil May Cry 4'
FILE_TAG = 'DMC4SE'
SERIAL = 'CUSA01708'
SKIP = shutil.ignore_patterns('build', '.gradle', '.kotlin', '.cxx', 'local.properties')
PATCH_XML = f'''<?xml version='1.0' encoding='utf-8'?>
<Patch>
    <TitleID>
        <ID>{SERIAL}</ID>
    </TitleID>
    <!-- dmc4-android: Devil May Cry 4 Special Edition. dmc4-android-reso: 720p/540p patch the
         immediates of the back-buffer size choice in the eboot's device setup (all four branches). -->
    <Metadata Title="Devil May Cry 4 Special Edition" Name="Resolution Patch - 720p" Note="Sets the back-buffer size the engine picks at device setup (1920x1080, 1600x900 or 1280x720 by video mode) and the device's 1920x1080 screen size (dmc4-android-reso2: the movie and other full-screen passes) to 1280x720. Experimental; the whole frame, UI included, renders at 1280x720 and is scaled to the screen." Author="dmc4-android-reso" PatchVer="1.0" AppVer="01.00" AppElf="eboot.bin" isEnabled="false" Validation="dmc4-device-resolution">
        <PatchList>
            <Line Type="bytes" Address="0xa17f22" Value="00050000" Pattern="41 c7 45 2c 0b 00 00 00 41 8b 45 24 66 a9 06 04 74 65 a8 04 74 18 41 c7 85 b8 00 00 00 80 07 00 00 41 c7 85 bc 00 00 00 38 04 00 00 eb 3e f6 c4 04 74 18 41 c7 85 b8 00 00 00 40 06 00 00 41 c7 85 bc 00 00 00 84 03 00 00 eb 21 a8 02 74 0c 48 b8 00 05 00 00 d0 02 00 00 eb 0a 48 b8 80 07 00 00 38 04 00 00 49 89 85 b8 00 00 00" At="0x1d" />
            <Line Type="bytes" Address="0xa17f2d" Value="d0020000" Pattern="41 c7 45 2c 0b 00 00 00 41 8b 45 24 66 a9 06 04 74 65 a8 04 74 18 41 c7 85 b8 00 00 00 80 07 00 00 41 c7 85 bc 00 00 00 38 04 00 00 eb 3e f6 c4 04 74 18 41 c7 85 b8 00 00 00 40 06 00 00 41 c7 85 bc 00 00 00 84 03 00 00 eb 21 a8 02 74 0c 48 b8 00 05 00 00 d0 02 00 00 eb 0a 48 b8 80 07 00 00 38 04 00 00 49 89 85 b8 00 00 00" At="0x28" />
            <Line Type="bytes" Address="0xa17f3f" Value="00050000" Pattern="41 c7 45 2c 0b 00 00 00 41 8b 45 24 66 a9 06 04 74 65 a8 04 74 18 41 c7 85 b8 00 00 00 80 07 00 00 41 c7 85 bc 00 00 00 38 04 00 00 eb 3e f6 c4 04 74 18 41 c7 85 b8 00 00 00 40 06 00 00 41 c7 85 bc 00 00 00 84 03 00 00 eb 21 a8 02 74 0c 48 b8 00 05 00 00 d0 02 00 00 eb 0a 48 b8 80 07 00 00 38 04 00 00 49 89 85 b8 00 00 00" At="0x3a" />
            <Line Type="bytes" Address="0xa17f4a" Value="d0020000" Pattern="41 c7 45 2c 0b 00 00 00 41 8b 45 24 66 a9 06 04 74 65 a8 04 74 18 41 c7 85 b8 00 00 00 80 07 00 00 41 c7 85 bc 00 00 00 38 04 00 00 eb 3e f6 c4 04 74 18 41 c7 85 b8 00 00 00 40 06 00 00 41 c7 85 bc 00 00 00 84 03 00 00 eb 21 a8 02 74 0c 48 b8 00 05 00 00 d0 02 00 00 eb 0a 48 b8 80 07 00 00 38 04 00 00 49 89 85 b8 00 00 00" At="0x45" />
            <Line Type="bytes" Address="0xa17f56" Value="00050000d0020000" Pattern="41 c7 45 2c 0b 00 00 00 41 8b 45 24 66 a9 06 04 74 65 a8 04 74 18 41 c7 85 b8 00 00 00 80 07 00 00 41 c7 85 bc 00 00 00 38 04 00 00 eb 3e f6 c4 04 74 18 41 c7 85 b8 00 00 00 40 06 00 00 41 c7 85 bc 00 00 00 84 03 00 00 eb 21 a8 02 74 0c 48 b8 00 05 00 00 d0 02 00 00 eb 0a 48 b8 80 07 00 00 38 04 00 00 49 89 85 b8 00 00 00" At="0x51" />
            <Line Type="bytes" Address="0xa17f62" Value="00050000d0020000" Pattern="41 c7 45 2c 0b 00 00 00 41 8b 45 24 66 a9 06 04 74 65 a8 04 74 18 41 c7 85 b8 00 00 00 80 07 00 00 41 c7 85 bc 00 00 00 38 04 00 00 eb 3e f6 c4 04 74 18 41 c7 85 b8 00 00 00 40 06 00 00 41 c7 85 bc 00 00 00 84 03 00 00 eb 21 a8 02 74 0c 48 b8 00 05 00 00 d0 02 00 00 eb 0a 48 b8 80 07 00 00 38 04 00 00 49 89 85 b8 00 00 00" At="0x5d" />
            <Line Type="bytes" Address="0xa18c5d" Value="00050000" Pattern="c7 43 48 00 00 00 00 c7 83 c0 00 00 00 80 07 00 00 c7 83 c4 00 00 00 38 04 00 00 c7 83 f4 00 00 00 00 00 00 00" At="0xd" />
            <Line Type="bytes" Address="0xa18c67" Value="d0020000" Pattern="c7 43 48 00 00 00 00 c7 83 c0 00 00 00 80 07 00 00 c7 83 c4 00 00 00 38 04 00 00 c7 83 f4 00 00 00 00 00 00 00" At="0x17" />
            <Line Type="bytes" Address="0xa18cd1" Value="00050000" Pattern="44 89 73 24 c7 83 90 78 0c 01 00 00 70 42 c7 83 b8 00 00 00 80 07 00 00 c7 83 bc 00 00 00 38 04 00 00 c7 83 8c 78 0c 01 00 00 00 00" At="0x14" />
            <Line Type="bytes" Address="0xa18cdb" Value="d0020000" Pattern="44 89 73 24 c7 83 90 78 0c 01 00 00 70 42 c7 83 b8 00 00 00 80 07 00 00 c7 83 bc 00 00 00 38 04 00 00 c7 83 8c 78 0c 01 00 00 00 00" At="0x1e" />
        </PatchList>
    </Metadata>
    <Metadata Title="Devil May Cry 4 Special Edition" Name="Resolution Patch - 540p" Note="Sets the back-buffer size the engine picks at device setup (1920x1080, 1600x900 or 1280x720 by video mode) and the device's 1920x1080 screen size (dmc4-android-reso2: the movie and other full-screen passes) to 960x540. Experimental; the whole frame, UI included, renders at 960x540 and is scaled to the screen." Author="dmc4-android-reso" PatchVer="1.0" AppVer="01.00" AppElf="eboot.bin" isEnabled="false" Validation="dmc4-device-resolution">
        <PatchList>
            <Line Type="bytes" Address="0xa17f22" Value="c0030000" Pattern="41 c7 45 2c 0b 00 00 00 41 8b 45 24 66 a9 06 04 74 65 a8 04 74 18 41 c7 85 b8 00 00 00 80 07 00 00 41 c7 85 bc 00 00 00 38 04 00 00 eb 3e f6 c4 04 74 18 41 c7 85 b8 00 00 00 40 06 00 00 41 c7 85 bc 00 00 00 84 03 00 00 eb 21 a8 02 74 0c 48 b8 00 05 00 00 d0 02 00 00 eb 0a 48 b8 80 07 00 00 38 04 00 00 49 89 85 b8 00 00 00" At="0x1d" />
            <Line Type="bytes" Address="0xa17f2d" Value="1c020000" Pattern="41 c7 45 2c 0b 00 00 00 41 8b 45 24 66 a9 06 04 74 65 a8 04 74 18 41 c7 85 b8 00 00 00 80 07 00 00 41 c7 85 bc 00 00 00 38 04 00 00 eb 3e f6 c4 04 74 18 41 c7 85 b8 00 00 00 40 06 00 00 41 c7 85 bc 00 00 00 84 03 00 00 eb 21 a8 02 74 0c 48 b8 00 05 00 00 d0 02 00 00 eb 0a 48 b8 80 07 00 00 38 04 00 00 49 89 85 b8 00 00 00" At="0x28" />
            <Line Type="bytes" Address="0xa17f3f" Value="c0030000" Pattern="41 c7 45 2c 0b 00 00 00 41 8b 45 24 66 a9 06 04 74 65 a8 04 74 18 41 c7 85 b8 00 00 00 80 07 00 00 41 c7 85 bc 00 00 00 38 04 00 00 eb 3e f6 c4 04 74 18 41 c7 85 b8 00 00 00 40 06 00 00 41 c7 85 bc 00 00 00 84 03 00 00 eb 21 a8 02 74 0c 48 b8 00 05 00 00 d0 02 00 00 eb 0a 48 b8 80 07 00 00 38 04 00 00 49 89 85 b8 00 00 00" At="0x3a" />
            <Line Type="bytes" Address="0xa17f4a" Value="1c020000" Pattern="41 c7 45 2c 0b 00 00 00 41 8b 45 24 66 a9 06 04 74 65 a8 04 74 18 41 c7 85 b8 00 00 00 80 07 00 00 41 c7 85 bc 00 00 00 38 04 00 00 eb 3e f6 c4 04 74 18 41 c7 85 b8 00 00 00 40 06 00 00 41 c7 85 bc 00 00 00 84 03 00 00 eb 21 a8 02 74 0c 48 b8 00 05 00 00 d0 02 00 00 eb 0a 48 b8 80 07 00 00 38 04 00 00 49 89 85 b8 00 00 00" At="0x45" />
            <Line Type="bytes" Address="0xa17f56" Value="c00300001c020000" Pattern="41 c7 45 2c 0b 00 00 00 41 8b 45 24 66 a9 06 04 74 65 a8 04 74 18 41 c7 85 b8 00 00 00 80 07 00 00 41 c7 85 bc 00 00 00 38 04 00 00 eb 3e f6 c4 04 74 18 41 c7 85 b8 00 00 00 40 06 00 00 41 c7 85 bc 00 00 00 84 03 00 00 eb 21 a8 02 74 0c 48 b8 00 05 00 00 d0 02 00 00 eb 0a 48 b8 80 07 00 00 38 04 00 00 49 89 85 b8 00 00 00" At="0x51" />
            <Line Type="bytes" Address="0xa17f62" Value="c00300001c020000" Pattern="41 c7 45 2c 0b 00 00 00 41 8b 45 24 66 a9 06 04 74 65 a8 04 74 18 41 c7 85 b8 00 00 00 80 07 00 00 41 c7 85 bc 00 00 00 38 04 00 00 eb 3e f6 c4 04 74 18 41 c7 85 b8 00 00 00 40 06 00 00 41 c7 85 bc 00 00 00 84 03 00 00 eb 21 a8 02 74 0c 48 b8 00 05 00 00 d0 02 00 00 eb 0a 48 b8 80 07 00 00 38 04 00 00 49 89 85 b8 00 00 00" At="0x5d" />
            <Line Type="bytes" Address="0xa18c5d" Value="c0030000" Pattern="c7 43 48 00 00 00 00 c7 83 c0 00 00 00 80 07 00 00 c7 83 c4 00 00 00 38 04 00 00 c7 83 f4 00 00 00 00 00 00 00" At="0xd" />
            <Line Type="bytes" Address="0xa18c67" Value="1c020000" Pattern="c7 43 48 00 00 00 00 c7 83 c0 00 00 00 80 07 00 00 c7 83 c4 00 00 00 38 04 00 00 c7 83 f4 00 00 00 00 00 00 00" At="0x17" />
            <Line Type="bytes" Address="0xa18cd1" Value="c0030000" Pattern="44 89 73 24 c7 83 90 78 0c 01 00 00 70 42 c7 83 b8 00 00 00 80 07 00 00 c7 83 bc 00 00 00 38 04 00 00 c7 83 8c 78 0c 01 00 00 00 00" At="0x14" />
            <Line Type="bytes" Address="0xa18cdb" Value="1c020000" Pattern="44 89 73 24 c7 83 90 78 0c 01 00 00 70 42 c7 83 b8 00 00 00 80 07 00 00 c7 83 bc 00 00 00 38 04 00 00 c7 83 8c 78 0c 01 00 00 00 00" At="0x1e" />
        </PatchList>
    </Metadata>
</Patch>
'''
ADAPTIVE = '''<?xml version="1.0" encoding="utf-8"?>
<!-- dmc4-android: the game's icon over a blurred copy of itself (dmc4_assets) -->
<adaptive-icon xmlns:android="http://schemas.android.com/apk/res/android">
    <background android:drawable="@drawable/ic_dmc4_background" />
    <foreground android:drawable="@drawable/ic_dmc4_foreground" />
</adaptive-icon>
'''
AVATAR_OLD = re.compile(r'            Text\("[A-Z]", color = LauncherColors\.textPrimary, fontSize = 16\.sp, fontWeight = FontWeight\.Bold\)\n')
# gow3_android's own files (git HEAD) for the launcher layout and settings the DmC patch changed.
RESTORE = ['feature/home/HomeScreen.kt', 'ui/LauncherScreen.kt', 'ui/components/LauncherComponents.kt',
           'feature/firstrun/FirstRunScreen.kt', 'data/model/LaunchParams.kt', 'game/TouchControllerOverlay.java']
# GoW3's gold and parchment -> the DmC launcher's red and black (same map as dmc_android_patch.py).
THEME_HEX = {'c6ad76': 'e0463c', 'b8172b': 'a8141a', '8c0d1a': '7a0c10', 'e8dfc9': 'f1eeea', '8e9097': '8f8d96',
             '29120f': '1c0a0b', '0d0a07': '09080a', '12100d': '121116', '171411': '17161b'}
# dmc4-android-vergil: Vergil's blue over the whole launcher (after the red map above): every
# colour literal (0xAARRGGBB, #RRGGBB, #AARRGGBB) in the copied launcher's code and resources.
VERGIL_HEX = {'e0463c': '4fb3e8', 'c6ad76': '4fb3e8', 'e8b34c': '4fb3e8', 'a8141a': '1f5fa8', '6e0e1a': '12355f',
              '7a0c10': '143e73', 'e38288': '8cc8ee', 'f1eeea': 'eaf2f8', '8f8d96': '8a96a6', '8e9097': '8a96a6',
              'bdb2a8': 'a8b4c2', '8a8078': '7a8696', '1c0a0b': '0a1524', '29120f': '0a1524', '14100e': '0b1018',
              '09080a': '06080c', '0d0a07': '06080c', '121116': '0f131a', '12100d': '0f131a', '17161b': '151a23',
              '171411': '151a23'}
VERGIL_RE = re.compile(r'(0x[0-9A-Fa-f]{2}|#[0-9A-Fa-f]{2}(?=[0-9A-Fa-f]{6}\b)|#)([0-9A-Fa-f]{6})\b')


def vergil(text):
    def sub(m):
        new = VERGIL_HEX.get(m.group(2).lower())
        if not new:
            return m.group(0)
        return m.group(1) + (new.upper() if m.group(2).isupper() else new)
    return VERGIL_RE.sub(sub, text)


AVATAR_NEW = ('            Image( // dmc4-android: Nero\n'
              '                painter = painterResource(R.drawable.ic_profile_dmc4),\n'
              '                contentDescription = null,\n'
              '                contentScale = ContentScale.Crop,\n'
              '                modifier = Modifier.fillMaxSize().clip(RoundedCornerShape(20.dp)),\n'
              '            )\n')
AVATAR_IMPORTS = ['import androidx.compose.foundation.Image', 'import androidx.compose.ui.res.painterResource',
                  'import androidx.compose.ui.layout.ContentScale']


def edit(path, fn):
    raw = path.read_bytes()
    text = raw.decode('utf-8')
    crlf = '\r\n' in text
    new = fn(text.replace('\r\n', '\n'))
    if crlf:
        new = new.replace('\n', '\r\n')
    if new.encode('utf-8') != raw:
        path.write_bytes(new.encode('utf-8'))


def once(text, old, new, what):
    if text.count(old) != 1:
        sys.exit(f'STOP: {what}: found {text.count(old)}x (expected 1). Launcher changed? Run dmc_android_patch.py first.')
    return text.replace(old, new)


def rename(text, serial=False):
    """Every visible DmC / God of War name -> Devil May Cry 4 Special Edition. The code keeps
    CUSA01022 (DmC-only behaviour is keyed on it); texts name CUSA01708 as the example folder."""
    for old in ('DmC Devil May Cry: Definitive Edition', 'DmC Definitive Edition', 'God of War III Remastered',
                'God of War III', '战神 III'):
        text = text.replace(old, APP_NAME if 'Definitive' in old or 'Remastered' in old else SHORT)
    text = text.replace('"DmC-', f'"{FILE_TAG}-')   # file and thread names: no spaces
    text = text.replace('DmC', SHORT)
    return text.replace('CUSA01022', SERIAL) if serial else text.replace('e.g. CUSA01022', f'e.g. {SERIAL}')


def strings(zh):
    def fn(text):
        text, n = re.subn(r'<string name="app_name">[^<]*</string>(<!--[^>]*-->)?',
                          f'<string name="app_name">{APP_NAME}</string><!-- dmc4-android -->', text)
        if n != 1:
            sys.exit('STOP: app_name not found once in strings.xml')
        text = re.sub(r'<string name="title_god_of_war_iii">[^<]*</string>',
                      '<string name="title_god_of_war_iii">DEVIL MAY CRY 4</string>', text)
        text = re.sub(r'<string name="title_remastered">[^<]*</string>',
                      '<string name="title_remastered">' + ('特别版' if zh else 'SPECIAL EDITION') + '</string>', text)
        text = re.sub(r'<string name="param_option_native">[^<]*</string>',  # the game's own size
                      '<string name="param_option_native">1080p</string>', text)
        text = re.sub(r'<string name="user_zone_default_name">[^<]*</string>',
                      '<string name="user_zone_default_name">Nero</string>', text)
        return rename(text, serial=True)
    return fn


def main():
    repo, assets = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
    src, dst = repo / 'android-launcher', repo / 'android-launcher-dmc4'
    if 'com.lxnis.dmc' not in (src / 'app/build.gradle.kts').read_text(encoding='utf-8'):
        sys.exit('STOP: android-launcher is not the DmC launcher (run dmc_android_patch.py first)')
    needed = ['bg_wallpaper.jpeg', 'icon.webp', 'ic_dmc4_background.webp', 'ic_dmc4_foreground.webp',
              'ic_profile_dmc4.webp'] + \
             [f'ic_launcher{r}-{d}.webp' for r in ('', '_round') for d in ('mdpi', 'hdpi', 'xhdpi', 'xxhdpi', 'xxxhdpi')]
    missing = [n for n in needed if not (assets / n).is_file()]
    if missing:
        sys.exit(f'STOP: missing in {assets}: {", ".join(missing)}')

    # Fresh copy of the sources (Gradle caches in android-launcher-dmc4 are kept).
    shutil.copytree(src, dst, ignore=SKIP, dirs_exist_ok=True)
    keep = {'build', '.gradle', '.kotlin', '.cxx', 'local.properties'}
    for path in sorted(dst.rglob('*'), reverse=True):
        rel = path.relative_to(dst)
        if keep & set(rel.parts) or 'dmc4' in path.name:
            continue
        if not (src / rel).exists():
            shutil.rmtree(path) if path.is_dir() else path.unlink()

    app = dst / 'app'
    main_ = app / 'src/main'
    java = main_ / 'java/com/gow3/android'
    edit(app / 'build.gradle.kts', lambda t: re.sub(r'versionName = "[^"]*"', 'versionName = "1.0-dmc4se"',
         once(t, 'applicationId = "com.lxnis.dmc"', f'applicationId = "{APP_ID}"', 'applicationId')))
    edit(main_ / 'res/values/strings.xml', strings(False))
    edit(main_ / 'res/values-zh-rCN/strings.xml', strings(True))
    edit(app / 'src/debug/res/values/strings.xml', strings(False))
    edit(java / 'game/GameActivity.java', lambda t: once(t,
         '"CUSA01022"}; // dmc-android', f'"CUSA01022","{SERIAL}"}}; // dmc-android dmc4-android', 'GameActivity serials'))
    edit(java / 'data/session/GameFolderManager.kt', lambda t: once(t,
         '"CUSA01022") // dmc-android', f'"CUSA01022", "{SERIAL}") // dmc-android dmc4-android', 'folder serials'))
    edit(java / 'data/PatchCatalog.kt', lambda t: once(t,
         '            "CUSA01022" to setOf("01.00", "01.03"),',
         f'            "{SERIAL}" to setOf("01.00"), // dmc4-android: Devil May Cry 4 Special Edition (no patches)\n'
         '            "CUSA01022" to setOf("01.00", "01.03"),',
         'catalog versions'))
    catalog = repo / f'patches/God_of_War_III_Remastered_{SERIAL}.xml'
    if not catalog.is_file() or catalog.read_text(encoding='utf-8') != PATCH_XML:
        catalog.write_text(PATCH_XML, encoding='utf-8')
    # The shared runtime payload (out/bionic) carries DmC's app id in its manifest: accept it here.
    edit(java / 'game/RuntimeInstaller.java', lambda t: once(t,
         '!text.contains("\\"application_id\\": \\"" + manifestId + "\\"") ||',
         '!(text.contains("\\"application_id\\": \\"" + manifestId + "\\"") || // dmc4-android: or the shared\n'
         '                  text.contains("\\"application_id\\": \\"com.lxnis.dmc\\"")) ||   // DmC payload',
         'runtime manifest identity'))

    # Layout and settings back to gow3_android's (git HEAD), in the red theme.
    pattern = re.compile('|'.join(THEME_HEX), re.IGNORECASE)
    for rel in RESTORE:
        source = subprocess.run(['git', '-C', str(repo), 'show', f'HEAD:android-launcher/app/src/main/java/com/gow3/android/{rel}'],
                                capture_output=True, text=True)
        if source.returncode != 0:
            sys.exit(f'STOP: git show HEAD:{rel} failed: {source.stderr.strip()}')
        text = pattern.sub(lambda m: THEME_HEX[m.group(0).lower()] if m.group(0).islower()
                           else THEME_HEX[m.group(0).lower()].upper(), source.stdout)
        (java / rel).write_text(text, encoding='utf-8')

    # Profile picture: Nero's portrait instead of the initial.
    def avatar(t):
        if len(AVATAR_OLD.findall(t)) != 1:
            sys.exit('STOP: profile initial (HomeScreen.kt) not found once')
        t = AVATAR_OLD.sub(lambda m: AVATAR_NEW, t)
        missing_imports = [i for i in AVATAR_IMPORTS if i + '\n' not in t]
        first = t.index('\nimport ') + 1
        return t[:first] + ''.join(i + '\n' for i in missing_imports) + t[first:]
    edit(java / 'feature/home/HomeScreen.kt', avatar)

    # Every visible name in the launcher's code (dialogs, status lines, export file names).
    renamed = 0
    for path in list((main_ / 'java').rglob('*.kt')) + list((main_ / 'java').rglob('*.java')):
        before = path.read_bytes()
        edit(path, rename)
        renamed += path.read_bytes() != before

    # Images.
    res = main_ / 'res'
    (res / 'drawable-nodpi').mkdir(exist_ok=True)
    copies = [('bg_wallpaper.jpeg', 'drawable/bg_wallpaper.jpeg'), ('icon.webp', 'drawable/icon.webp'),
              ('ic_profile_dmc4.webp', 'drawable-nodpi/ic_profile_dmc4.webp'),
              ('ic_dmc4_background.webp', 'drawable-nodpi/ic_dmc4_background.webp'),
              ('ic_dmc4_foreground.webp', 'drawable-nodpi/ic_dmc4_foreground.webp')]
    for d in ('mdpi', 'hdpi', 'xhdpi', 'xxhdpi', 'xxxhdpi'):
        copies += [(f'ic_launcher-{d}.webp', f'mipmap-{d}/ic_launcher.webp'),
                   (f'ic_launcher_round-{d}.webp', f'mipmap-{d}/ic_launcher_round.webp')]
    for name, target in copies:
        shutil.copyfile(assets / name, res / target)
    for name in ('ic_launcher.xml', 'ic_launcher_round.xml'):
        (res / 'mipmap-anydpi' / name).write_text(ADAPTIVE, encoding='utf-8')

    # Vergil's blue theme over every colour in the launcher.
    themed = 0
    for path in [p for p in main_.rglob('*') if p.is_file() and p.suffix in ('.xml', '.kt', '.java')]:
        text = path.read_text(encoding='utf-8')
        new = vergil(text)
        if new != text:
            path.write_text(new, encoding='utf-8')
            themed += 1
    print(f'DMC4 launcher: Vergil blue theme in {themed} files')

    left = [str(p.relative_to(dst)) for p in main_.rglob('*') if p.is_file() and p.suffix in ('.xml', '.kt', '.java')
            and re.search(r'DmC|God of War|战神', p.read_text(encoding='utf-8', errors='replace'))]
    print(f'DMC4 launcher: {dst} (app id {APP_ID}, "{APP_NAME}", gow3_android layout, {renamed} code files renamed, '
          f'{len(copies)} images)')
    if left:
        print('  still mentioning DmC/God of War: ' + ', '.join(left))


if __name__ == '__main__':
    main()

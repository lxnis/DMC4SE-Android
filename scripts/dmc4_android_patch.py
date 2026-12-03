#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Devil May Cry 4 Special Edition (CUSA01708 v01.00) for the dmc_android runtime (desktop and Android).

Idempotent, marker `dmc4-android`. Run from the dmc_android folder, after dmc_android_patch.py and
wa_android_patch.py:
    python3 ../dmc4_android_patch.py

  1. src/runtime_dmc4.c (new, rewritten every time): the 117 imports the runtime lacks for DMC4SE
     (VoiceQoS, Matching2, TUS, WordFilter, Score, SNS/Facebook, Party, live streaming, video
     recording, Remote Play, screenshots, dialogs, DLC mount, trophy icons, 3 Ngs2 calls, ...):
     network services "signed out", system extras success, dialogs finished, no DLC.
  2. src/runtime.c: runtime_dmc4_resolve, asked after DmC's and Worms' exports.
  3. src/import_names.inc: 3 NIDs whose functions the runtime already has.
  4. gpu/shadps4 shader recompiler (marker `dmc4-android-legacy`, `dmc4-android-nanguard`):
     V_MAC_LEGACY_F32 / V_MAD_LEGACY_F32 with GCN's legacy rule (0 * anything = 0, also for Inf/NaN;
     they were translated as plain IEEE mac/mad, so 0 * Inf became NaN), and GOW3_NAN_GUARD=1 (writes
     0 for NaN colour outputs; 2 also clamps to +-65504) against the full-screen flash when Nero
     shoots. Delete the GPU shader cache after changing either (dmc4_android_run.sh does it).
  5. src/runtime_ngs2.c (new, rewritten every time; marker `dmc4-android-ngs2` in runtime.c): libSceNgs2
     as a host mixer with ATRAC9 (LibAtrac9) and PCM sampler voices, routed through submixer and
     mastering voices into the render buffers. Asked before DmC's silent Ngs2, only with GOW3_NGS2=1.
  6. tools/android/device/run-bionic.sh (marker `dmc4-android-bionic`): DMC4's Android settings,
     the same as dmc4_android_run.sh (Vulkan recording on the calling thread, no draw pipe, no object
     motion, the Ngs2 mixer, the bisected GPU mask); gow3data/dmc4.env (KEY=value lines) overrides.
  7. gpu/shim/gow3_guest_call.h + AvPlayer (marker `dmc4-android-guestcall`): the game's AvPlayer
     callbacks (movie events, memory and file replacements) are called through guest_cpu_call. They
     were called as host functions, which only works on x86-64: on Android FEX the first movie event
     jumped into x86 code as ARM code (SIGILL, "Game stopped 132").
  8. gpu/shim/core/libraries/kernel/threads.h (marker `dmc4-android-detach`): an AvPlayer thread that
     stops itself while another thread joins it got EINVAL from pthread_detach (Bionic), and the
     retried detach threw out of the catch: std::terminate, "Game stopped 134". The handle is now
     let go of instead.
  9. vk_swapchain_ahb.cpp (marker `dmc4-android-ahbswap`): the frame buffers handed to Android are
     R8G8B8A8 in memory; some Turnip builds map them to B8G8R8A8, so the picture came out with red
     and blue swapped (blue/orange). Such a mapping is replaced by R8G8B8A8; GOW3_AHB_FORMAT=
     auto|rgba|bgra|driver (gow3data/dmc4.env) forces a choice. The mapping is logged once.
 10. vk_presenter.cpp (marker `dmc4-android-swizzle`): the game's display buffer (PS4 A8R8G8B8, a
     B8G8R8A8 view) on an R8G8B8A8 image was read through a format-reinterpreting view; Turnip
     v27 swaps red and blue there (blue/orange picture, UI included). The view now keeps the
     image's own channel order and swaps red and blue in its component mapping: the same result,
     without the reinterpretation. GOW3_PRESENT_SWIZZLE=0 goes back to the old view.
 17. avplayer_source.cpp (marker `dmc4-android-moviefit`) and runtime_audio.c (marker
     `dmc4-android-portgain`): DMC4SE draws its cutscene movies 1:1 in pixels, so at 720p/540p only
     the top-left part of a 1920x1080 movie showed; AvPlayer frames are scaled to DMC4_FIT_SIZE.
     The movies' sound is AvPlayer audio on port 1 (8 ch float, not the 16-bit port of 16):
     GOW3_AUDIO_PORT_GAIN="id=gain,..." (run-bionic: 1=2.0).
 16. runtime_audio.c (marker `dmc4-android-moviegain`): GOW3_AUDIO_S16_GAIN multiplies 16-bit
     stereo ports (the cutscene movies' sound; Ngs2 has its own gains), each port's format and
     gain logged at open. run-bionic sets 2.0 for DMC4SE.
 15. vk_rasterizer.cpp (marker `dmc4-android-fit`): with 720p/540p some passes (the pre-rendered
     cutscenes) still draw with a 1920x1080 viewport into the smaller back buffer, so only their
     top-left part showed. DMC4_FIT_SIZE=WxH (run-bionic: the back-buffer size) scales such
     draws by W/1920, H/1080 into the target, as Worms' WA_RENDER_HEIGHT does upwards.
 14. run-bionic.sh (marker `dmc4-android-mem`): the texture collector's budget for DMC4SE defaults to
     2048 MiB instead of 4096 (Android's low-memory killer closed the game in mission 2 with
     "memavailable critical"); GOW3_GC_BUDGET_MB in dmc4.env still wins.
 13. aliasing.cpp (marker `dmc4-android-onedim-alias`): the own 1D image of (11) starts from guest
     memory, so a 1D lookup texture the GPU wrote through the 2D image read stale (black scene with
     the HUD still drawn). 1D and 2D images at the same address now alias: a write to one is copied
     into the other (height 1) before it is read.
 12. run-bionic.sh (marker `dmc4-android-reso`): with the launcher's 720p/540p "Resolution Patch"
     (dmc4_launcher.py: the back-buffer size in the eboot's device setup) the screen scissor
     follows viewport scissor 0 as in DmC (GOW3_DMC_SCREEN_SCISSOR=1), so 1080p passes are not cut.
 11. texture_cache.cpp (marker `dmc4-android-onedim`): a 1D texture whose memory a 2D image already
     held was given a 1D view of that 2D image (invalid in Vulkan: desktop drivers let it pass,
     Turnip crashed in mission 2). Such a texture now gets its own 1D image (and the reverse).
Not needed for DMC4SE: SSE4a, fibers (none in its eboot). Audio: the game mixes with Ngs2, which the
runtime keeps silent (DmC used Wwise), so the first runs have no sound.
"""
import sys
from pathlib import Path

ROOT = Path(sys.argv[1]) if len(sys.argv) > 1 else Path('.')
RUNTIME_DMC4_C = r'''/* dmc4-android: Devil May Cry 4 Special Edition (CUSA01708 v01.00) imports.
 * SPDX-License-Identifier: GPL-2.0-or-later
 * Generated by dmc4_android_patch.py; edit the script, not this file.
 * Network services always answer "signed out" (this port never contacts official servers), system
 * features the port has no use for (Remote Play, live streaming, video recording, screenshots,
 * Share Play, dialogs) report success or a finished dialog. DMC4_LOG=1 prints the signed-out calls. */
#include "runtime.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static int d4_log_enabled = -1;
static ABI int32_t d4_ok(void) { return 0; }
static ABI int32_t d4_id(void) { return 1; }                 /* context / request / endpoint id */
static ABI int32_t d4_signed_out(void) {
    if (d4_log_enabled < 0) { const char *e = getenv("DMC4_LOG"); d4_log_enabled = e && *e == '1'; }
    if (d4_log_enabled) fputs("dmc4-android: network call -> signed out\n", stderr);
    return (int32_t)0x80550006;                              /* NP_ERROR_SIGNED_OUT */
}
static ABI int32_t d4_finished(void) { return 3; }          /* common dialog status FINISHED */
static ABI int32_t d4_out1_zero(uint32_t *out) { if (out) *out = 0; return 0; }
static ABI int32_t d4_out2_zero(int64_t unused, uint32_t *out) { (void)unused; if (out) *out = 0; return 0; }
static ABI int32_t d4_out2_false(int32_t user, uint8_t *out) { (void)user; if (out) *out = 0; return 0; }
static ABI int32_t d4_lang_mask(int32_t handle, uint64_t *mask) { (void)handle; if (mask) *mask = ~UINT64_C(0); return 0; }
static ABI int32_t d4_space_kb(const void *mount_point, uint64_t *kb) {
    (void)mount_point;
    if (kb) *kb = UINT64_C(1) << 20;                         /* 1 GiB free */
    return 0;
}
static ABI int32_t d4_no_dlc(void) { return (int32_t)0x80D90005; }             /* APP_CONTENT_ERROR_NOT_FOUND */
static ABI int32_t d4_trophy_unsupported(void) { return (int32_t)0x80551622; } /* NP_TROPHY_ERROR_NOT_SUPPORTED */
static ABI int32_t d4_ngs2_bad_waveform(void) { return (int32_t)0x804A0408; }  /* NGS2_ERROR_INVALID_WAVEFORM_DATA */
static ABI int32_t d4_ngs2_voice_state(uint64_t voice, void *state, uint64_t size) {
    (void)voice;
    if (state && size <= 256) memset(state, 0, size);         /* idle voice (Ngs2 is silent here) */
    return 0;
}
static ABI int32_t d4_rtc_invalid(void) { return (int32_t)0x80010602; }        /* RTC_ERROR_INVALID_PARAMETER */
static ABI int32_t d4_http_invalid(void) { return (int32_t)0x804311fe; }       /* HTTP_ERROR_INVALID_VALUE */

static const struct { const char *key; void *fn; } table[] = {
    {"WWiGuh9XfgQ#libSceErrorDialog", d4_finished}, /* sceErrorDialogUpdateStatus */
    {"9+g9iOq+7kg#libSceInvitationDialog", d4_finished}, /* sceInvitationDialogUpdateStatus */
    {"fjV7C8H0Y8k#libSceNpSnsFacebookDialog", d4_finished}, /* sceNpSnsFacebookDialogUpdateStatus */
    {"h1dR-t5ISgg#libSceWebBrowserDialog", d4_finished}, /* sceWebBrowserDialogUpdateStatus */
    {"YuOW3dDAKYc#libSceHttp", d4_http_invalid}, /* sceHttpUriEscape */
    {"OoTjfxl8-wI#libSceNpSns", d4_id}, /* sceNpSnsFacebookCreateRequest */
    {"IEB+vgVoQbw#libSceNpUtility", d4_id}, /* sceNpWordFilterCreateAsyncRequest */
    {"iCq5xW5KQW4#libSceNpUtility", d4_id}, /* sceNpWordFilterCreateRequest */
    {"r9BgI0PfJZg#libSceNpUtility", d4_id}, /* sceNpWordFilterCreateTitleCtx */
    {"lvNClhNHzxI#libSceVoiceQoS", d4_id}, /* sceVoiceQoSCreateLocalEndpoint */
    {"iqQQW2cBmWU#libSceVoiceQoS", d4_id}, /* sceVoiceQoSCreateRemoteEndpoint */
    {"3OMbYZBaa50#libScePlayGo", d4_lang_mask}, /* scePlayGoGetLanguageMask */
    {"3pCNbVM11UA#libSceNgs2", d4_ngs2_bad_waveform}, /* sceNgs2CalcWaveformBlock */
    {"iprCTXPVWMI#libSceNgs2", d4_ngs2_bad_waveform}, /* sceNgs2ParseWaveformFile */
    {"-TOuuAQ-buE#libSceNgs2", d4_ngs2_voice_state}, /* sceNgs2VoiceGetState */
    {"VANhIWcqYak#libSceAppContent", d4_no_dlc}, /* sceAppContentAddcontMount */
    {"3rHWaV-1KC4#libSceAppContent", d4_ok}, /* sceAppContentAddcontUnmount */
    {"I88KChlynSs#libSceErrorDialog", d4_ok}, /* sceErrorDialogInitialize */
    {"M2ZF-ClLhgY#libSceErrorDialog", d4_ok}, /* sceErrorDialogOpen */
    {"9XAxK2PMwk8#libSceErrorDialog", d4_ok}, /* sceErrorDialogTerminate */
    {"dWM80AX39o4#libSceGameLiveStreaming", d4_ok}, /* sceGameLiveStreamingEnableLiveStreaming */
    {"kvYEw2lBndk#libSceGameLiveStreaming", d4_ok}, /* sceGameLiveStreamingInitialize */
    {"-EHnU68gExU#libSceGameLiveStreaming", d4_ok}, /* sceGameLiveStreamingPermitServerSideRecording */
    {"ycodiP2I0xo#libSceGameLiveStreaming", d4_ok}, /* sceGameLiveStreamingSetPresetSocialFeedbackCommands */
    {"x6deXUpQbBo#libSceGameLiveStreaming", d4_ok}, /* sceGameLiveStreamingSetPresetSocialFeedbackCommandsDescription */
    {"9yK6Fk8mKOQ#libSceGameLiveStreaming", d4_ok}, /* sceGameLiveStreamingTerminate */
    {"8XKR6wa64iQ#libSceInvitationDialog", d4_ok}, /* sceInvitationDialogGetResult */
    {"XvA5KS56wcs#libSceInvitationDialog", d4_ok}, /* sceInvitationDialogInitialize */
    {"0zU0G+wiVLA#libSceInvitationDialog", d4_ok}, /* sceInvitationDialogOpen */
    {"B6HVJtDYxEE#libSceInvitationDialog", d4_ok}, /* sceInvitationDialogTerminate */
    {"Gc5k1qcK4fs#libSceMsgDialog", d4_ok}, /* sceMsgDialogProgressBarInc */
    {"gky0+oaNM4k#libSceNetCtl", d4_ok}, /* sceNetCtlInit */
    {"Z4wwCFiBELQ#libSceNetCtl", d4_ok}, /* sceNetCtlTerm */
    {"cE7wIsqXdZ8#libSceNpAuth", d4_ok}, /* sceNpAuthAbortRequest */
    {"uBESzz4CQws#libSceNpMatching2", d4_ok}, /* sceNpMatching2RegisterRoomMessageCallback */
    {"3e4k2mzLkmc#libSceNpParty", d4_ok}, /* sceNpPartyCheckCallback */
    {"lhYCTQmBkds#libSceNpParty", d4_ok}, /* sceNpPartyInitialize */
    {"kA88gbv71ao#libSceNpParty", d4_ok}, /* sceNpPartyRegisterHandler */
    {"oLYkibiHqRA#libSceNpParty", d4_ok}, /* sceNpPartyTerminate */
    {"pTvAKV1iQkE#libSceNpSns", d4_ok}, /* sceNpSnsFacebookDeleteRequest */
    {"AifdcI1aKas#libSceNpSnsFacebookDialog", d4_ok}, /* sceNpSnsFacebookDialogGetResult */
    {"tdQArULbNQk#libSceNpSnsFacebookDialog", d4_ok}, /* sceNpSnsFacebookDialogInitialize */
    {"Hi3onqHSN6M#libSceNpSnsFacebookDialog", d4_ok}, /* sceNpSnsFacebookDialogOpen */
    {"cdqOFyupRS4#libSceNpSnsFacebookDialog", d4_ok}, /* sceNpSnsFacebookDialogTerminate */
    {"2qSZ0DgwTsc#libSceNpWebApi", d4_ok}, /* sceNpWebApiGetErrorCode */
    {"rAOOqDAxBIk#libSceNpUtility", d4_ok}, /* sceNpWordFilterAbortRequest */
    {"PYFS1H70bDs#libSceNpUtility", d4_ok}, /* sceNpWordFilterDeleteRequest */
    {"t0P5z5yuFPA#libSceNpUtility", d4_ok}, /* sceNpWordFilterDeleteTitleCtx */
    {"xQeIryTX7dY#libSceRemoteplay", d4_ok}, /* sceRemoteplayApprove */
    {"k1SwgkMSOM8#libSceRemoteplay", d4_ok}, /* sceRemoteplayInitialize */
    {"mrNh78tBpmg#libSceRemoteplay", d4_ok}, /* sceRemoteplayProhibit */
    {"BOwybKVa3Do#libSceRemoteplay", d4_ok}, /* sceRemoteplayTerminate */
    {"tIYf0W5VTi8#libSceScreenShot", d4_ok}, /* sceScreenShotDisable */
    {"2xxUtuC-RzE#libSceScreenShot", d4_ok}, /* sceScreenShotEnable */
    {"ahHhOf+QNkQ#libSceScreenShot", d4_ok}, /* sceScreenShotSetOverlayImage */
    {"G7KlmIYFIZc#libSceScreenShot", d4_ok}, /* sceScreenShotSetParam */
    {"isruqthpYcw#libSceSharePlay", d4_ok}, /* sceSharePlayInitialize */
    {"UaLjloJinow#libSceSharePlay", d4_ok}, /* sceSharePlayTerminate */
    {"9kPCz7Or+1Y#libSceSystemService", d4_ok}, /* sceSystemServiceReenableMusicPlayer */
    {"KHvkPQJDMLk#libSceVideoRecording", d4_ok}, /* sceVideoRecordingClose */
    {"7QoTYzVuzto#libSceVideoRecording", d4_ok}, /* sceVideoRecordingOpen */
    {"ZvWzS2wTIMc#libSceVideoRecording", d4_ok}, /* sceVideoRecordingQueryMemSize */
    {"Fc8qxlKINYQ#libSceVideoRecording", d4_ok}, /* sceVideoRecordingSetInfo */
    {"tWoe9IlGAhs#libSceVideoRecording", d4_ok}, /* sceVideoRecordingStart */
    {"OOFxrMY+mfI#libSceVideoRecording", d4_ok}, /* sceVideoRecordingStop */
    {"kE0kdvcHTiY#libSceVoiceQoS", d4_ok}, /* sceVoiceQoSDeleteLocalEndpoint */
    {"H4zqFaDhHW4#libSceVoiceQoS", d4_ok}, /* sceVoiceQoSDeleteRemoteEndpoint */
    {"j9Xt85krooc#libSceVoiceQoS", d4_ok}, /* sceVoiceQoSDisconnect */
    {"ATRGkmbolVM#libSceVoiceQoS", d4_ok}, /* sceVoiceQoSEnd */
    {"U8IfNl6-Css#libSceVoiceQoS", d4_ok}, /* sceVoiceQoSInit */
    {"KCGOxg8iX7s#libSceVoiceQoS", d4_ok}, /* sceVoiceQoSSetConnectionAttribute */
    {"F7wS7FbfumQ#libSceVoiceQoS", d4_ok}, /* sceVoiceQoSSetLocalEndpointAttribute */
    {"vCaW0fgVQmc#libSceWebBrowserDialog", d4_ok}, /* sceWebBrowserDialogGetResult */
    {"ocHtyBwHfys#libSceWebBrowserDialog", d4_ok}, /* sceWebBrowserDialogTerminate */
    {"CoPMx369EqM#libSceGameLiveStreaming", d4_out1_zero}, /* sceGameLiveStreamingGetCurrentStatus */
    {"fZJQzFK4Gv4#libSceVideoRecording", d4_out1_zero}, /* sceVideoRecordingGetStatus */
    {"Oad3rvY-NJQ#libSceNpManager", d4_out2_false}, /* sceNpHasSignedUp */
    {"yeQKjHETi40#libSceGameLiveStreaming", d4_out2_zero}, /* sceGameLiveStreamingGetSocialFeedbackMessagesCount */
    {"g3PNjYKWqnQ#libSceRemoteplay", d4_out2_zero}, /* sceRemoteplayGetConnectionStatus */
    {"lUoqwTQu4Go#libSceUserService", d4_out2_zero}, /* sceUserServiceGetUserColor */
    {"NxEI1KByvCI#libSceRtc", d4_rtc_invalid}, /* sceRtcParseDateTime */
    {"99bMGglFW3I#libSceRtc", d4_rtc_invalid}, /* sceRtcParseRFC3339 */
    {"PMx7N4WqNdo#libSceGameLiveStreaming", d4_signed_out}, /* sceGameLiveStreamingGetSocialFeedbackMessages */
    {"26vWrPAWJfM#libSceNpMatching2", d4_signed_out}, /* sceNpMatching2GetRoomDataExternalList */
    {"Jraxifmoet4#libSceNpMatching2", d4_signed_out}, /* sceNpMatching2GetRoomDataInternal */
    {"5lhvOqheFBA#libSceNpMatching2", d4_signed_out}, /* sceNpMatching2GetRoomMemberDataInternal */
    {"qeF-q5KDtAc#libSceNpMatching2", d4_signed_out}, /* sceNpMatching2GetUserInfoList */
    {"opDpl74pi2E#libSceNpMatching2", d4_signed_out}, /* sceNpMatching2SendRoomChatMessage */
    {"Iw2h0Jrrb5U#libSceNpMatching2", d4_signed_out}, /* sceNpMatching2SendRoomMessage */
    {"meEjIdbjAA0#libSceNpMatching2", d4_signed_out}, /* sceNpMatching2SetUserInfo */
    {"DRA3ay-1DFQ#libSceNpParty", d4_signed_out}, /* sceNpPartyGetId */
    {"8kuIzUw6utQ#libSceNpScore", d4_signed_out}, /* sceNpScoreGetFriendsRanking */
    {"7SuMUlN7Q6I#libSceNpScore", d4_signed_out}, /* sceNpScoreGetFriendsRankingAsync */
    {"9mZEgoiEq6Y#libSceNpScore", d4_signed_out}, /* sceNpScoreGetRankingByNpId */
    {"VtyS8XLBqNE#libSceNpSns", d4_signed_out}, /* sceNpSnsFacebookGetAccessToken */
    {"-SUR+UoLS6c#libSceNpTus", d4_signed_out}, /* sceNpTssGetData */
    {"XOzszO4ONWU#libSceNpTus", d4_signed_out}, /* sceNpTusGetData */
    {"GQHCksS7aLs#libSceNpTus", d4_signed_out}, /* sceNpTusGetDataVUser */
    {"F+eQlfcka98#libSceNpTus", d4_signed_out}, /* sceNpTusGetMultiSlotVariable */
    {"uFxVYJEkcmc#libSceNpTus", d4_signed_out}, /* sceNpTusGetMultiSlotVariableVUser */
    {"4NrufkNCkiE#libSceNpTus", d4_signed_out}, /* sceNpTusSetData */
    {"+RhzSuuXwxo#libSceNpTus", d4_signed_out}, /* sceNpTusSetDataVUser */
    {"c6aYoa47YgI#libSceNpTus", d4_signed_out}, /* sceNpTusSetMultiSlotVariable */
    {"1Cz0hTJFyh4#libSceNpTus", d4_signed_out}, /* sceNpTusSetMultiSlotVariableVUser */
    {"1dMndqL-QgE#libSceNpUtility", d4_signed_out}, /* sceNpWordFilterCensorComment */
    {"ur5SShyG0dk#libSceNpUtility", d4_signed_out}, /* sceNpWordFilterPollAsync */
    {"Jj4mkpFO2gE#libSceNpUtility", d4_signed_out}, /* sceNpWordFilterSanitizeComment */
    {"kLU6hhXsa2A#libSceVoiceQoS", d4_signed_out}, /* sceVoiceQoSConnect */
    {"eZu2RP0Ma3w#libSceVoiceQoS", d4_signed_out}, /* sceVoiceQoSGetLocalEndpointAttribute */
    {"PWokFqab5q4#libSceVoiceQoS", d4_signed_out}, /* sceVoiceQoSReadPacket */
    {"SpxLratrO1Q#libSceVoiceQoS", d4_signed_out}, /* sceVoiceQoSWritePacket */
    {"Gl6w5i0JokY#libSceAppContent", d4_space_kb}, /* sceAppContentDownloadDataGetAvailableSpaceKb */
    {"SaKib2Ug0yI#libSceAppContent", d4_space_kb}, /* sceAppContentTemporaryDataGetAvailableSpaceKb */
    {"HLwz1fRIycA#libSceNpTrophy", d4_trophy_unsupported}, /* sceNpTrophyGetGameIcon */
    {"w4uMPmErD4I#libSceNpTrophy", d4_trophy_unsupported}, /* sceNpTrophyGetGroupIcon */
    {"wTUwGfspKic#libSceNpTrophy", d4_trophy_unsupported}, /* sceNpTrophyGetGroupInfo */
    {"eBL+l6HG9xk#libSceNpTrophy", d4_trophy_unsupported}, /* sceNpTrophyGetTrophyIcon */
};

uintptr_t runtime_dmc4_resolve(const char *name) {
    for (size_t i = 0; i < sizeof(table) / sizeof(*table); ++i)
        if (!strcmp(name, table[i].key)) return (uintptr_t)table[i].fn;
    return 0;
}
'''
DECL_OLD = 'uintptr_t runtime_resolve(const char *name, int is_data) {\n'
DECL_NEW = ('/* dmc4-android: DMC4 Special Edition imports (src/runtime_dmc4.c). */\n'
            'uintptr_t runtime_dmc4_resolve(const char *name);\n' + DECL_OLD)
TAIL_OLD = '    return runtime_wa_resolve(name); /* wa-android */\n'
TAIL_NEW = ('    uintptr_t wa = runtime_wa_resolve(name); /* wa-android */\n'
            '    if (wa) return wa;\n'
            '    return runtime_dmc4_resolve(name); /* dmc4-android */\n')
INC_LINES = ['/* dmc4-android: DMC4 Special Edition NIDs for functions the runtime already exports */', '{"uWyW3v98sU4#libkernel","sceKernelCheckReachability"},', '{"PZku4ZrXJqg#libkernel","sceKernelCancelEventFlag"},', '{"CWVW78Qc3fI#libSceMsgDialog","sceMsgDialogGetStatus"},']


RUNTIME_NGS2_C = r'''/* dmc4-android-ngs2: libSceNgs2 as a small host mixer (sampler -> submixer -> mastering).
 * SPDX-License-Identifier: GPL-2.0-or-later
 * Generated by dmc4_android_patch.py; edit the script, not this file.
 *
 * Enabled with GOW3_NGS2=1 (dmc4_android_run.sh sets it); otherwise DmC's silent Ngs2 stays.
 * Sampler voices play ATRAC9 (LibAtrac9, as runtime_ajm.c) and 16-bit / float PCM waveform blocks,
 * resampled by the voice pitch and the waveform's sample rate. Port patches carry the sound to
 * submixer and mastering voices; mastering voices write the render buffers. Effects (envelopes,
 * filters, reverb, compressor, limiter) are not applied: reverb voices output nothing.
 * Structure layouts follow shadPS4's libSceNgs2 headers (GPL-2.0-or-later).
 * DMC4_NGS2_LOG=1 prints racks, the first use of every voice parameter id and waveform parsing. */
#define _GNU_SOURCE /* recursive mutexes */
#include "runtime.h"
#include "guest_cpu.h"
#include "third_party/LibAtrac9/C/src/libatrac9.h"
#include <math.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define NGS2_WAVE_I16LE 0x12u
#define NGS2_WAVE_I16BE 0x13u
#define NGS2_WAVE_F32LE 0x18u
#define NGS2_WAVE_F32BE 0x19u
#define NGS2_WAVE_ATRAC9 0x40u
#define NGS2_RACK_SAMPLER 0x1000u
#define NGS2_RACK_SUBMIXER 0x2000u
#define NGS2_RACK_REVERB 0x2001u
#define NGS2_RACK_MASTERING 0x3000u
#define NGS2_FLAG_INUSE 0x1u
#define NGS2_FLAG_PLAYING 0x2u
#define NGS2_FLAG_PAUSED 0x4u
#define NGS2_INFINITE 0xFFFFFFFFu
#define NGS2_MAX_CH 8
#define NGS2_MAX_PORTS 8
#define NGS2_MAX_MATRICES 8
#define NGS2_MAX_BLOCKS 64
#define NGS2_MAX_GRAIN 4096
#define NGS2_ERR_HANDLE ((int32_t)0x804A0230)
#define NGS2_ERR_WAVEFORM ((int32_t)0x804A0408)
#define NGS2_MAGIC_SYSTEM 0x5359534eu
#define NGS2_MAGIC_RACK 0x4b43524eu
#define NGS2_MAGIC_VOICE 0x4349564eu

typedef struct { uint16_t size; int16_t next; uint32_t id; } ParamHeader;
typedef struct { uint32_t waveform_type, channels, sample_rate, config, frame_offset, frame_margin; } WaveFormat;
typedef struct {
    uint32_t data_offset, data_size, repeats, skip, samples, reserved;
    uint64_t user_data;
} WaveBlock;
typedef struct {
    WaveFormat format;
    uint32_t data_offset, data_size, loop_begin, loop_end, samples;
    uint32_t unit_size, unit_samples, units_per_frame, frame_size, frame_samples, delay_samples;
    uint32_t num_blocks;
    WaveBlock block[4];
} WaveInfo;
typedef struct { void *buffer; uint64_t size; uint32_t waveform_type, channels; } RenderBuffer;
typedef struct {
    uint64_t callback_data, voice;
    uint32_t flag, reserved;
    uint64_t user_data;
    const void *data;
    uint32_t data_size, repeated, attributes, reserved2;
} CallbackInfo;

typedef struct {
    const uint8_t *data;
    uint32_t size, repeats, skip, samples, repeated;
    uint64_t user_data;
} Block;
typedef struct { uint64_t dest; uint32_t input; float volume; int32_t matrix; } Port;
typedef struct Rack Rack;
typedef struct {
    uint32_t magic, index;
    Rack *rack;
    uint32_t flags;
    int setup, stopped, paused;
    uint32_t channels;                 /* output channels of this voice */
    /* sampler */
    WaveFormat format;
    float pitch;
    Block blocks[NGS2_MAX_BLOCKS];
    unsigned head, count;
    const uint8_t *cursor;             /* next byte of the current block */
    uint32_t skip_left, samples_left;  /* current block */
    int block_started;
    void *at9;
    Atrac9CodecInfo at9_info;
    int16_t pcm[256 * NGS2_MAX_CH];
    uint32_t pcm_count, pcm_pos, frames_in_superframe;
    const uint8_t *superframe;         /* current ATRAC9 superframe: in the block or in carry */
    uint32_t sf_off;                   /* next frame's byte in it */
    int sf_active, sf_in_carry;
    uint8_t carry[4096];               /* a superframe split between two stream blocks */
    uint32_t carry_len;
    int data_ended;                    /* the last block ended because its bytes ran out */
    uint32_t stall;                    /* renders spent waiting for stream data */
    float cur[NGS2_MAX_CH], nxt[NGS2_MAX_CH];
    double frac;
    int primed, ended;
    uint64_t decoded, produced, consumed;  /* samples out, samples this block, waveform bytes used */
    const void *waveform;
    uint64_t callback_fn, callback_data;
    uint32_t callback_flags;
    /* mixing */
    Port ports[NGS2_MAX_PORTS];
    float matrix[NGS2_MAX_MATRICES][NGS2_MAX_CH * NGS2_MAX_CH];
    uint32_t matrix_levels[NGS2_MAX_MATRICES];
    uint32_t output_id;
    uint64_t fx_handler, fx_data[3];   /* submixer user effect (the game's own DSP callback) */
    float *input;                      /* submixer / mastering / reverb voices */
} Voice;
typedef struct System System;
struct Rack {
    uint32_t magic, id, num_voices, seq;   /* seq: creation order, for the level log */
    System *system;
    Voice *voices;
    Rack *next;
};
struct System {
    uint32_t magic, sample_rate, grain;
    Rack *racks;
    uint64_t renders;
};

static pthread_mutex_t lock;
static pthread_once_t lock_once = PTHREAD_ONCE_INIT;
static int log_on = -1;
static void lock_init(void) {
    pthread_mutexattr_t a;
    pthread_mutexattr_init(&a);
    pthread_mutexattr_settype(&a, PTHREAD_MUTEX_RECURSIVE);
    pthread_mutex_init(&lock, &a);
}
static void enter(void) { pthread_once(&lock_once, lock_init); pthread_mutex_lock(&lock); }
static void leave(void) { pthread_mutex_unlock(&lock); }
static int verbose(void) {
    if (log_on < 0) { const char *e = getenv("DMC4_NGS2_LOG"); log_on = e && *e >= '1' && *e <= '9' ? *e - '0' : 0; }
    return log_on;
}
/* DMC4_NGS2_LOG=2: every voice event (setup, blocks, play, stop, end); stereo voices only with 2 */
#define TRACE(v, ...) do { if (verbose() >= 2 && (verbose() >= 3 || (v)->format.channels >= 2 || (v)->rack->id != NGS2_RACK_SAMPLER)) { \
    printf("Ngs2 trace: voice %#x:%u ", (v)->rack->id, (v)->index); printf(__VA_ARGS__); putchar('\n'); } } while (0)
static int rack_kind(uint32_t id) {
    switch (id) {
    case NGS2_RACK_SAMPLER: case 0x4001: return 0;
    case NGS2_RACK_SUBMIXER: case 0x4002: return 1;
    case NGS2_RACK_REVERB: return 3;
    case NGS2_RACK_MASTERING: case 0x4003: return 2;
    default: return 1;
    }
}
static Voice *voice_of(uint64_t handle) {
    Voice *v = (Voice *)(uintptr_t)handle;
    return v && v->magic == NGS2_MAGIC_VOICE ? v : NULL;
}

/* ---- waveform parsing (RIFF WAVE: PCM or ATRAC9) ---- */
static int at9_geometry(uint32_t config, Atrac9CodecInfo *info) {
    unsigned char bytes[4];
    memcpy(bytes, &config, 4);
    void *h = Atrac9GetHandle();
    int ok = h && Atrac9InitDecoder(h, bytes) == 0 && Atrac9GetCodecInfo(h, info) == 0;
    if (h) Atrac9ReleaseHandle(h);
    return ok && info->superframeSize > 0 && info->frameSamples > 0 && info->framesInSuperframe > 0;
}
static int32_t parse_riff(const uint8_t *riff, uint64_t size, WaveInfo *info) {
    if (!riff || size < 12 || memcmp(riff, "RIFF", 4) || memcmp(riff + 8, "WAVE", 4)) return NGS2_ERR_WAVEFORM;
    memset(info, 0, sizeof(*info));
    uint16_t tag = 0, channels = 0, block_align = 0, bits = 0;
    uint32_t rate = 0, config = 0, total = 0, delay = 0, loop_start = 0, loop_end = 0, data_off = 0, data_size = 0;
    int have_fmt = 0, have_loop = 0, at9 = 0;
    for (uint64_t p = 12; p + 8 <= size;) {
        uint32_t n;
        memcpy(&n, riff + p + 4, 4);
        const uint8_t *c = riff + p + 8;
        uint64_t avail = size - (p + 8);
        if (!memcmp(riff + p, "fmt ", 4) && n >= 16 && avail >= 16) {
            memcpy(&tag, c, 2); memcpy(&channels, c + 2, 2); memcpy(&rate, c + 4, 4);
            memcpy(&block_align, c + 12, 2); memcpy(&bits, c + 14, 2);
            have_fmt = 1;
            /* WAVE_FORMAT_EXTENSIBLE with the ATRAC9 subformat {47E142D2-36BA-4D8D-88FC-61654F8C836C} */
            static const uint8_t guid[16] = {0xd2,0x42,0xe1,0x47,0xba,0x36,0x8d,0x4d,0x88,0xfc,0x61,0x65,0x4f,0x8c,0x83,0x6c};
            if (tag == 0xFFFE && n >= 48 && avail >= 48 && !memcmp(c + 24, guid, 16)) { at9 = 1; memcpy(&config, c + 44, 4); }
        } else if (!memcmp(riff + p, "fact", 4) && n >= 4 && avail >= 4) {
            memcpy(&total, c, 4);
            if (n >= 8 && avail >= 8) memcpy(&delay, c + 4, 4);
        } else if (!memcmp(riff + p, "smpl", 4) && n >= 60 && avail >= 60) {
            uint32_t loops;
            memcpy(&loops, c + 28, 4);
            if (loops) { memcpy(&loop_start, c + 44, 4); memcpy(&loop_end, c + 48, 4); have_loop = 1; }
        } else if (!memcmp(riff + p, "data", 4)) {
            data_off = (uint32_t)(p + 8); data_size = n;
            break;                         /* the waveform may be only partly in memory after this */
        }
        p += 8 + (uint64_t)n + (n & 1);
    }
    if (!have_fmt || !data_off || !channels || channels > NGS2_MAX_CH || !rate) return NGS2_ERR_WAVEFORM;
    WaveFormat *f = &info->format;
    f->channels = channels; f->sample_rate = rate;
    info->data_offset = data_off; info->data_size = data_size;
    uint32_t unit_samples, unit_size;
    if (at9) {
        Atrac9CodecInfo ai;
        if (!at9_geometry(config, &ai)) return NGS2_ERR_WAVEFORM;
        f->waveform_type = NGS2_WAVE_ATRAC9; f->config = config;
        unit_size = (uint32_t)ai.superframeSize;
        unit_samples = (uint32_t)(ai.frameSamples * ai.framesInSuperframe);
        info->units_per_frame = (uint32_t)ai.framesInSuperframe;
        info->frame_size = unit_size; info->frame_samples = unit_samples;
        if (!total) total = data_size / unit_size * unit_samples;
    } else if (tag == 1 && bits == 16) {
        f->waveform_type = NGS2_WAVE_I16LE; unit_size = block_align ? block_align : 2u * channels; unit_samples = 1;
        total = data_size / unit_size; delay = 0;
        info->units_per_frame = 1; info->frame_size = unit_size; info->frame_samples = 1;
    } else if (tag == 3 && bits == 32) {
        f->waveform_type = NGS2_WAVE_F32LE; unit_size = 4u * channels; unit_samples = 1;
        total = data_size / unit_size; delay = 0;
        info->units_per_frame = 1; info->frame_size = unit_size; info->frame_samples = 1;
    } else {
        return NGS2_ERR_WAVEFORM;
    }
    info->unit_size = unit_size; info->unit_samples = unit_samples;
    info->samples = total; info->delay_samples = delay;
    if (have_loop && loop_end >= loop_start && loop_end < total) {
        info->loop_begin = loop_start; info->loop_end = loop_end;
        info->num_blocks = 2;
        WaveBlock *b0 = &info->block[0], *b1 = &info->block[1];
        b0->data_offset = data_off; b0->data_size = data_size; b0->skip = delay; b0->samples = loop_start;
        uint32_t pos = delay + loop_start, unit = pos / unit_samples;
        b1->data_offset = data_off + unit * unit_size;
        b1->data_size = data_size > unit * unit_size ? data_size - unit * unit_size : 0;
        b1->skip = pos % unit_samples; b1->samples = loop_end - loop_start + 1; b1->repeats = NGS2_INFINITE;
        if (!loop_start) { info->block[0] = *b1; info->num_blocks = 1; }
    } else {
        info->loop_begin = 0; info->loop_end = total ? total - 1 : 0;
        info->num_blocks = 1;
        info->block[0].data_offset = data_off; info->block[0].data_size = data_size;
        info->block[0].skip = delay; info->block[0].samples = total;
    }
    if (verbose())
        printf("Ngs2: waveform %s, %u ch, %u Hz, %u samples (delay %u), loop %u..%u%s, data %u bytes at %u\n",
               at9 ? "ATRAC9" : "PCM", channels, rate, total, delay, info->loop_begin, info->loop_end,
               have_loop ? "" : " (none)", data_size, data_off);
    return 0;
}
static ABI int32_t ngs2_parse_data(const void *data, uint64_t size, WaveInfo *info) {
    if (!info) return NGS2_ERR_WAVEFORM;
    enter(); int32_t r = parse_riff((const uint8_t *)data, size, info); leave();
    if (r && verbose()) printf("Ngs2: ParseWaveformData(%llu bytes) -> not a supported RIFF\n", (unsigned long long)size);
    return r;
}
static ABI int32_t ngs2_parse_file(const char *path, uint64_t offset, WaveInfo *info) {
    if (!path || !info) return NGS2_ERR_WAVEFORM;
    char host[1024];
    if (runtime_file_translate(path, host, sizeof(host))) return NGS2_ERR_WAVEFORM;
    FILE *f = fopen(host, "rb");
    if (!f) { if (verbose()) printf("Ngs2: ParseWaveformFile %s: cannot open\n", path); return NGS2_ERR_WAVEFORM; }
    uint8_t head[65536];
    size_t n = 0;
    if (fseek(f, (long)offset, SEEK_SET) == 0) n = fread(head, 1, sizeof(head), f);
    fclose(f);
    enter(); int32_t r = parse_riff(head, n, info); leave();
    if (verbose()) printf("Ngs2: ParseWaveformFile %s @%llu -> %s\n", path, (unsigned long long)offset, r ? "error" : "ok");
    return r;
}
static ABI int32_t ngs2_calc_block(const WaveFormat *format, uint32_t pos, uint32_t samples, WaveBlock *out) {
    if (!format || !out) return NGS2_ERR_WAVEFORM;
    memset(out, 0, sizeof(*out));
    uint32_t unit_samples = 1, unit_size;
    if (format->waveform_type == NGS2_WAVE_ATRAC9) {
        Atrac9CodecInfo ai;
        if (!at9_geometry(format->config, &ai)) return NGS2_ERR_WAVEFORM;
        unit_samples = (uint32_t)(ai.frameSamples * ai.framesInSuperframe); unit_size = (uint32_t)ai.superframeSize;
    } else {
        unit_size = (format->waveform_type == NGS2_WAVE_F32LE || format->waveform_type == NGS2_WAVE_F32BE ? 4u : 2u) * format->channels;
    }
    uint32_t first = pos / unit_samples, skip = pos % unit_samples;
    uint32_t units = (skip + samples + unit_samples - 1) / unit_samples;
    out->data_offset = first * unit_size; out->data_size = units * unit_size; out->skip = skip; out->samples = samples;
    if (verbose()) printf("Ngs2: CalcWaveformBlock(type %#x, pos %u, %u samples) -> offset %u, size %u, skip %u\n",
                          format->waveform_type, pos, samples, out->data_offset, out->data_size, skip);
    return 0;
}

/* ---- system and racks ---- */
static ABI int32_t ngs2_system_create(const uint8_t *option, const void *allocator, uint64_t *handle) {
    (void)allocator;
    if (!handle) return NGS2_ERR_HANDLE;
    System *s = calloc(1, sizeof(*s));
    if (!s) return NGS2_ERR_HANDLE;
    s->magic = NGS2_MAGIC_SYSTEM; s->sample_rate = 48000; s->grain = 256;
    if (option) {
        uint32_t grain, rate;
        memcpy(&grain, option + 32, 4); memcpy(&rate, option + 36, 4);
        if (grain && grain <= NGS2_MAX_GRAIN) s->grain = grain;
        if (rate) s->sample_rate = rate;
    }
    *handle = (uint64_t)(uintptr_t)s;
    printf("Runtime: Ngs2 system (host mixer, ATRAC9 + PCM), %u Hz, grain %u\n", s->sample_rate, s->grain);
    return 0;
}
static ABI int32_t ngs2_system_destroy(uint64_t handle, void *out) {
    (void)handle; (void)out;   /* kept: the guest may still hold voice handles */
    return 0;
}
static ABI int32_t ngs2_rack_create(uint64_t system, uint32_t rack_id, const uint8_t *option, const void *allocator, uint64_t *handle) {
    (void)allocator;
    System *s = (System *)(uintptr_t)system;
    if (!s || s->magic != NGS2_MAGIC_SYSTEM || !handle) return NGS2_ERR_HANDLE;
    uint32_t voices = 1;
    if (option) { memcpy(&voices, option + 32, 4); if (!voices) voices = 1; }
    if (voices > 4096) voices = 4096;
    Rack *r = calloc(1, sizeof(*r));
    Voice *v = r ? calloc(voices, sizeof(Voice)) : NULL;
    if (!v) { free(r); return NGS2_ERR_HANDLE; }
    if (rack_kind(rack_id) != 0)
        for (uint32_t i = 0; i < voices; ++i) {
            v[i].input = calloc(NGS2_MAX_GRAIN * NGS2_MAX_CH, sizeof(float));
            if (!v[i].input) return NGS2_ERR_HANDLE;
        }
    static uint32_t rack_seq;
    r->seq = rack_seq++;
    r->magic = NGS2_MAGIC_RACK; r->id = rack_id; r->num_voices = voices; r->system = s; r->voices = v;
    for (uint32_t i = 0; i < voices; ++i) {
        v[i].magic = NGS2_MAGIC_VOICE; v[i].index = i; v[i].rack = r; v[i].pitch = 1.0f;
        for (int p = 0; p < NGS2_MAX_PORTS; ++p) { v[i].ports[p].volume = 1.0f; v[i].ports[p].matrix = -1; }
    }
    enter();
    Rack **tail = &s->racks;
    while (*tail) tail = &(*tail)->next;
    *tail = r;
    leave();
    *handle = (uint64_t)(uintptr_t)r;
    if (verbose()) printf("Ngs2: rack %#x created, %u voices\n", rack_id, voices);
    return 0;
}
static ABI int32_t ngs2_rack_destroy(uint64_t rack, void *out) {
    (void)out;
    Rack *r = (Rack *)(uintptr_t)rack;
    if (!r || r->magic != NGS2_MAGIC_RACK) return NGS2_ERR_HANDLE;
    enter();
    for (uint32_t i = 0; i < r->num_voices; ++i) { r->voices[i].setup = 0; r->voices[i].flags = 0; r->voices[i].count = 0; }
    r->num_voices = 0;            /* the memory stays: handles may still be in flight */
    leave();
    return 0;
}
static ABI int32_t ngs2_rack_voice(uint64_t rack, uint32_t index, uint64_t *handle) {
    Rack *r = (Rack *)(uintptr_t)rack;
    if (!r || r->magic != NGS2_MAGIC_RACK || !handle || index >= r->num_voices) return NGS2_ERR_HANDLE;
    *handle = (uint64_t)(uintptr_t)&r->voices[index];
    return 0;
}

/* ---- sampler playback ---- */
static void sampler_reset(Voice *v) {
    if (v->at9) { Atrac9ReleaseHandle(v->at9); v->at9 = NULL; }
    v->head = v->count = 0; v->block_started = 0; v->pcm_count = v->pcm_pos = 0;
    v->primed = 0; v->ended = 0; v->frac = 0; v->decoded = 0; v->consumed = 0;
    v->carry_len = 0; v->sf_active = 0; v->data_ended = 0; v->stall = 0; v->samples_left = 0; v->skip_left = 0;
}
static int block_begin(Voice *v) {
    Block *b = &v->blocks[v->head];
    /* A stream: the previous block ran out of bytes before its sample count, so this block carries
     * on the same ATRAC9 stream (no new skip, same sample count, decoder state kept). */
    int cont = v->data_ended && v->samples_left && v->samples_left != NGS2_INFINITE;
    if (!cont) {
        /* LibAtrac9 counts the frames of a superframe itself: a new stream starts afresh */
        if (v->at9) { Atrac9ReleaseHandle(v->at9); v->at9 = NULL; }
        v->skip_left = b->skip; v->samples_left = b->samples ? b->samples : NGS2_INFINITE;
        v->carry_len = 0; v->sf_active = 0; v->frames_in_superframe = 0; v->pcm_count = v->pcm_pos = 0;
    }
    v->data_ended = 0;
    v->produced = 0;
    v->cursor = b->data;
    v->block_started = 1;
    return 1;
}
static void callback(Voice *v, const Block *b, uint32_t flag) {
    if (!v->callback_fn) return;
    CallbackInfo info;
    memset(&info, 0, sizeof(info));
    info.callback_data = v->callback_data; info.voice = (uint64_t)(uintptr_t)v; info.flag = flag;
    info.user_data = b->user_data; info.data = b->data; info.data_size = b->size; info.repeated = b->repeated;
    uint64_t arg = (uint64_t)(uintptr_t)&info;
    guest_cpu_call((uintptr_t)v->callback_fn, 1, &arg);
}
/* The current block ended: repeat it, or move to the next. Returns 0 when nothing is left. */
static int block_next(Voice *v) {
    Block *b = &v->blocks[v->head];
    if (!v->produced || v->data_ended) b->repeats = 0; /* empty, or a stream piece: no repeat */
    if (b->repeats == NGS2_INFINITE || b->repeats > 0) {
        if (b->repeats != NGS2_INFINITE) --b->repeats;
        ++b->repeated;
        return block_begin(v);
    }
    Block done = *b;
    TRACE(v, "block done (%llu samples so far, %u blocks left%s)", (unsigned long long)v->decoded, v->count - 1,
          v->callback_fn ? ", callback" : "");
    v->head = (v->head + 1) % NGS2_MAX_BLOCKS; --v->count;
    v->block_started = 0;
    callback(v, &done, 1);
    if (!v->count) return 0;
    return block_begin(v);
}
/* Fills v->pcm with the next decoded frame of the current block; 0 at the end of the block. */
static int decode_frame(Voice *v) {
    Block *b = &v->blocks[v->head];
    const uint8_t *end = b->data + b->size;
    uint32_t ch = v->format.channels;
    if (v->format.waveform_type == NGS2_WAVE_ATRAC9) {
        if (!v->at9) {
            unsigned char cfg[4];
            memcpy(cfg, &v->format.config, 4);
            v->at9 = Atrac9GetHandle();
            if (!v->at9 || Atrac9InitDecoder(v->at9, cfg) || Atrac9GetCodecInfo(v->at9, &v->at9_info)) return 0;
            if (v->at9_info.frameSamples * v->at9_info.channels > (int)(sizeof(v->pcm) / sizeof(*v->pcm))) return 0;
        }
        uint32_t sf_size = (uint32_t)v->at9_info.superframeSize;
        if (sf_size > sizeof(v->carry)) return 0;
        if (!v->sf_active) {
            uint32_t avail = (uint32_t)(end - v->cursor);
            if (v->carry_len) {                       /* finish the superframe begun in the last block */
                uint32_t need = sf_size - v->carry_len, n = avail < need ? avail : need;
                memcpy(v->carry + v->carry_len, v->cursor, n);
                v->carry_len += n; v->cursor += n;
                if (v->carry_len < sf_size) { v->data_ended = 1; return 0; }
                v->superframe = v->carry; v->sf_in_carry = 1;
            } else if (avail >= sf_size) {
                v->superframe = v->cursor; v->sf_in_carry = 0;
            } else {                                  /* the rest goes on in the next block */
                memcpy(v->carry, v->cursor, avail);
                v->carry_len = avail; v->cursor = end; v->data_ended = 1;
                return 0;
            }
            v->sf_active = 1; v->sf_off = 0; v->frames_in_superframe = 0;
        }
        int used = 0;
        if (Atrac9Decode(v->at9, v->superframe + v->sf_off, v->pcm, &used)) {
            /* Usually stream data the game is still reading: wait and decode this superframe again. */
            if (v->stall == 0)
                TRACE(v, "ATRAC9 decode error at byte %td of the block (%llu samples decoded): waiting",
                      (v->sf_in_carry ? v->cursor : v->superframe) - b->data, (unsigned long long)v->decoded);
            Atrac9ReleaseHandle(v->at9); v->at9 = NULL;
            v->sf_off = 0; v->frames_in_superframe = 0;
            if (++v->stall > 400) {                   /* ~2 s: really broken, skip the superframe */
                TRACE(v, "skipping an undecodable superframe");
                v->stall = 0; v->sf_active = 0; v->carry_len = 0;
                if (!v->sf_in_carry) v->cursor = v->superframe + sf_size;
                return 0;
            }
            return -1;
        }
        v->stall = 0;
        v->sf_off += (uint32_t)used;
        if (++v->frames_in_superframe == (uint32_t)v->at9_info.framesInSuperframe) {
            v->frames_in_superframe = 0; v->sf_active = 0;
            if (v->sf_in_carry) v->carry_len = 0;
            else v->cursor = v->superframe + sf_size;
            v->consumed += sf_size;
        }
        v->pcm_count = (uint32_t)v->at9_info.frameSamples;
    } else {
        int f32 = v->format.waveform_type == NGS2_WAVE_F32LE || v->format.waveform_type == NGS2_WAVE_F32BE;
        int be = v->format.waveform_type == NGS2_WAVE_I16BE || v->format.waveform_type == NGS2_WAVE_F32BE;
        uint32_t frame = (f32 ? 4u : 2u) * ch, n = 0;
        while (n < 256 && v->cursor + frame <= end) {
            for (uint32_t c = 0; c < ch; ++c) {
                const uint8_t *s = v->cursor + c * (f32 ? 4u : 2u);
                int16_t value;
                if (f32) {
                    uint32_t bits; memcpy(&bits, s, 4);
                    if (be) bits = __builtin_bswap32(bits);
                    float x; memcpy(&x, &bits, 4);
                    x = x > 1.f ? 1.f : x < -1.f ? -1.f : x;
                    value = (int16_t)lrintf(x * 32767.f);
                } else {
                    uint16_t bits; memcpy(&bits, s, 2);
                    if (be) bits = __builtin_bswap16(bits);
                    value = (int16_t)bits;
                }
                v->pcm[n * ch + c] = value;
            }
            v->cursor += frame; ++n;
        }
        v->consumed += (uint64_t)n * frame;
        if (!n) { v->data_ended = 1; return 0; }
        v->pcm_count = n;
    }
    v->pcm_pos = 0;
    return 1;
}
/* Next source sample frame into out[]: 1, 0 when the voice has nothing left, -1 while it waits for
 * stream data (the next block, or bytes the game is still reading). */
static int pull(Voice *v, float *out) {
    uint32_t ch = v->format.channels;
    for (;;) {
        if (!v->count) {
            /* A stream ran dry before its sample count: wait for the next block (up to ~2 s). */
            if (v->data_ended && v->samples_left && v->samples_left != NGS2_INFINITE && ++v->stall <= 400) return -1;
            /* Played before its first block arrived (streams do this): wait for it too. */
            if (!v->decoded && ++v->stall <= 400) return -1;
            return 0;
        }
        if (!v->block_started) block_begin(v);
        if (!v->samples_left) { v->data_ended = 0; if (!block_next(v)) return 0; continue; }
        if (v->pcm_pos >= v->pcm_count) {
            int r = decode_frame(v);
            if (r < 0) return -1;
            if (r == 0) {
                if (!v->data_ended) { v->samples_left = 0; continue; }   /* undecodable: end the block */
                block_next(v);
                continue;
            }
        }
        v->stall = 0;
        if (v->skip_left) {
            uint32_t n = v->pcm_count - v->pcm_pos;
            if (n > v->skip_left) n = v->skip_left;
            v->pcm_pos += n; v->skip_left -= n;
            continue;
        }
        const int16_t *s = &v->pcm[v->pcm_pos * ch];
        for (uint32_t c = 0; c < ch; ++c) out[c] = (float)s[c] * (1.0f / 32768.0f);
        ++v->pcm_pos; ++v->decoded; ++v->produced;
        if (v->samples_left != NGS2_INFINITE) --v->samples_left;
        return 1;
    }
}
static void sampler_render(Voice *v, float *out, uint32_t frames, uint32_t system_rate) {
    uint32_t ch = v->format.channels;
    memset(out, 0, sizeof(float) * frames * ch);
    if (!v->primed) {
        int r = pull(v, v->cur);
        if (r < 0) return;                       /* waiting for stream data */
        if (r == 0) { v->ended = 1; goto done; }
        memcpy(v->nxt, v->cur, sizeof(v->cur));
        v->primed = 1; v->frac = 1.0;            /* the next pull fills nxt */
    }
    double step = (double)v->format.sample_rate * (double)v->pitch / (double)(system_rate ? system_rate : 48000);
    if (!(step > 0.0) || step > 16.0) step = 1.0;
    for (uint32_t f = 0; f < frames && !v->ended; ++f) {
        float t = (float)v->frac;
        for (uint32_t c = 0; c < ch; ++c) out[f * ch + c] = v->cur[c] + (v->nxt[c] - v->cur[c]) * t;
        v->frac += step;
        while (v->frac >= 1.0) {
            float next[NGS2_MAX_CH];
            int r = pull(v, next);
            if (r < 0) { v->frac = 1.0; return; }  /* waiting: silence for the rest of this grain */
            if (r == 0) { v->ended = 1; break; }
            v->frac -= 1.0;
            memcpy(v->cur, v->nxt, sizeof(v->cur));
            memcpy(v->nxt, next, sizeof(v->nxt));
        }
    }
done:
    if (v->ended) { TRACE(v, "ended after %llu samples", (unsigned long long)v->decoded); v->flags = 0; v->count = 0; }   /* played out: free again, the setup stays */
}

/* ---- voice control ---- */
static void log_param(const Voice *v, const ParamHeader *h) {
    if (!verbose()) return;
    static uint32_t seen[128];
    static unsigned seen_count;
    uint32_t key = h->id ^ ((uint32_t)v->rack->id << 4);
    for (unsigned i = 0; i < seen_count; ++i) if (seen[i] == key) return;
    if (seen_count < 128) seen[seen_count++] = key;
    printf("Ngs2: rack %#x voice param id %#x size %u (first use)\n", v->rack->id, h->id, h->size);
}
static void apply_event(Voice *v, uint32_t event) {
    TRACE(v, "event %u%s", event, v->setup ? "" : " (not set up)");
    switch (event) {
    case 0: /* play */
        if (!v->setup) break;
        v->stopped = 0; v->paused = 0; v->ended = 0;
        if (rack_kind(v->rack->id) == 0) {
            v->primed = 0; v->frac = 0; v->block_started = 0; v->decoded = 0; v->stall = 0; v->consumed = 0;
            if (!v->count) { v->data_ended = 0; v->carry_len = 0; v->sf_active = 0; v->samples_left = 0; }
        }
        v->flags = NGS2_FLAG_INUSE | NGS2_FLAG_PLAYING;
        break;
    case 1: case 2: case 3: /* stop, stop immediately, kill */
        v->stopped = 1; v->flags = 0;
        /* the waveform blocks go; the setup (format) stays for the next play, except on kill */
        if (rack_kind(v->rack->id) == 0) { sampler_reset(v); if (event == 3) v->setup = 0; }
        if (event == 3) {
            for (int p = 0; p < NGS2_MAX_PORTS; ++p) { v->ports[p].dest = 0; v->ports[p].volume = 1.0f; v->ports[p].matrix = -1; }
        }
        break;
    case 4: v->paused = 1; v->flags |= NGS2_FLAG_PAUSED; break;
    case 5: v->paused = 0; v->flags &= ~NGS2_FLAG_PAUSED; break;
    default: break;
    }
}
static void add_blocks(Voice *v, const uint8_t *data, uint32_t count, const WaveBlock *blocks) {
    if (count)
        TRACE(v, "+%u blocks (queued %u), data %p [%02x %02x %02x %02x], first: offset %u size %u skip %u samples %u repeats %#x",
              count, v->count, (const void *)data, data[0], data[1], data[2], data[3], blocks[0].data_offset,
              blocks[0].data_size, blocks[0].skip, blocks[0].samples, blocks[0].repeats);    v->waveform = data;
    for (uint32_t i = 0; i < count && v->count < NGS2_MAX_BLOCKS; ++i) {
        Block *b = &v->blocks[(v->head + v->count) % NGS2_MAX_BLOCKS];
        b->data = data + blocks[i].data_offset; b->size = blocks[i].data_size;
        b->repeats = blocks[i].repeats; b->skip = blocks[i].skip; b->samples = blocks[i].samples;
        b->repeated = 0; b->user_data = blocks[i].user_data;
        ++v->count;
    }
}
static void apply_param(Voice *v, const ParamHeader *h) {
    const uint8_t *p = (const uint8_t *)h;
    int kind = rack_kind(v->rack->id);
    log_param(v, h);
    switch (h->id) {
    case 1: { /* matrix levels */
        uint32_t id, n; const float *levels;
        memcpy(&id, p + 8, 4); memcpy(&n, p + 12, 4); memcpy(&levels, p + 16, 8);
        if (id < NGS2_MAX_MATRICES && levels && n <= NGS2_MAX_CH * NGS2_MAX_CH) {
            memcpy(v->matrix[id], levels, n * sizeof(float)); v->matrix_levels[id] = n;
            TRACE(v, "matrix %u: %u levels %.2f %.2f %.2f %.2f %.2f %.2f %.2f %.2f / %.2f %.2f %.2f %.2f", id, n,
                  (double)levels[0], (double)(n > 1 ? levels[1] : 0), (double)(n > 2 ? levels[2] : 0),
                  (double)(n > 3 ? levels[3] : 0), (double)(n > 4 ? levels[4] : 0), (double)(n > 5 ? levels[5] : 0),
                  (double)(n > 6 ? levels[6] : 0), (double)(n > 7 ? levels[7] : 0), (double)(n > 8 ? levels[8] : 0),
                  (double)(n > 9 ? levels[9] : 0), (double)(n > 10 ? levels[10] : 0), (double)(n > 11 ? levels[11] : 0));
        }
        break;
    }
    case 2: { /* port volume */
        uint32_t port; float level;
        memcpy(&port, p + 8, 4); memcpy(&level, p + 12, 4);
        if (port < NGS2_MAX_PORTS) v->ports[port].volume = level < 0.f ? 0.f : level > 4.f ? 4.f : level;
        TRACE(v, "port %u volume %.3f", port, (double)level);
        break;
    }
    case 3: { /* port matrix */
        uint32_t port; int32_t id;
        memcpy(&port, p + 8, 4); memcpy(&id, p + 12, 4);
        if (port < NGS2_MAX_PORTS) v->ports[port].matrix = id;
        break;
    }
    case 4: break; /* port delay */
    case 5: { /* patch */
        uint32_t port, input; uint64_t dest;
        memcpy(&port, p + 8, 4); memcpy(&input, p + 12, 4); memcpy(&dest, p + 16, 8);
        if (port < NGS2_MAX_PORTS) { v->ports[port].dest = voice_of(dest) ? dest : 0; v->ports[port].input = input; }
        if (voice_of(dest)) TRACE(v, "port %u -> voice %#x:%u", port, voice_of(dest)->rack->id, voice_of(dest)->index);
        break;
    }
    case 6: { uint32_t e; memcpy(&e, p + 8, 4); apply_event(v, e); break; }
    case 7: { /* callback */
        memcpy(&v->callback_fn, p + 8, 8); memcpy(&v->callback_data, p + 16, 8); memcpy(&v->callback_flags, p + 24, 4);
        TRACE(v, "callback %#llx flags %#x", (unsigned long long)v->callback_fn, v->callback_flags);
        break;
    }
    case 0x10000000: { /* sampler setup */
        if (kind != 0) break;
        sampler_reset(v);
        memcpy(&v->format, p + 8, sizeof(WaveFormat));
        if (!v->format.channels || v->format.channels > NGS2_MAX_CH) { v->setup = 0; break; }
        v->channels = v->format.channels; v->pitch = 1.0f;
        v->setup = 1; v->stopped = 0; v->flags = NGS2_FLAG_INUSE;
        TRACE(v, "setup type %#x, %u Hz, config %08x", v->format.waveform_type, v->format.sample_rate, v->format.config);
        for (int i = 0; i < NGS2_MAX_PORTS; ++i) { v->ports[i].dest = 0; v->ports[i].volume = 1.0f; v->ports[i].matrix = -1; }
        break;
    }
    case 0x10000001: { /* sampler waveform blocks */
        const uint8_t *data; uint32_t count; const WaveBlock *blocks;
        memcpy(&data, p + 8, 8); memcpy(&count, p + 20, 4); memcpy(&blocks, p + 24, 8);
        if (kind == 0 && data && blocks) add_blocks(v, data, count, blocks);
        break;
    }
    case 0x10000002: { /* sampler waveform address: the stream buffer moved */
        const uint8_t *from, *to;
        memcpy(&from, p + 8, 8); memcpy(&to, p + 16, 8);
        for (unsigned i = 0; i < v->count; ++i) {
            Block *b = &v->blocks[(v->head + i) % NGS2_MAX_BLOCKS];
            if (b->data >= from) b->data = to + (b->data - from);
        }
        break;
    }
    case 0x10000004: /* exit loop */
        if (v->count) v->blocks[v->head].repeats = 0;
        break;
    case 0x10000005: { /* pitch */
        float ratio; memcpy(&ratio, p + 8, 4);
        if (ratio > 0.f && ratio < 16.f) v->pitch = ratio;
        break;
    }
    case 0x20000004: { /* submixer user effect: handler + 3 user data words */
        memcpy(&v->fx_handler, p + 8, 8); memcpy(v->fx_data, p + 16, 24);
        break;
    }
    case 0x20000000: { /* submixer setup */
        uint32_t n; memcpy(&n, p + 8, 4);
        v->channels = n && n <= NGS2_MAX_CH ? n : 2; v->setup = 1; v->stopped = 0; v->flags = NGS2_FLAG_INUSE;
        break;
    }
    case 0x30000000: { /* mastering setup */
        uint32_t n; memcpy(&n, p + 8, 4);
        v->channels = n && n <= NGS2_MAX_CH ? n : 2; v->setup = 1; v->stopped = 0; v->flags = NGS2_FLAG_INUSE;
        break;
    }
    case 0x30000005: { uint32_t id; memcpy(&id, p + 8, 4); v->output_id = id; break; } /* mastering output */
    default:
        TRACE(v, "param %#x size %u not handled", h->id, h->size);
        if (kind == 3 && (h->id & 0xF0000000u) && (h->id & 0x0FFFFFFFu) == 0) { /* reverb setup */
            v->channels = 2; v->setup = 1; v->stopped = 0; v->flags = NGS2_FLAG_INUSE;
        }
        break;
    }
}
static ABI int32_t ngs2_voice_control(uint64_t voice, const ParamHeader *list) {
    Voice *v = voice_of(voice);
    if (!v) return NGS2_ERR_HANDLE;
    enter();
    for (const ParamHeader *h = list; h; h = h->next ? (const ParamHeader *)((const uint8_t *)h + h->next) : NULL)
        apply_param(v, h);
    leave();
    return 0;
}
static ABI int32_t ngs2_voice_flags(uint64_t voice, uint32_t *flags) {
    Voice *v = voice_of(voice);
    if (!flags) return NGS2_ERR_HANDLE;
    *flags = v ? v->flags : 0;
    return v ? 0 : NGS2_ERR_HANDLE;
}
static ABI int32_t ngs2_voice_state(uint64_t voice, uint8_t *state, uint64_t size) {
    Voice *v = voice_of(voice);
    if (!v || !state) return NGS2_ERR_HANDLE;
    enter();
    memset(state, 0, size > 64 ? 64 : (size_t)size);
    if (size >= 4) memcpy(state, &v->flags, 4);
    if (size >= 48 && rack_kind(v->rack->id) == 0) {
        float one = 1.0f;
        uint64_t bytes = v->consumed;             /* waveform bytes decoded so far */
        memcpy(state + 4, &one, 4);
        memcpy(state + 16, &v->decoded, 8); memcpy(state + 24, &bytes, 8);
        memcpy(state + 40, &v->waveform, 8);
    }
    leave();
    return 0;
}

/* ---- render ---- */
static void mix_into(Voice *dest, const float *src, uint32_t src_ch, uint32_t frames, float volume,
                     const float *matrix, uint32_t levels) {
    uint32_t dst_ch = dest->channels ? dest->channels : 2;
    if (matrix && levels == src_ch * dst_ch) {
        for (uint32_t f = 0; f < frames; ++f)
            for (uint32_t i = 0; i < src_ch; ++i) {
                float s = src[f * src_ch + i] * volume;
                /* levels are output-major: level[out * inputs + in] (a 2 -> 8 matrix: L R per output) */
                for (uint32_t o = 0; o < dst_ch; ++o) dest->input[f * dst_ch + o] += s * matrix[o * src_ch + i];
            }
        return;
    }
    for (uint32_t f = 0; f < frames; ++f) {
        const float *in = &src[f * src_ch];
        float *out = &dest->input[f * dst_ch];
        if (src_ch == dst_ch) for (uint32_t c = 0; c < dst_ch; ++c) out[c] += in[c] * volume;
        else if (src_ch == 1) { out[0] += in[0] * volume; if (dst_ch > 1) out[1] += in[0] * volume; }
        else if (dst_ch == 1) out[0] += (in[0] + in[1]) * 0.5f * volume;
        else for (uint32_t c = 0; c < src_ch && c < dst_ch; ++c) out[c] += in[c] * volume;
    }
}
static void route(Voice *v, const float *samples, uint32_t channels, uint32_t frames) {
    for (int p = 0; p < NGS2_MAX_PORTS; ++p) {
        Voice *d = voice_of(v->ports[p].dest);
        if (!d || !d->setup || d->stopped || !d->input) continue;
        int32_t m = v->ports[p].matrix;
        const float *matrix = m >= 0 && m < NGS2_MAX_MATRICES ? v->matrix[m] : NULL;
        mix_into(d, samples, channels, frames, v->ports[p].volume, matrix, matrix ? v->matrix_levels[m] : 0);
    }
}
static unsigned depth(const Voice *v) {   /* hops to a mastering voice, for the submixer order */
    unsigned best = 0;
    for (int hop = 0; hop < 16 && v && rack_kind(v->rack->id) == 1; ++hop) {
        const Voice *next = NULL;
        for (int p = 0; p < NGS2_MAX_PORTS && !next; ++p) next = voice_of(v->ports[p].dest);
        v = next; ++best;
    }
    return best;
}
static double rms(const float *x, uint32_t n) {
    double e = 0;
    for (uint32_t i = 0; i < n; ++i) e += (double)x[i] * x[i];
    return n ? sqrt(e / n) : 0;
}
static int meter_now;   /* DMC4_NGS2_LOG=1: one level report every ~4 s */
/* The game's submixer effect: planar channels in, processed in place (its own volumes, ducking). */
static void user_fx(Voice *v, uint32_t frames, uint32_t rate) {
    if (!v->fx_handler) return;
    double before = meter_now ? rms(v->input, frames * (v->channels ? v->channels : 2)) : 0;
    static float planar[NGS2_MAX_CH][NGS2_MAX_GRAIN];
    float *channels[NGS2_MAX_CH];
    uint32_t ch = v->channels ? v->channels : 2;
    for (uint32_t c = 0; c < ch; ++c) {
        channels[c] = planar[c];
        for (uint32_t f = 0; f < frames; ++f) planar[c][f] = v->input[f * ch + c];
    }
    struct { float **data; uint64_t user[3]; uint32_t flags, channels, grain, rate; } ctx = {
        channels, {v->fx_data[0], v->fx_data[1], v->fx_data[2]}, 0, ch, frames, rate};
    uint64_t arg = (uint64_t)(uintptr_t)&ctx;
    guest_cpu_call((uintptr_t)v->fx_handler, 1, &arg);
    for (uint32_t c = 0; c < ch; ++c)
        for (uint32_t f = 0; f < frames; ++f) v->input[f * ch + c] = planar[c][f];
    if (meter_now && before > 1e-5)
        printf("Ngs2 level: submixer r%u:v%u (%u ch) effect %.4f -> %.4f\n", v->rack->seq, v->index, ch, before,
               rms(v->input, frames * ch));
}
static void write_output(const float *src, uint32_t src_ch, uint32_t frames, RenderBuffer *b, float *acc) {
    uint32_t ch = b->channels;
    for (uint32_t f = 0; f < frames; ++f) {
        const float *in = &src[f * src_ch];
        float *out = &acc[f * ch];
        if (src_ch == ch) for (uint32_t c = 0; c < ch; ++c) out[c] += in[c];
        else if (src_ch == 1) { out[0] += in[0]; if (ch > 1) out[1] += in[0]; }
        else if (ch == 1) out[0] += (in[0] + in[1]) * 0.5f;
        else for (uint32_t c = 0; c < src_ch && c < ch; ++c) out[c] += in[c];
    }
}
static ABI int32_t ngs2_render(uint64_t system, RenderBuffer *buffers, uint32_t count) {
    System *s = (System *)(uintptr_t)system;
    if (!s || s->magic != NGS2_MAGIC_SYSTEM) return NGS2_ERR_HANDLE;
    if (!buffers || !count) return 0;
    static float acc[4][NGS2_MAX_GRAIN * NGS2_MAX_CH];
    static float tmp[NGS2_MAX_GRAIN * NGS2_MAX_CH];
    uint32_t frames = 0;
    for (uint32_t i = 0; i < count; ++i) {
        RenderBuffer *b = &buffers[i];
        if (!b->buffer || !b->channels || b->channels > NGS2_MAX_CH) continue;
        uint32_t bytes = b->waveform_type == NGS2_WAVE_F32LE || b->waveform_type == NGS2_WAVE_F32BE ? 4u : 2u;
        uint32_t n = (uint32_t)(b->size / (bytes * b->channels));
        if (n > frames) frames = n;
    }
    if (!frames) return 0;
    if (frames > NGS2_MAX_GRAIN) frames = NGS2_MAX_GRAIN;
    enter();
    ++s->renders;
    meter_now = verbose() && s->renders % 750 == 0;
    for (Rack *r = s->racks; r; r = r->next)
        if (rack_kind(r->id) != 0)
            for (uint32_t i = 0; i < r->num_voices; ++i)
                if (r->voices[i].setup && r->voices[i].input) memset(r->voices[i].input, 0, sizeof(float) * frames * (r->voices[i].channels ? r->voices[i].channels : 2));
    unsigned playing = 0;
    for (Rack *r = s->racks; r; r = r->next) {
        if (rack_kind(r->id) != 0) continue;
        for (uint32_t i = 0; i < r->num_voices; ++i) {
            Voice *v = &r->voices[i];
            if (!v->setup || !(v->flags & NGS2_FLAG_PLAYING) || v->paused) continue;
            ++playing;
            sampler_render(v, tmp, frames, s->sample_rate);
            if (meter_now && v->format.channels >= 2) {
                int dest = -1;
                for (int pp = 0; pp < NGS2_MAX_PORTS && dest < 0; ++pp)
                    if (voice_of(v->ports[pp].dest)) dest = pp;
                Voice *d = dest >= 0 ? voice_of(v->ports[dest].dest) : NULL;
                int32_t m = dest >= 0 ? v->ports[dest].matrix : -1;
                printf("Ngs2 level: stereo voice r%u:v%u rms %.4f, port %d vol %.2f matrix %d -> r%u:v%u (%u ch)\n",
                       r->seq, i, rms(tmp, frames * v->format.channels), dest, dest >= 0 ? (double)v->ports[dest].volume : 0.0,
                       m, d ? d->rack->seq : 0, d ? d->index : 0, d ? d->channels : 0);
            }
            route(v, tmp, v->format.channels, frames);
        }
    }
    for (unsigned d = 16; d >= 1; --d)
        for (Rack *r = s->racks; r; r = r->next) {
            if (rack_kind(r->id) != 1) continue;
            for (uint32_t i = 0; i < r->num_voices; ++i) {
                Voice *v = &r->voices[i];
                if (v->setup && !v->stopped && v->input && depth(v) == d) {
                    user_fx(v, frames, s->sample_rate);
                    route(v, v->input, v->channels, frames);
                }
            }
        }
    uint32_t used = count < 4 ? count : 4;
    for (uint32_t i = 0; i < used; ++i) memset(acc[i], 0, sizeof(float) * frames * NGS2_MAX_CH);
    for (Rack *r = s->racks; r; r = r->next) {
        if (rack_kind(r->id) != 2) continue;
        for (uint32_t i = 0; i < r->num_voices; ++i) {
            Voice *v = &r->voices[i];
            uint32_t out = v->output_id < used ? v->output_id : 0;
            if (v->setup && !v->stopped && v->input && buffers[out].buffer && buffers[out].channels && buffers[out].channels <= NGS2_MAX_CH) {
                write_output(v->input, v->channels, frames, &buffers[out], acc[out]);
                if (meter_now)
                    printf("Ngs2 level: mastering r%u:v%u (%u ch) -> buffer %u (%u ch, type %#x): rms %.4f\n", r->seq, i,
                           v->channels, out, buffers[out].channels, buffers[out].waveform_type, rms(v->input, frames * v->channels));
            }
        }
    }
    for (uint32_t i = 0; i < count; ++i) {
        RenderBuffer *b = &buffers[i];
        if (!b->buffer || !b->size) continue;
        if (i >= used || !b->channels || b->channels > NGS2_MAX_CH) { memset(b->buffer, 0, (size_t)b->size); continue; }
        uint32_t n = frames * b->channels;
        /* DMC4: render buffer 1 feeds the BGM audio port and comes out much quieter than the sound
         * effects of buffer 0; DMC4_BGM_GAIN / DMC4_SFX_GAIN set the balance (defaults 3.0 / 0.8). */
        static float gain[2] = {-1.f, -1.f};
        if (gain[0] < 0.f) {
            const char *e1 = getenv("DMC4_SFX_GAIN"), *e2 = getenv("DMC4_BGM_GAIN");
            gain[0] = e1 && *e1 ? (float)atof(e1) : 0.8f;
            gain[1] = e2 && *e2 ? (float)atof(e2) : 3.0f;
            printf("Runtime: Ngs2 balance: effects x%.2f, music x%.2f\n", (double)gain[0], (double)gain[1]);
        }
        /* A 1-channel buffer is the DualSense speaker port: the runtime plays it through the PC
         * speakers, doubling those sounds, so it stays silent unless DMC4_PAD_GAIN is set. */
        static float pad_gain = -1.f;
        if (pad_gain < 0.f) { const char *e = getenv("DMC4_PAD_GAIN"); pad_gain = e && *e ? (float)atof(e) : 0.f; }
        float g = b->channels == 1 ? pad_gain : i < 2 ? gain[i] : 1.f;
        if (g != 1.f) for (uint32_t k = 0; k < n; ++k) acc[i][k] *= g;
        int f32 = b->waveform_type == NGS2_WAVE_F32LE || b->waveform_type == NGS2_WAVE_F32BE;
        int be = b->waveform_type == NGS2_WAVE_I16BE || b->waveform_type == NGS2_WAVE_F32BE;
        size_t limit = (size_t)b->size / (f32 ? 4u : 2u);
        for (uint32_t k = 0; k < n && k < limit; ++k) {
            float x = acc[i][k];
            x = x > 1.f ? 1.f : x < -1.f ? -1.f : x;
            if (f32) {
                uint32_t bits; memcpy(&bits, &x, 4);
                if (be) bits = __builtin_bswap32(bits);
                memcpy((uint8_t *)b->buffer + 4u * k, &bits, 4);
            } else {
                uint16_t bits = (uint16_t)(int16_t)lrintf(x * 32767.f);
                if (be) bits = __builtin_bswap16(bits);
                memcpy((uint8_t *)b->buffer + 2u * k, &bits, 2);
            }
        }
    }
    leave();
    if (verbose() && s->renders % 2000 == 0) printf("Ngs2: render %llu, %u sampler voices playing\n", (unsigned long long)s->renders, playing);
    return 0;
}

static const RuntimeExport exports[] = {
    {"sceNgs2SystemCreateWithAllocator", ngs2_system_create}, {"sceNgs2SystemDestroy", ngs2_system_destroy},
    {"sceNgs2RackCreateWithAllocator", ngs2_rack_create}, {"sceNgs2RackDestroy", ngs2_rack_destroy},
    {"sceNgs2RackGetVoiceHandle", ngs2_rack_voice}, {"sceNgs2VoiceControl", ngs2_voice_control},
    {"sceNgs2VoiceGetStateFlags", ngs2_voice_flags}, {"sceNgs2VoiceGetState", ngs2_voice_state},
    {"sceNgs2SystemRender", ngs2_render}, {"sceNgs2ParseWaveformData", ngs2_parse_data},
    {"sceNgs2ParseWaveformFile", ngs2_parse_file}, {"sceNgs2CalcWaveformBlock", ngs2_calc_block},
};
uintptr_t runtime_ngs2_resolve(const char *name) {
    static int enabled = -1;
    if (enabled < 0) { const char *e = getenv("GOW3_NGS2"); enabled = e && *e == '1'; }
    return enabled ? RUNTIME_LOOKUP(exports, name) : 0;
}
'''
NGS2_DECL_OLD = 'uintptr_t runtime_resolve(const char *name, int is_data) {\n'
NGS2_DECL_NEW = ('/* dmc4-android-ngs2: libSceNgs2 host mixer (src/runtime_ngs2.c), with GOW3_NGS2=1. */\n'
                 'uintptr_t runtime_ngs2_resolve(const char *name);\n' + NGS2_DECL_OLD)
NGS2_CALL_OLD = '    uintptr_t dmc = runtime_dmc_resolve(name); /* dmc-android */\n'
NGS2_CALL_NEW = ('    uintptr_t ngs2 = runtime_ngs2_resolve(name); /* dmc4-android-ngs2 */\n'
                 '    if (ngs2) return ngs2;\n' + NGS2_CALL_OLD)
NGS2_INC_LINES = ['/* dmc4-android-ngs2: Ngs2 NIDs for src/runtime_ngs2.c */',
                  '{"iprCTXPVWMI#libSceNgs2","sceNgs2ParseWaveformFile"},',
                  '{"3pCNbVM11UA#libSceNgs2","sceNgs2CalcWaveformBlock"},',
                  '{"-TOuuAQ-buE#libSceNgs2","sceNgs2VoiceGetState"},']

BIONIC = 'tools/android/device/run-bionic.sh'
BIONIC_SETTING = 'setting() { sed -n "s/^$1=//p" "$GOW3_CONFIG" 2>/dev/null | tail -n 1; }\n'
BIONIC_BLOCK = r'''# ---- dmc4-android-bionic: Devil May Cry 4 Special Edition (CUSA01708) ----
# The desktop settings (dmc4_android_run.sh): Vulkan recording on the calling thread, no pipelined
# draw stage, no GoW3 object motion, the Ngs2 mixer (sound), DmC's bisected GPU mask at first start.
# gow3data/dmc4.env (KEY=value lines, e.g. DMC4_BGM_GAIN=4) overrides them without a new APK.
if [ "${GOW3_GAME_TITLE:-}" = CUSA01708 ]; then
    if [ -f "$data_root/dmc4.env" ]; then
        set -a; . "$data_root/dmc4.env"; set +a
        echo "DMC4SE: dmc4.env: $(tr '\n' ' ' < "$data_root/dmc4.env")"
    fi
    export GOW3_VK_RECORD_THREAD=${GOW3_VK_RECORD_THREAD:-0} GOW3_DRAW_PIPE=${GOW3_DRAW_PIPE:-0}
    export GOW3_OBJECT_MOTION=${GOW3_OBJECT_MOTION:-0} GOW3_NGS2=${GOW3_NGS2:-1}
    case "$(cat "$data_root/gow3.toggles" 2>/dev/null)" in
        ''|576460749083246591) echo 576456354256920576 > "$data_root/gow3.toggles" ;;
    esac
    echo "DMC4SE: record thread $GOW3_VK_RECORD_THREAD, draw pipe $GOW3_DRAW_PIPE, Ngs2 $GOW3_NGS2, toggles $(cat "$data_root/gow3.toggles")"
fi
'''
BIONIC_RES_OLD = 'if [ "${GOW3_GAME_TITLE:-}" = CUSA01022 ]; then unset GOW3_RENDER_RES; fi\n'
BIONIC_RES_NEW = (BIONIC_RES_OLD +
                  '# dmc4-android-bionic: DMC4 presents its own buffer too (the desktop run has no UI layer).\n'
                  'if [ "${GOW3_GAME_TITLE:-}" = CUSA01708 ]; then unset GOW3_RENDER_RES; fi\n')

BIONIC_RESO_OLD = 'if [ "${GOW3_GAME_TITLE:-}" = CUSA01708 ]; then unset GOW3_RENDER_RES; fi\n'
BIONIC_RESO_NEW = (BIONIC_RESO_OLD +
    '# dmc4-android-reso: 720p/540p come from the launcher\'s "Resolution Patch" (the back-buffer size\n'
    '# in the eboot\'s device setup); the surface follows render_resolution. As in DmC, the screen\n'
    '# scissor follows viewport scissor 0 so passes that still draw 1920x1080 are not cut.\n'
    'if [ "${GOW3_GAME_TITLE:-}" = CUSA01708 ]; then\n'
    '    export GOW3_DMC_SCREEN_SCISSOR=${GOW3_DMC_SCREEN_SCISSOR:-1}\n'
    '    echo "DMC4SE: render_resolution $(setting render_resolution), surface $GOW3_WINDOW_SIZE, screen scissor fix $GOW3_DMC_SCREEN_SCISSOR"\n'
    'fi\n')

BIONIC_MEM_NEW = (
    '# dmc4-android-mem: GPU memory is the phone\'s RAM; with the default 4096 MiB texture budget\n'
    '# Android\'s low-memory killer closed DMC4SE in mission 2. GOW3_GC_BUDGET_MB from dmc4.env wins.\n'
    'if [ "${GOW3_GAME_TITLE:-}" = CUSA01708 ]; then\n'
    '    export GOW3_GC_BUDGET_MB=${GOW3_GC_BUDGET_MB:-2048}\n'
    '    echo "DMC4SE: texture budget ${GOW3_GC_BUDGET_MB} MiB"\n'
    'fi\n' + BIONIC_RESO_OLD)

BIONIC_FIT_NEW = (
    '# dmc4-android-fit: with the 720p/540p resolution patch, draws that still use a 1920x1080\n'
    '# viewport (pre-rendered cutscenes) are scaled into the back buffer; the movies\' 16-bit stereo\n'
    '# sound is raised to sit with the Ngs2 gains. Both can be overridden in dmc4.env.\n'
    'if [ "${GOW3_GAME_TITLE:-}" = CUSA01708 ]; then\n'
    '    [ "$render_res" != 1920x1080 ] && export DMC4_FIT_SIZE=${DMC4_FIT_SIZE:-$render_res}\n'
    '    export GOW3_AUDIO_S16_GAIN=${GOW3_AUDIO_S16_GAIN:-2.0}\n'
    '    echo "DMC4SE: fit ${DMC4_FIT_SIZE:-off}, movie sound gain $GOW3_AUDIO_S16_GAIN"\n'
    'fi\n' + BIONIC_RESO_OLD)

BIONIC_MOVIE_NEW = (
    '# dmc4-android-movie: the cutscene movies\' sound comes out of audio port 1 (AvPlayer audio,\n'
    '# 8 ch float); it is raised to sit with the Ngs2 music gain. GOW3_AUDIO_PORT_GAIN in dmc4.env wins.\n'
    'if [ "${GOW3_GAME_TITLE:-}" = CUSA01708 ]; then\n'
    '    export GOW3_AUDIO_PORT_GAIN=${GOW3_AUDIO_PORT_GAIN:-1=2.0}\n'
    '    echo "DMC4SE: audio port gains $GOW3_AUDIO_PORT_GAIN"\n'
    'fi\n' + BIONIC_RESO_OLD)

GUEST_CALL_H = 'gpu/shim/gow3_guest_call.h'
GUEST_CALL_SRC = r'''// SPDX-License-Identifier: GPL-2.0-or-later
// dmc4-android-guestcall: calls into the game's code from the GPU library. A guest function pointer
// is x86-64 code: on x86-64 hosts a plain call works, elsewhere (Android, FEX) it must go through
// guest_cpu_call. Generated by dmc4_android_patch.py.
#pragma once
#include <cstdint>
#include <type_traits>
#include "../../src/guest_cpu.h"

template <typename T>
inline uint64_t Gow3GuestArg(T value) {
    if constexpr (std::is_pointer_v<T>) return static_cast<uint64_t>(reinterpret_cast<uintptr_t>(value));
    else if constexpr (std::is_enum_v<T>) return static_cast<uint64_t>(static_cast<std::underlying_type_t<T>>(value));
    else if constexpr (std::is_signed_v<T>) return static_cast<uint64_t>(static_cast<int64_t>(value));
    else return static_cast<uint64_t>(value);
}

template <typename R = void, typename F, typename... A>
inline R Gow3GuestCall(F function, A... args) {
    const uint64_t values[sizeof...(A) ? sizeof...(A) : 1] = {Gow3GuestArg(args)...};
    const uint64_t result = guest_cpu_call(reinterpret_cast<uintptr_t>(function),
                                           static_cast<unsigned>(sizeof...(A)), values);
    if constexpr (std::is_void_v<R>) {
        (void)result;
    } else if constexpr (std::is_pointer_v<R>) {
        return reinterpret_cast<R>(static_cast<uintptr_t>(result));
    } else {
        return static_cast<R>(result);
    }
}
'''
AVP = 'gpu/shadps4/core/libraries/avplayer/'

SR = 'gpu/shadps4/shader_recompiler'
VALU = SR + '/frontend/translate/vector_alu.cpp'
TRANSLATE_H = SR + '/frontend/translate/translate.h'
GETSET = SR + '/backend/spirv/emit_spirv_context_get_set.cpp'
GPU_EDITS = [
    ('gpu/shadps4/core/libraries/avplayer/avplayer_source.cpp', 'dmc4-android-moviefit', [('namespace Libraries::AvPlayer {\n', '#include <cstdio>\n#include <cstdlib>\n\nnamespace Libraries::AvPlayer {\n\n// dmc4-android-moviefit: DMC4_FIT_SIZE=WxH (the 720p/540p back buffer): DMC4SE draws its\n// cutscene movies 1:1 in pixels, so a 1920x1080 movie showed only its top-left part. Frames\n// are scaled to the back-buffer size instead (DMC4_MOVIE_FIT=0 keeps the original size).\nstatic std::pair<u32, u32> Dmc4MovieSize(u32 width, u32 height) {\n    static const std::pair<u32, u32> fit = [] {\n        const char* env = std::getenv("DMC4_FIT_SIZE");\n        const char* off = std::getenv("DMC4_MOVIE_FIT");\n        unsigned w = 0, h = 0;\n        if (env && !(off && off[0] == \'0\') && std::sscanf(env, "%ux%u", &w, &h) == 2 && w && h) {\n            return std::pair<u32, u32>{w, h};\n        }\n        return std::pair<u32, u32>{0, 0};\n    }();\n    if (fit.first && width > fit.first && height > fit.second) {\n        static bool logged = false;\n        if (!logged) {\n            logged = true;\n            std::printf("DMC4SE: %ux%u movie frames scaled to %ux%u (DMC4_FIT_SIZE)\\n", width,\n                        height, fit.first, fit.second);\n        }\n        return fit;\n    }\n    return {width, height};\n}\n'), ('        const auto width = Common::AlignUp<u32>(p_stream->codecpar->width, 16);\n        const auto height = Common::AlignUp<u32>(p_stream->codecpar->height, 16);\n', '        const auto movie_size = Dmc4MovieSize(u32(p_stream->codecpar->width), // dmc4-android-moviefit\n                                              u32(p_stream->codecpar->height));\n        const auto width = Common::AlignUp<u32>(movie_size.first, 16);\n        const auto height = Common::AlignUp<u32>(movie_size.second, 16);\n'), ('    nv12_frame->width = frame.width;\n    nv12_frame->height = frame.height;\n', '    const auto movie_size = Dmc4MovieSize(u32(frame.width), u32(frame.height)); // dmc4-android-moviefit\n    const bool movie_scaled = movie_size.first != u32(frame.width);\n    nv12_frame->width = int(movie_size.first);\n    nv12_frame->height = int(movie_size.second);\n'), ('    nv12_frame->crop_top = frame.crop_top;\n    nv12_frame->crop_bottom = frame.crop_bottom;\n    nv12_frame->crop_left = frame.crop_left;\n    nv12_frame->crop_right = frame.crop_right;\n', '    nv12_frame->crop_top = movie_scaled ? 0 : frame.crop_top;\n    nv12_frame->crop_bottom = movie_scaled ? 0 : frame.crop_bottom;\n    nv12_frame->crop_left = movie_scaled ? 0 : frame.crop_left;\n    nv12_frame->crop_right = movie_scaled ? 0 : frame.crop_right;\n')]),
    ('gpu/shadps4/video_core/renderer_vulkan/vk_rasterizer.cpp', 'dmc4-android-fit', [
        ('struct WaRenderSize { u32 width = 0, height = 0; float scale = 1.0f; };\n',
         '// dmc4-android-fit: DMC4_FIT_SIZE=WxH (the back-buffer size of the 720p/540p resolution patch):\n// draws into a WxH target with a 1920x1080 viewport (pre-rendered cutscenes) are scaled to fit.\nstatic const std::pair<u32, u32>& Dmc4FitSize() {\n    static const std::pair<u32, u32> size = [] {\n        const char* env = std::getenv("DMC4_FIT_SIZE");\n        unsigned w = 0, h = 0;\n        if (env && std::sscanf(env, "%ux%u", &w, &h) == 2 && w && h && (w < 1920 || h < 1080)) {\n            std::printf("DMC4SE: 1920x1080 draws into %ux%u targets are scaled to fit (DMC4_FIT_SIZE)\\n", w, h);\n            return std::pair<u32, u32>{w, h};\n        }\n        return std::pair<u32, u32>{0, 0};\n    }();\n    return size;\n}\n\n' + 'struct WaRenderSize { u32 width = 0, height = 0; float scale = 1.0f; };\n'),
        ('ALL:' + '    if (const auto& wa_size = WaRender4k(); wa_size.height && state.width == wa_size.width && // wa-android-res\n', '    if (const auto& fit = Dmc4FitSize(); fit.first && state.width == fit.first && // dmc4-android-fit\n        state.height == fit.second && target_scale[0] == 1.0f && target_scale[1] == 1.0f) {\n        const auto& fit_regs = Regs();\n        const auto& fit_vp = fit_regs.viewports[0];\n        const float fit_w = 2.0f * (fit_vp.xscale < 0 ? -fit_vp.xscale : fit_vp.xscale);\n        const float fit_h = 2.0f * (fit_vp.yscale < 0 ? -fit_vp.yscale : fit_vp.yscale);\n        const auto& fit_vs = fit_regs.viewport_scissors[0];\n        const bool fit_big = fit_regs.IsClipDisabled()\n            ? (u32(fit_vs.bottom_right_x) > fit.first + 1 && u32(fit_vs.bottom_right_x) <= 1920 &&\n               u32(fit_vs.bottom_right_y) > fit.second + 1 && u32(fit_vs.bottom_right_y) <= 1080)\n            : (fit_w > float(fit.first) + 0.5f && fit_w <= 1920.5f && fit_h > float(fit.second) + 0.5f &&\n               fit_h <= 1080.5f);\n        if (fit_big) {\n            target_scale = {float(fit.first) / 1920.0f, float(fit.second) / 1080.0f};\n            static bool fit_logged = false;\n            if (!fit_logged) {\n                fit_logged = true;\n                std::printf("DMC4SE: a %gx%g draw into the %ux%u back buffer is scaled to fit\\n",\n                            double(fit_w), double(fit_h), fit.first, fit.second);\n            }\n        }\n    }\n' + '    if (const auto& wa_size = WaRender4k(); wa_size.height && state.width == wa_size.width && // wa-android-res\n'),
    ]),
    ('src/runtime_audio.c', 'dmc4-android-moviegain', [
        ('    int32_t volume[8];\n',
         '    int32_t volume[8];\n'
         '    float extra_gain; /* dmc4-android-moviegain: GOW3_AUDIO_S16_GAIN on 16-bit stereo ports */\n'),
        ('    for (int c=0;c<8;++c) p->volume[c]=VOLUME_0DB;\n',
         '    for (int c=0;c<8;++c) p->volume[c]=VOLUME_0DB;\n'
         '    p->extra_gain=1.0f; /* dmc4-android-moviegain */\n'
         '    if (!p->is_float && p->channels==2) {\n'
         '        const char *g=getenv("GOW3_AUDIO_S16_GAIN");\n'
         '        if (g && *g && atof(g)>0) p->extra_gain=(float)atof(g);\n'
         '    }\n'
         '    fprintf(stderr,"Audio: port %d type %d, %d ch %s, gain %.2f\\n",id,type,p->channels,\n'
         '            p->is_float ? "float" : "s16",(double)p->extra_gain);\n'),
        ('                    v*=(float)p->volume[c]/VOLUME_0DB;\n',
         '                    v*=(float)p->volume[c]/VOLUME_0DB*p->extra_gain;\n'),
        ('                float gain=(float)p->volume[c]/VOLUME_0DB;\n',
         '                float gain=(float)p->volume[c]/VOLUME_0DB*p->extra_gain;\n'),
    ]),
    ('src/runtime_audio.c', 'dmc4-android-portgain', [('    fprintf(stderr,"Audio: port %d type %d, %d ch %s, gain %.2f\\n",id,type,p->channels,\n', '    { /* dmc4-android-portgain: GOW3_AUDIO_PORT_GAIN="id=gain,..." (DMC4SE movies: port 1) */\n        const char *list=getenv("GOW3_AUDIO_PORT_GAIN");\n        while (list && *list) {\n            char *end=NULL; long pid=strtol(list,&end,10);\n            if (!end || *end!=\'=\') break;\n            double g=strtod(end+1,&end);\n            if (pid==id && g>0) p->extra_gain*=(float)g;\n            if (!end || *end!=\',\') break;\n            list=end+1;\n        }\n    }\n    fprintf(stderr,"Audio: port %d type %d, %d ch %s, gain %.2f\\n",id,type,p->channels,\n')]),
    ('gpu/shadps4/video_core/texture_cache/aliasing.cpp', 'dmc4-android-onedim-alias', [
        ('namespace VideoCore {\n',
         '#include "video_core/amdgpu/resource.h" // dmc4-android-onedim-alias\n'
         'namespace VideoCore {\n\n'
         '// dmc4-android-onedim-alias: a 1D image and a 2D image at the same address are the same\n'
         '// memory on the PS4; their first row can be copied either way (height 1).\n'
         'static bool Dmc4OneDimPair(const ImageInfo& a, const ImageInfo& b) {\n'
         '    const auto one = [](const ImageInfo& i) {\n'
         '        return i.type == AmdGpu::ImageType::Color1D && i.size.height == 1 && i.size.depth == 1;\n'
         '    };\n'
         '    const auto two = [](const ImageInfo& i) { return i.type == AmdGpu::ImageType::Color2D; };\n'
         '    return (one(a) && two(b)) || (two(a) && one(b));\n'
         '}\n'),
        ('        src.type == dst.type && src.pitch == dst.pitch && src.tile_mode == dst.tile_mode &&\n',
         '        (src.type == dst.type || Dmc4OneDimPair(src, dst)) && src.pitch == dst.pitch &&\n'
         '        src.tile_mode == dst.tile_mode &&\n'),
    ]),
    ('gpu/shadps4/video_core/texture_cache/texture_cache.cpp', 'dmc4-android-onedim', [
        ('        if (!IsVulkanFormatCompatible(cache_image.info.pixel_format, info.pixel_format) ||\n'
         '            (cache_image.info.type != info.type && info.size != Extent3D{1, 1, 1})) {\n',
         '        // dmc4-android-onedim: a 1D view of a 2D image (or the reverse) is invalid Vulkan.\n'
         '        if (Dmc4OneDim(cache_image.info.type) != Dmc4OneDim(info.type)) {\n'
         '            continue;\n'
         '        }\n'
         '        if (!IsVulkanFormatCompatible(cache_image.info.pixel_format, info.pixel_format) ||\n'
         '            (cache_image.info.type != info.type && info.size != Extent3D{1, 1, 1})) {\n'),
        ('            // Cannot reuse this image as we need the exact requested format.\n'
         '            image_id = {};\n'
         '        }',
         '            // Cannot reuse this image as we need the exact requested format.\n'
         '            image_id = {};\n'
         '        } else if (Dmc4OneDim(image_resolved.info.type) != Dmc4OneDim(info.type)) {\n'
         '            // dmc4-android-onedim: 1D and 2D images cannot view each other: an own image.\n'
         '            static bool logged = false;\n'
         '            if (!logged) {\n'
         '                logged = true;\n'
         '                std::printf("Texture cache: a %s texture at %#llx overlaps a %s image; it gets its own image\\n",\n'
         '                            Dmc4OneDim(info.type) ? "1D" : "2D", (unsigned long long)info.guest_address,\n'
         '                            Dmc4OneDim(image_resolved.info.type) ? "1D" : "2D");\n'
         '            }\n'
         '            image_id = {};\n'
         '        }'),
        ('ImageId TextureCache::FindImage(',
         '// dmc4-android-onedim: 1D image types (1D views need 1D images).\n'
         'static bool Dmc4OneDim(AmdGpu::ImageType type) {\n'
         '    return type == AmdGpu::ImageType::Color1D || type == AmdGpu::ImageType::Color1DArray;\n'
         '}\n\n'
         'ImageId TextureCache::FindImage('),
    ]),
    ('gpu/shadps4/video_core/renderer_vulkan/vk_presenter.cpp', 'dmc4-android-swizzle', [
        ('#include "common/debug.h"\n', '#include "common/debug.h"\n#include <cstdlib> // dmc4-android-swizzle\n'),
        ('        image_view = *image.FindView(view_info).image_view;\n',
         '        // dmc4-android-swizzle: a B8G8R8A8 view of an R8G8B8A8 image (or the reverse) is read in\n'
         '        // the image\'s own order with red and blue swapped in the mapping: the same picture,\n'
         '        // without a channel-order reinterpretation (Turnip v27 swaps red and blue on it).\n'
         '        auto present_view = view_info;\n'
         '        {\n'
         '            static const bool swizzle = [] {\n'
         '                const char* v = std::getenv("GOW3_PRESENT_SWIZZLE");\n'
         '                return !(v && v[0] == \'0\');\n'
         '            }();\n'
         '            using F = vk::Format;\n'
         '            const F native = image.info.pixel_format, wanted = present_view.format;\n'
         '            const bool img_rgba = native == F::eR8G8B8A8Unorm || native == F::eR8G8B8A8Srgb;\n'
         '            const bool img_bgra = native == F::eB8G8R8A8Unorm || native == F::eB8G8R8A8Srgb;\n'
         '            const bool view_rgba = wanted == F::eR8G8B8A8Unorm || wanted == F::eR8G8B8A8Srgb;\n'
         '            const bool view_bgra = wanted == F::eB8G8R8A8Unorm || wanted == F::eB8G8R8A8Srgb;\n'
         '            const bool srgb = wanted == F::eR8G8B8A8Srgb || wanted == F::eB8G8R8A8Srgb;\n'
         '            if (swizzle && ((view_bgra && img_rgba) || (view_rgba && img_bgra))) {\n'
         '                present_view.format = img_rgba ? (srgb ? F::eR8G8B8A8Srgb : F::eR8G8B8A8Unorm)\n'
         '                                               : (srgb ? F::eB8G8R8A8Srgb : F::eB8G8R8A8Unorm);\n'
         '                present_view.mapping.r = vk::ComponentSwizzle::eB;\n'
         '                present_view.mapping.b = vk::ComponentSwizzle::eR;\n'
         '                static bool logged = false;\n'
         '                if (!logged) {\n'
         '                    logged = true;\n'
         '                    std::printf("Present: display %s read as %s with red/blue swapped (was a %s view)\\n",\n'
         '                                vk::to_string(native).c_str(), vk::to_string(present_view.format).c_str(),\n'
         '                                vk::to_string(wanted).c_str());\n'
         '                }\n'
         '            }\n'
         '        }\n'
         '        image_view = *image.FindView(present_view).image_view;\n'),
    ]),
    ('gpu/shadps4/video_core/renderer_vulkan/vk_swapchain_ahb.cpp', 'dmc4-android-ahbswap', [
        ('    surface_format.format = format_props.format;\n',
         '    // dmc4-android-ahbswap: the buffers are R8G8B8A8 in memory (AHARDWAREBUFFER_FORMAT_R8G8B8A8_UNORM).\n'
         '    // Some Turnip builds map them to B8G8R8A8, and the picture came out with red and blue\n'
         '    // swapped. GOW3_AHB_FORMAT=auto (default: B8G8R8A8 -> R8G8B8A8), rgba, bgra or driver.\n'
         '    vk::Format image_format = format_props.format;\n'
         '    {\n'
         '        static const char* mode = std::getenv("GOW3_AHB_FORMAT");\n'
         '        const bool bgra = image_format == vk::Format::eB8G8R8A8Unorm ||\n'
         '                          image_format == vk::Format::eB8G8R8A8Srgb;\n'
         '        if (mode && std::strcmp(mode, "rgba") == 0) {\n'
         '            image_format = vk::Format::eR8G8B8A8Unorm;\n'
         '        } else if (mode && std::strcmp(mode, "bgra") == 0) {\n'
         '            image_format = vk::Format::eB8G8R8A8Unorm;\n'
         '        } else if ((!mode || std::strcmp(mode, "driver") != 0) && bgra) {\n'
         '            image_format = vk::Format::eR8G8B8A8Unorm;\n'
         '        }\n'
         '        static bool logged = false;\n'
         '        if (!logged) {\n'
         '            logged = true;\n'
         '            std::printf("Present: the driver maps the R8G8B8A8 buffers to %s; images use %s "\n'
         '                        "(GOW3_AHB_FORMAT=%s)\\n", vk::to_string(format_props.format).c_str(),\n'
         '                        vk::to_string(image_format).c_str(), mode ? mode : "auto");\n'
         '        }\n'
         '    }\n'
         '    surface_format.format = image_format;\n'),
        ('        .imageType = vk::ImageType::e2D,\n        .format = format_props.format,\n',
         '        .imageType = vk::ImageType::e2D,\n        .format = image_format, // dmc4-android-ahbswap\n'),
        ('        .viewType = vk::ImageViewType::e2D,\n        .format = format_props.format,\n',
         '        .viewType = vk::ImageViewType::e2D,\n        .format = image_format, // dmc4-android-ahbswap\n'),
    ]),
    ('gpu/shim/core/libraries/kernel/threads.h', 'dmc4-android-detach', [
        ('            if (thread.joinable()) thread.detach();\n'
         '        }\n',
         '            // dmc4-android-detach: the detach can fail too (Bionic: EINVAL when another thread\n'
         '            // is joining it at the same time). Then the handle is let go of, never destroyed:\n'
         '            // a joinable std::jthread destroyed here would std::terminate.\n'
         '            if (thread.joinable()) {\n'
         '                try {\n'
         '                    thread.detach();\n'
         '                } catch (const std::system_error&) {\n'
         '                    new std::jthread(std::move(thread));\n'
         '                }\n'
         '            }\n'
         '        }\n'),
    ]),
    (AVP + 'avplayer_impl.cpp', 'dmc4-android-guestcall', [
        ('#include "core/libraries/avplayer/avplayer_impl.h"\n',
         '#include "core/libraries/avplayer/avplayer_impl.h"\n#include "gow3_guest_call.h" // dmc4-android-guestcall\n'),
        ('    const auto allocate = self->m_init_data_original.memory_replacement.allocate;\n'
         '    const auto ptr = self->m_init_data_original.memory_replacement.object_ptr;\n'
         '    return allocate(ptr, alignment, size);\n',
         '    const auto allocate = self->m_init_data_original.memory_replacement.allocate;\n'
         '    const auto ptr = self->m_init_data_original.memory_replacement.object_ptr;\n'
         '    return Gow3GuestCall<void*>(allocate, ptr, alignment, size);\n'),
        ('    const auto deallocate = self->m_init_data_original.memory_replacement.deallocate;\n'
         '    const auto ptr = self->m_init_data_original.memory_replacement.object_ptr;\n'
         '    return deallocate(ptr, memory);\n',
         '    const auto deallocate = self->m_init_data_original.memory_replacement.deallocate;\n'
         '    const auto ptr = self->m_init_data_original.memory_replacement.object_ptr;\n'
         '    return Gow3GuestCall(deallocate, ptr, memory);\n'),
        ('    const auto allocate = self->m_init_data_original.memory_replacement.allocate_texture;\n'
         '    const auto ptr = self->m_init_data_original.memory_replacement.object_ptr;\n'
         '    return allocate(ptr, alignment, size);\n',
         '    const auto allocate = self->m_init_data_original.memory_replacement.allocate_texture;\n'
         '    const auto ptr = self->m_init_data_original.memory_replacement.object_ptr;\n'
         '    return Gow3GuestCall<void*>(allocate, ptr, alignment, size);\n'),
        ('    const auto deallocate = self->m_init_data_original.memory_replacement.deallocate_texture;\n'
         '    const auto ptr = self->m_init_data_original.memory_replacement.object_ptr;\n'
         '    return deallocate(ptr, memory);\n',
         '    const auto deallocate = self->m_init_data_original.memory_replacement.deallocate_texture;\n'
         '    const auto ptr = self->m_init_data_original.memory_replacement.object_ptr;\n'
         '    return Gow3GuestCall(deallocate, ptr, memory);\n'),
        ('    return open(ptr, filename);\n', '    return Gow3GuestCall<int>(open, ptr, filename);\n'),
        ('    return close(ptr);\n', '    return Gow3GuestCall<int>(close, ptr);\n'),
        ('    return read_offset(ptr, buffer, position, length);\n',
         '    return Gow3GuestCall<int>(read_offset, ptr, buffer, position, length);\n'),
        ('    return size(ptr);\n', '    return Gow3GuestCall<u64>(size, ptr);\n'),
    ]),
    (AVP + 'avplayer_state.cpp', 'dmc4-android-guestcall', [
        ('#include "core/libraries/avplayer/avplayer_state.h"\n',
         '#include "core/libraries/avplayer/avplayer_state.h"\n#include "gow3_guest_call.h" // dmc4-android-guestcall\n'),
        ('    const auto callback = self->m_event_replacement.event_callback;\n'
         '    const auto ptr = self->m_event_replacement.object_ptr;\n'
         '    if (callback != nullptr) {\n'
         '        callback(ptr, event_id, 0, event_data);\n',
         '    const auto callback = self->m_event_replacement.event_callback;\n'
         '    const auto ptr = self->m_event_replacement.object_ptr;\n'
         '    if (callback != nullptr) {\n'
         '        Gow3GuestCall(callback, ptr, event_id, 0, event_data); // the game\'s callback\n'),
    ]),
    (VALU, 'dmc4-android-legacy', [
        ('    case Opcode::V_MAC_LEGACY_F32:\n        return V_MAC_F32(inst);\n',
         '    case Opcode::V_MAC_LEGACY_F32: // dmc4-android-legacy\n        return V_MAC_LEGACY_F32(inst);\n'),
        ('    case Opcode::V_MAD_LEGACY_F32:\n        return V_MAD_F32(inst);\n',
         '    case Opcode::V_MAD_LEGACY_F32: // dmc4-android-legacy\n        return V_MAD_LEGACY_F32(inst);\n'),
        ('void Translator::V_MUL_I32_I24(const GcnInst& inst, bool is_signed) {\n',
         '// dmc4-android-legacy: the multiply of V_MAC_LEGACY_F32 / V_MAD_LEGACY_F32 follows the same\n'
         '// rule as V_MUL_LEGACY_F32 (a zero source gives +0.0 even against Inf or NaN).\n'
         'static IR::F32 LegacyMul(IR::IREmitter& ir, const IR::F32& src0, const IR::F32& src1) {\n'
         '    const IR::F32 zero{ir.Imm32(0.0f)};\n'
         '    const IR::U1 either_zero{ir.LogicalOr(ir.FPEqual(src0, zero), ir.FPEqual(src1, zero))};\n'
         '    return IR::F32{ir.Select(either_zero, zero, ir.FPMul(src0, src1))};\n'
         '}\n\n'
         'void Translator::V_MAC_LEGACY_F32(const GcnInst& inst) {\n'
         '    const IR::F32 src0{GetSrc<IR::F32>(inst.src[0])};\n'
         '    const IR::F32 src1{GetSrc<IR::F32>(inst.src[1])};\n'
         '    const IR::F32 dst0{GetSrc<IR::F32>(inst.dst[0])};\n'
         '    SetDst(inst.dst[0], ir.FPAdd(LegacyMul(ir, src0, src1), dst0));\n'
         '}\n\n'
         'void Translator::V_MAD_LEGACY_F32(const GcnInst& inst) {\n'
         '    const IR::F32 src0{GetSrc<IR::F32>(inst.src[0])};\n'
         '    const IR::F32 src1{GetSrc<IR::F32>(inst.src[1])};\n'
         '    const IR::F32 src2{GetSrc<IR::F32>(inst.src[2])};\n'
         '    SetDst(inst.dst[0], ir.FPAdd(LegacyMul(ir, src0, src1), src2));\n'
         '}\n\n'
         'void Translator::V_MUL_I32_I24(const GcnInst& inst, bool is_signed) {\n'),
    ]),
    (TRANSLATE_H, 'dmc4-android-legacy', [
        ('    void V_MUL_LEGACY_F32(const GcnInst& inst);\n',
         '    void V_MUL_LEGACY_F32(const GcnInst& inst);\n'
         '    void V_MAC_LEGACY_F32(const GcnInst& inst); // dmc4-android-legacy\n'
         '    void V_MAD_LEGACY_F32(const GcnInst& inst);\n'),
    ]),
    (GETSET, 'dmc4-android-nanguard', [
        ('#include <magic_enum/magic_enum.hpp>\n',
         '#include <magic_enum/magic_enum.hpp>\n#include <cstdlib> // dmc4-android-nanguard\n'),
        ('    if (IR::IsMrt(attr)) {\n'
         '        const u32 index{u32(attr) - u32(IR::Attribute::RenderTarget0)};\n'
         '        const auto& info{ctx.frag_outputs.at(index)};\n'
         '        if (info.num_components == 1) {\n'
         '            return op_store(info.id);\n',
         '    if (IR::IsMrt(attr)) {\n'
         '        const u32 index{u32(attr) - u32(IR::Attribute::RenderTarget0)};\n'
         '        const auto& info{ctx.frag_outputs.at(index)};\n'
         '        // dmc4-android-nanguard: GOW3_NAN_GUARD=1 writes 0 for a NaN float colour component, so\n'
         '        // one bad pixel cannot spread over the screen through bloom; 2 also clamps to +-65504.\n'
         '        static const int nan_guard = [] {\n'
         '            const char* v = std::getenv("GOW3_NAN_GUARD");\n'
         '            return v ? std::atoi(v) : 0;\n'
         '        }();\n'
         '        if (nan_guard > 0 && !info.is_integer) {\n'
         '            value = ctx.OpSelect(ctx.F32[1], ctx.OpIsNan(ctx.U1[1], value), ctx.ConstF32(0.0f),\n'
         '                                 value);\n'
         '            if (nan_guard > 1) {\n'
         '                value = ctx.OpFClamp(ctx.F32[1], value, ctx.ConstF32(-65504.0f),\n'
         '                                     ctx.ConstF32(65504.0f));\n'
         '            }\n'
         '        }\n'
         '        if (info.num_components == 1) {\n'
         '            return op_store(info.id);\n'),
    ]),
]


def read(path):
    raw = path.read_bytes()
    return raw.decode('utf-8'), b'\r\n' in raw


def write(path, text, crlf):
    if crlf:
        text = text.replace('\r\n', '\n').replace('\n', '\r\n')
    path.write_bytes(text.encode('utf-8'))


def replace_once(text, old, new, what):
    norm = text.replace('\r\n', '\n')
    if norm.count(old) != 1:
        sys.exit(f'STOP: {what}: anchor found {norm.count(old)}x (expected 1). Run wa_android_patch.py first?')
    return norm.replace(old, new)


def main():
    src = ROOT / 'src'
    if not (src / 'runtime_wa.c').exists():
        sys.exit('STOP: run from dmc_android after wa_android_patch.py (src/runtime_wa.c not found)')
    (src / 'runtime_dmc4.c').write_text(RUNTIME_DMC4_C, encoding='utf-8')
    print('src/runtime_dmc4.c: written')

    path = src / 'runtime.c'
    text, crlf = read(path)
    if 'dmc4-android' in text:
        print('src/runtime.c: already patched')
    else:
        text = replace_once(text, DECL_OLD, DECL_NEW, 'runtime.c declaration')
        text = replace_once(text, TAIL_OLD, TAIL_NEW, 'runtime.c resolver chain')
        write(path, text, crlf)
        print('src/runtime.c: patched')

    path = src / 'import_names.inc'
    text, crlf = read(path)
    norm = text.replace('\r\n', '\n')
    missing = [line for line in INC_LINES if line not in norm]
    if missing:
        write(path, norm.rstrip('\n') + '\n' + '\n'.join(missing) + '\n', crlf)
        print(f'src/import_names.inc: {len(missing)} lines added')
    else:
        print('src/import_names.inc: already patched')

    (src / 'runtime_ngs2.c').write_text(RUNTIME_NGS2_C, encoding='utf-8')
    print('src/runtime_ngs2.c: written')
    path = src / 'runtime.c'
    text, crlf = read(path)
    if 'dmc4-android-ngs2' in text:
        print('src/runtime.c (Ngs2): already patched')
    else:
        text = replace_once(text, NGS2_DECL_OLD, NGS2_DECL_NEW, 'runtime.c Ngs2 declaration')
        text = replace_once(text, NGS2_CALL_OLD, NGS2_CALL_NEW, 'runtime.c Ngs2 resolver')
        write(path, text, crlf)
        print('src/runtime.c (Ngs2): patched')
    path = src / 'import_names.inc'
    text, crlf = read(path)
    norm = text.replace('\r\n', '\n')
    missing = [line for line in NGS2_INC_LINES if line not in norm]
    if missing:
        write(path, norm.rstrip('\n') + '\n' + '\n'.join(missing) + '\n', crlf)
        print(f'src/import_names.inc (Ngs2): {len(missing)} lines added')

    path = ROOT / BIONIC
    if path.exists():
        text, crlf = read(path)
        if 'dmc4-android-bionic' in text:
            print(f'{BIONIC}: already patched')
        else:
            text = replace_once(text, BIONIC_SETTING, BIONIC_BLOCK + BIONIC_SETTING, 'run-bionic.sh settings')
            text = replace_once(text, BIONIC_RES_OLD, BIONIC_RES_NEW, 'run-bionic.sh render res')
            write(path, text, crlf)
            print(f'{BIONIC}: patched')

    path = ROOT / BIONIC
    if path.exists():
        text, crlf = read(path)
        if 'dmc4-android-reso' in text:
            print(f'{BIONIC} (resolution): already patched')
        else:
            write(path, replace_once(text, BIONIC_RESO_OLD, BIONIC_RESO_NEW, 'run-bionic.sh resolution'), crlf)
            print(f'{BIONIC} (resolution): patched')

    path = ROOT / BIONIC
    if path.exists():
        text, crlf = read(path)
        if 'dmc4-android-mem' in text:
            print(f'{BIONIC} (memory): already patched')
        else:
            write(path, replace_once(text, BIONIC_RESO_OLD, BIONIC_MEM_NEW, 'run-bionic.sh memory'), crlf)
            print(f'{BIONIC} (memory): patched')

    path = ROOT / BIONIC
    if path.exists():
        text, crlf = read(path)
        if 'dmc4-android-fit' in text:
            print(f'{BIONIC} (fit): already patched')
        else:
            write(path, replace_once(text, BIONIC_RESO_OLD, BIONIC_FIT_NEW, 'run-bionic.sh fit'), crlf)
            print(f'{BIONIC} (fit): patched')

    path = ROOT / BIONIC
    if path.exists():
        text, crlf = read(path)
        if 'dmc4-android-movie:' in text:
            print(f'{BIONIC} (movie): already patched')
        else:
            write(path, replace_once(text, BIONIC_RESO_OLD, BIONIC_MOVIE_NEW, 'run-bionic.sh movie'), crlf)
            print(f'{BIONIC} (movie): patched')

    path = ROOT / GUEST_CALL_H
    if not path.exists() or path.read_text(encoding='utf-8') != GUEST_CALL_SRC:
        path.write_text(GUEST_CALL_SRC, encoding='utf-8')
        print(f'{GUEST_CALL_H}: written')

    for rel, marker, edits in GPU_EDITS:
        path = ROOT / rel
        if not path.exists():
            sys.exit(f'STOP: {rel} not found (run from the dmc_android folder)')
        text, crlf = read(path)
        if marker in text:
            print(f'{rel}: already patched')
            continue
        for old, new in edits:
            norm = text.replace('\r\n', '\n')
            if old.startswith('ALL:'):  # every occurrence (at least one)
                old = old[4:]
                if norm.count(old) < 1:
                    sys.exit(f'STOP: {rel}: anchor not found')
            elif norm.count(old) != 1:
                sys.exit(f'STOP: {rel}: anchor found {norm.count(old)}x (expected 1)')
            text = norm.replace(old, new)
        write(path, text, crlf)
        print(f'{rel}: patched')


if __name__ == '__main__':
    main()

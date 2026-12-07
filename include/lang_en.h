// English texts (default language).
#pragma once
#include "i18n_strings.h"

namespace i18n {

inline const Strings EN_STRINGS = {
    .radios = "Radios",
    .settings = "Settings",
    .volume = "Volume",
    .brightness = "Brightness",
    .sleep_when_stopped = "Sleep when stopped",
    .never = "Never",
    .language = "Language",
    .stations_fmt = "%d stations",
    .volume_after_ad = "Adjustable after the ad",
    .volume_range_fmt = "From %d to %d %%",
    .muted = "Muted",
    .muted_fmt = "Muted · %d %%",
    .wifi_lost = "Wi-Fi lost",
    .ha_unreachable = "Home Assistant unreachable",
    .ha_unreachable_detail_fmt = "Wi-Fi works but Home Assistant does not answer (%s). Retrying automatically.",
    .reconnecting_detail = "Reconnecting. If the network changed, connect a phone to the \"SenseCAP Radio\" "
                           "Wi-Fi to pick another one.",
    .hint_loading = "Loading…",
    .hint_ad = "Volume lowered · back within 45 s",
    .hint_stopped = "Stopped",
    .hint_no_title = "No title announced",
    .status_loading = "Connecting to the stream",
    .status_stopped = "Stopped · tap to restart",
    .status_ad = "Ad",
    .status_live = "Live",
    .error_unreachable = "Station unreachable",
};

}  // namespace i18n

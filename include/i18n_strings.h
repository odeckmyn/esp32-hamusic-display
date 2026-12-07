// Every text the firmware shows. One instance per language: lang_en.h, lang_fr.h.
// To add a language: copy lang_en.h, translate it, add it to i18n.h and to the settings screen.
#pragma once

namespace i18n {

struct Strings {
  // Screen titles and settings
  const char *radios;
  const char *settings;
  const char *volume;
  const char *brightness;
  const char *sleep_when_stopped;
  const char *never;
  const char *language;
  // Grid and volume
  const char *stations_fmt;        // "%d stations"
  const char *volume_after_ad;
  const char *volume_range_fmt;    // "From %d to %d %%"
  const char *muted;               // badge shown while the sound is cut
  const char *muted_fmt;           // "Muted · %d %%" under the volume slider
  // Connection screen
  const char *wifi_lost;
  const char *ha_unreachable;
  const char *ha_unreachable_detail_fmt;  // %s = Home Assistant address
  const char *reconnecting_detail;
  // Contract v2 codes sent by the integration (field "hint", line 2)
  const char *hint_loading;
  const char *hint_ad;
  const char *hint_stopped;
  const char *hint_no_title;
  // Field "status"
  const char *status_loading;
  const char *status_stopped;
  const char *status_ad;
  const char *status_live;
  // Field "error"
  const char *error_unreachable;
};

}  // namespace i18n

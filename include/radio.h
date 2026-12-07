// Display helpers for the music screen, and the two documents received from Home Assistant.
// Rationale: the document structure and these conversions cannot be expressed in YAML;
// grouping them here avoids copying them into several lambdas. All the logic (choice of
// texts, images, commands) is done in HA by the esp32_hamusic_display integration.
#pragma once

#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <string>
#include <vector>

namespace radio {

// Document format version understood by this firmware
static const int DOC_VERSION = 2;

// Document of sensor.hamusic_now (`doc` attribute), applied all at once
struct NowDoc {
  bool valid = false;
  long rev = -1;
  std::string state = "off";   // playing, paused, buffering, loading, idle, off, unavailable
  std::string kind = "radio";  // radio or track
  std::string context, title, artist, hint, status, error;  // hint/status/error: codes (contract v2)
  bool live = false, ad = false;
  double ad_until = NAN;
  std::string cover, logo, badge;  // paths served by HA ("" if none)
  uint32_t bg = 0x333333, fg = 0xFFFFFF;
  double duration = NAN, position = NAN, position_at = NAN;
  double volume = NAN, volume_min = 0, volume_max = 1;
  std::string preset;              // id of the current station
  bool can_play_pause = true, can_next = false, can_previous = false, can_volume = false;
  bool can_like = false;           // heart shown (Spotify connected, track found)
  bool liked = false;              // in the Spotify Liked Songs
  bool can_mute = false;
  bool muted = false;              // sound cut: explicit badge on every screen

  bool playing() const { return state == "playing"; }
  bool loading() const { return state == "loading"; }
  bool stopped() const { return state != "playing" && state != "loading" && state != "buffering"; }
};

// A station of the grid (document of sensor.hamusic_presets)
struct Preset {
  std::string id, name, tile;
  uint32_t bg = 0x333333, fg = 0xFFFFFF;
};

// Last valid document of sensor.hamusic_now, and the grid stations in order
inline NowDoc &now() {
  static NowDoc doc;
  return doc;
}
inline std::vector<Preset> &presets() {
  static std::vector<Preset> list;
  return list;
}

// Path served by HA -> full URL ("" stays "")
inline std::string url(const std::string &base, const std::string &path) {
  if (path.empty() || path.rfind("http://", 0) == 0 || path.rfind("https://", 0) == 0)
    return path;
  return base + path;
}

inline std::string mmss(double seconds) {
  if (std::isnan(seconds) || seconds < 0)
    seconds = 0;
  int s = static_cast<int>(seconds);
  char buf[16];
  std::snprintf(buf, sizeof(buf), "%d:%02d", s / 60, s % 60);
  return buf;
}

// "#E2007A" -> 0xE2007A; fallback value if unreadable.
inline uint32_t parse_color(const std::string &s, uint32_t fallback) {
  if (s.size() != 7 || s[0] != '#')
    return fallback;
  char *end = nullptr;
  unsigned long v = std::strtoul(s.c_str() + 1, &end, 16);
  return (end && *end == '\0') ? static_cast<uint32_t>(v) : fallback;
}

// Readable text color on a given background: black on a light background, white otherwise
inline uint32_t text_on(uint32_t bg) {
  const uint32_t r = (bg >> 16) & 0xFF, g = (bg >> 8) & 0xFF, b = bg & 0xFF;
  return (r * 299 + g * 587 + b * 114) / 1000 > 160 ? 0x000000 : 0xFFFFFF;
}

// Very dark background (black, almost black): the tile would blend into the screen background
inline bool is_dark(uint32_t bg) {
  const uint32_t r = (bg >> 16) & 0xFF, g = (bg >> 8) & 0xFF, b = bg & 0xFF;
  return (r * 299 + g * 587 + b * 114) / 1000 < 40;
}

// Initials (2 words at most): "Radio Meuh" -> "RM", "FIP" -> "FIP", "dublab" -> "D".
// A fully uppercase word of 4 letters or fewer is kept as is.
inline std::string initials(const std::string &name) {
  std::vector<std::string> words;
  std::string w;
  for (char c : name) {
    if (c == ' ' || c == '-' || c == '_') {
      if (!w.empty()) words.push_back(w), w.clear();
    } else {
      w += c;
    }
  }
  if (!w.empty())
    words.push_back(w);
  if (words.empty())
    return "?";
  auto first_char = [](const std::string &s) -> std::string {
    size_t n = 1;
    const unsigned char c = s[0];
    if (c >= 0xF0) n = 4; else if (c >= 0xE0) n = 3; else if (c >= 0xC0) n = 2;
    std::string out = s.substr(0, n);
    if (n == 1 && out[0] >= 'a' && out[0] <= 'z')
      out[0] = char(out[0] - 'a' + 'A');
    return out;
  };
  if (words.size() == 1) {
    const std::string &s = words[0];
    bool upper = s.size() <= 4;
    for (char c : s)
      if (!((c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9'))) upper = false;
    return upper ? s : first_char(s);
  }
  return first_char(words[0]) + first_char(words[1]);
}

}  // namespace radio

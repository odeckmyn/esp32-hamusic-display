// Aides à l'affichage pour l'écran musique, et les deux documents reçus de Home Assistant.
// Justification : la structure des documents et ces conversions ne s'expriment pas en YAML ;
// les regrouper ici évite de les recopier dans plusieurs lambdas. Toute la logique (choix des
// textes, des images, des commandes) est faite dans HA par l'intégration esp32_hamusic_display.
#pragma once

#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <string>
#include <vector>

namespace radio {

// Version du format des documents comprise par ce firmware
static const int DOC_VERSION = 1;

// Document de sensor.hamusic_now (attribut `doc`), appliqué d'un bloc
struct NowDoc {
  bool valid = false;
  long rev = -1;
  std::string state = "off";   // playing, paused, buffering, loading, idle, off, unavailable
  std::string kind = "radio";  // radio ou track
  std::string context, title, artist, status, error;
  bool live = false, ad = false;
  double ad_until = NAN;
  std::string cover, logo, badge;  // chemins servis par HA ("" si aucun)
  uint32_t bg = 0x333333, fg = 0xFFFFFF;
  double duration = NAN, position = NAN, position_at = NAN;
  double volume = NAN, volume_min = 0, volume_max = 1;
  std::string preset;              // identifiant de la station en cours
  bool can_play_pause = true, can_next = false, can_previous = false, can_volume = false;

  bool playing() const { return state == "playing"; }
  bool loading() const { return state == "loading"; }
  bool stopped() const { return state != "playing" && state != "loading" && state != "buffering"; }
};

// Une station de la grille (document de sensor.hamusic_presets)
struct Preset {
  std::string id, name, tile;
  uint32_t bg = 0x333333, fg = 0xFFFFFF;
};

// Dernier document valide de sensor.hamusic_now, et stations de la grille dans l'ordre
inline NowDoc &now() {
  static NowDoc doc;
  return doc;
}
inline std::vector<Preset> &presets() {
  static std::vector<Preset> list;
  return list;
}

// Chemin servi par HA -> URL complète ("" reste "")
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

// "#E2007A" -> 0xE2007A ; valeur par défaut si illisible.
inline uint32_t parse_color(const std::string &s, uint32_t fallback) {
  if (s.size() != 7 || s[0] != '#')
    return fallback;
  char *end = nullptr;
  unsigned long v = std::strtoul(s.c_str() + 1, &end, 16);
  return (end && *end == '\0') ? static_cast<uint32_t>(v) : fallback;
}

// Couleur de texte lisible sur un fond donné : noir sur fond clair, blanc sinon
inline uint32_t text_on(uint32_t bg) {
  const uint32_t r = (bg >> 16) & 0xFF, g = (bg >> 8) & 0xFF, b = bg & 0xFF;
  return (r * 299 + g * 587 + b * 114) / 1000 > 160 ? 0x000000 : 0xFFFFFF;
}

// Fond très sombre (noir, presque noir) : la case se confondrait avec le fond de l'écran
inline bool is_dark(uint32_t bg) {
  const uint32_t r = (bg >> 16) & 0xFF, g = (bg >> 8) & 0xFF, b = bg & 0xFF;
  return (r * 299 + g * 587 + b * 114) / 1000 < 40;
}

// Initiales (2 mots au plus) : "Radio Meuh" -> "RM", "FIP" -> "FIP", "dublab" -> "D".
// Un mot entièrement en majuscules de 4 lettres au plus est gardé tel quel.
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

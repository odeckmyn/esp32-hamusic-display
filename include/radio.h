// Fonctions utilitaires sans état pour l'écran radio.
// Justification : ces conversions (liste Python, date ISO, slug) ne s'expriment pas en YAML,
// et les regrouper ici évite de les recopier dans plusieurs lambdas.
#pragma once

#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <map>
#include <string>
#include <vector>

namespace radio {

// Home Assistant envoie un attribut liste sous forme de texte : "['FIP', 'Radio Meuh', \"L'été\"]".
inline std::vector<std::string> parse_list(const std::string &s) {
  std::vector<std::string> out;
  size_t i = 0;
  while (i < s.size()) {
    char q = s[i];
    if (q == '\'' || q == '"') {
      std::string cur;
      i++;
      while (i < s.size() && s[i] != q) {
        if (s[i] == '\\' && i + 1 < s.size())
          i++;
        cur += s[i];
        i++;
      }
      out.push_back(cur);
    }
    i++;
  }
  return out;
}

// "Le Mellotron" -> "le_mellotron" (caractères non ASCII ignorés).
inline std::string slug(const std::string &name) {
  std::string out;
  for (unsigned char c : name) {
    if (c >= 'A' && c <= 'Z')
      out += char(c - 'A' + 'a');
    else if ((c >= 'a' && c <= 'z') || (c >= '0' && c <= '9'))
      out += char(c);
    else if ((c == ' ' || c == '-' || c == '_') && !out.empty() && out.back() != '_')
      out += '_';
  }
  while (!out.empty() && out.back() == '_')
    out.pop_back();
  return out;
}

// Jours depuis 1970-01-01 (algorithme de H. Hinnant).
inline int64_t days_from_civil(int64_t y, unsigned m, unsigned d) {
  y -= m <= 2;
  const int64_t era = (y >= 0 ? y : y - 399) / 400;
  const unsigned yoe = static_cast<unsigned>(y - era * 400);
  const unsigned doy = (153 * (m + (m > 2 ? -3 : 9)) + 2) / 5 + d - 1;
  const unsigned doe = yoe * 365 + yoe / 4 - yoe / 100 + doy;
  return era * 146097 + static_cast<int64_t>(doe) - 719468;
}

// "2026-12-05 21:34:12.123456+00:00" ou "2026-12-05T21:34:12+01:00" -> secondes Unix. NAN si illisible.
inline double parse_iso(const std::string &s) {
  int y, mo, d, h, mi;
  double sec;
  if (std::sscanf(s.c_str(), "%d-%d-%d%*c%d:%d:%lf", &y, &mo, &d, &h, &mi, &sec) != 6)
    return NAN;
  double t = days_from_civil(y, mo, d) * 86400.0 + h * 3600.0 + mi * 60.0 + sec;
  size_t p = s.find_last_of("+-");
  if (p != std::string::npos && p > 10) {
    int oh = 0, om = 0;
    if (std::sscanf(s.c_str() + p + 1, "%d:%d", &oh, &om) >= 1) {
      int off = oh * 3600 + om * 60;
      t -= (s[p] == '+') ? off : -off;
    }
  }
  return t;
}

inline std::string mmss(double seconds) {
  if (std::isnan(seconds) || seconds < 0)
    seconds = 0;
  int s = static_cast<int>(seconds);
  char buf[16];
  std::snprintf(buf, sizeof(buf), "%d:%02d", s / 60, s % 60);
  return buf;
}

// entity_picture relative ("/api/media_player_proxy/...") -> URL complète.
inline std::string full_url(const std::string &base, const std::string &pic) {
  if (pic.rfind("http://", 0) == 0 || pic.rfind("https://", 0) == 0)
    return pic;
  return base + pic;
}

// "#E2007A" -> 0xE2007A ; valeur par défaut si illisible.
inline uint32_t parse_color(const std::string &s, uint32_t fallback) {
  if (s.size() != 7 || s[0] != '#')
    return fallback;
  char *end = nullptr;
  unsigned long v = std::strtoul(s.c_str() + 1, &end, 16);
  return (end && *end == '\0') ? static_cast<uint32_t>(v) : fallback;
}

// URL du logo d'une station. Dans `logos` (lu dans stations.json), une valeur vide veut dire
// « pas de logo connu » : on renvoie "" et l'écran affiche une tuile de repli.
// Station absente de stations.json : on tente <slug>.png. `rev` change à chaque synchronisation
// côté HA ; il est ajouté à l'URL pour forcer le rechargement des logos mis à jour.
inline std::string logo_url(const std::map<std::string, std::string> &logos, const std::string &name,
                            const std::string &base, const std::string &rev) {
  if (name.empty())
    return "";
  auto it = logos.find(name);
  const std::string file = it != logos.end() ? it->second : slug(name) + ".png";
  if (file.empty())
    return "";
  std::string url = base + "/" + file;
  if (!rev.empty())
    url += "?v=" + slug(rev);
  return url;
}

// Couleur stable tirée du nom, pour les stations sans fond défini (palette sombre et mate).
// Couleur de texte lisible sur un fond donné : noir sur fond clair, blanc sinon
inline uint32_t text_on(uint32_t bg) {
  const uint32_t r = (bg >> 16) & 0xFF, g = (bg >> 8) & 0xFF, b = bg & 0xFF;
  return (r * 299 + g * 587 + b * 114) / 1000 > 160 ? 0x000000 : 0xFFFFFF;
}

inline uint32_t name_color(const std::string &name) {
  static const uint32_t palette[] = {0x2E4A62, 0x5B3A6E, 0x6E3A3A, 0x2F5E4E,
                                     0x6B5426, 0x3A4A7A, 0x5E2F4F, 0x36565E};
  uint32_t h = 2166136261u;  // FNV-1a
  for (unsigned char c : name)
    h = (h ^ c) * 16777619u;
  h ^= h >> 16;  // mélange les bits hauts, sinon les noms se regroupent sur peu de couleurs
  return palette[h % (sizeof(palette) / sizeof(palette[0]))];
}

// Fond d'une station : valeur de stations.json, sinon couleur tirée du nom.
inline uint32_t station_color(const std::map<std::string, uint32_t> &bgs, const std::string &name) {
  auto it = bgs.find(name);
  return it != bgs.end() ? it->second : name_color(name);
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

// HA transmet un attribut nul sous forme de texte ("None") : on le traite comme vide.
inline std::string clean(const std::string &s) {
  if (s == "None" || s == "none" || s == "null" || s == "unknown" || s == "unavailable")
    return "";
  return s;
}

// Titre qui n'en est pas un : nom de fichier du flux ("fip-hifi.aac") ou URL,
// que Music Assistant affiche faute de métadonnées.
inline bool is_stream_name(const std::string &t) {
  if (t.rfind("http://", 0) == 0 || t.rfind("https://", 0) == 0)
    return true;
  if (t.find(' ') != std::string::npos)
    return false;
  static const char *const exts[] = {".aac", ".aacp", ".mp3", ".m3u", ".m3u8", ".pls", ".ogg", ".opus", ".flac"};
  for (const char *e : exts) {
    const size_t n = std::char_traits<char>::length(e);
    if (t.size() > n) {
      std::string tail = t.substr(t.size() - n);
      for (auto &c : tail) c = (c >= 'A' && c <= 'Z') ? char(c - 'A' + 'a') : c;
      if (tail == e)
        return true;
    }
  }
  return false;
}

}  // namespace radio

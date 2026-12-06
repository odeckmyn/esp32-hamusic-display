// Display language: current language, texts, and translation of the integration's codes.
#pragma once
#include <string>

#include "i18n_strings.h"
#include "lang_en.h"
#include "lang_fr.h"

namespace i18n {

enum Lang : int { EN = 0, FR = 1 };

inline int &current() {
  static int lang = EN;
  return lang;
}

// "fr" -> FR; anything else -> EN
inline int parse(const std::string &code) { return code == "fr" ? FR : EN; }

inline const Strings &s() { return current() == FR ? FR_STRINGS : EN_STRINGS; }

// Line 2 placeholder ("hint" field); "" when the title is shown. An unknown code is shown as is.
inline std::string hint(const std::string &code) {
  if (code.empty()) return "";
  if (code == "loading") return s().hint_loading;
  if (code == "ad") return s().hint_ad;
  if (code == "stopped") return s().hint_stopped;
  if (code == "no_title") return s().hint_no_title;
  return code;
}

inline std::string error(const std::string &code) {
  if (code == "unreachable") return s().error_unreachable;
  return code;
}

// Status line ("status" field); "error" shows the translated error.
inline std::string status(const std::string &code, const std::string &error_code) {
  if (code.empty()) return "";
  if (code == "loading") return s().status_loading;
  if (code == "stopped") return s().status_stopped;
  if (code == "ad") return s().status_ad;
  if (code == "live") return s().status_live;
  if (code == "error") return error(error_code);
  return code;
}

}  // namespace i18n

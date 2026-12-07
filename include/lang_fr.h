// French texts.
#pragma once
#include "i18n_strings.h"

namespace i18n {

inline const Strings FR_STRINGS = {
    .radios = "Radios",
    .settings = "Réglages",
    .volume = "Volume",
    .brightness = "Luminosité",
    .sleep_when_stopped = "Veille à l'arrêt",
    .never = "Jamais",
    .language = "Langue",
    .stations_fmt = "%d stations",
    .volume_after_ad = "Réglable après la pub",
    .volume_range_fmt = "De %d à %d %%",
    .muted = "Muet",
    .muted_fmt = "Muet · %d %%",
    .wifi_lost = "Wi-Fi perdu",
    .ha_unreachable = "Home Assistant injoignable",
    .ha_unreachable_detail_fmt = "Le Wi-Fi fonctionne mais Home Assistant ne répond pas (%s). Nouvel essai automatique.",
    .reconnecting_detail = "Reconnexion en cours. Si le réseau a changé, connectez un téléphone au Wi-Fi "
                           "« SenseCAP Radio » pour en choisir un autre.",
    .hint_loading = "Chargement…",
    .hint_ad = "Volume réduit · reprise sous 45 s",
    .hint_stopped = "Arrêté",
    .hint_no_title = "Pas de titre annoncé",
    .status_loading = "Connexion au flux",
    .status_stopped = "Arrêté · tap pour relancer",
    .status_ad = "Publicité",
    .status_live = "En direct",
    .error_unreachable = "Station injoignable",
};

}  // namespace i18n

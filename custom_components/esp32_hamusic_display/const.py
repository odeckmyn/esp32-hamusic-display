"""Constantes de l'intégration ESP32 HAMusic Display."""

DOMAIN = "esp32_hamusic_display"

# Options de configuration
CONF_PLAYER = "player"                # lecteur suivi (media_player.salon)
CONF_VOLUME_PLAYERS = "volume_players"  # lecteurs dont on règle le volume (les deux HomePod)
CONF_PRESETS = "presets"              # liste des stations (un input_select)
CONF_PLAY_SCRIPT = "play_script"      # script qui lance la station choisie
CONF_PREROLL = "preroll"              # input_number > 0 pendant la pub d'entrée (facultatif)
CONF_LOGOS_DIR = "logos_dir"          # dossier des logos et de stations.json (synchro actuelle)
CONF_RADIO_FRANCE = "radio_france"    # stations Radio France : « fip=7, france_inter=1 »
CONF_VOLUME_MIN = "volume_min"
CONF_VOLUME_MAX = "volume_max"

DEFAULT_LOGOS_DIR = "www/radio_logos"
DEFAULT_RADIO_FRANCE = "fip=7, france_inter=1"
DEFAULT_VOLUME_MIN = 0.02
DEFAULT_VOLUME_MAX = 0.70

# Délai maximal de l'état « loading » après une demande de lecture
LOADING_TIMEOUT = 25.0

# Actions appelées par l'écran
SERVICE_PLAY_PAUSE = "play_pause"
SERVICE_NEXT = "next"
SERVICE_PREVIOUS = "previous"
SERVICE_PLAY_PRESET = "play_preset"
SERVICE_SET_VOLUME = "set_volume"

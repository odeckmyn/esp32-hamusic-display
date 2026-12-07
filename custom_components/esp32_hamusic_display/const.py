"""Constants of the ESP32 HAMusic Display integration."""

DOMAIN = "esp32_hamusic_display"

# Configuration options
CONF_PLAYER = "player"                # followed player (media_player.salon)
CONF_VOLUME_PLAYERS = "volume_players"  # players whose volume is set (the two HomePods)
CONF_PRESETS = "presets"              # station list (an input_select)
CONF_PLAY_SCRIPT = "play_script"      # script that starts the selected station
CONF_PREROLL = "preroll"              # input_number > 0 during the pre-roll ad (optional)
CONF_LOGOS_DIR = "logos_dir"          # folder of logos and stations.json (current sync)
CONF_RADIO_FRANCE = "radio_france"    # Radio France stations: "fip=7, france_inter=1"
CONF_VOLUME_MIN = "volume_min"
CONF_VOLUME_MAX = "volume_max"

DEFAULT_LOGOS_DIR = "www/radio_logos"
DEFAULT_RADIO_FRANCE = "fip=7, france_inter=1"
DEFAULT_VOLUME_MIN = 0.02
DEFAULT_VOLUME_MAX = 0.70

# Maximum duration of the "loading" state after a play request
LOADING_TIMEOUT = 25.0

# Actions called by the display
SERVICE_PLAY_PAUSE = "play_pause"
SERVICE_NEXT = "next"
SERVICE_PREVIOUS = "previous"
SERVICE_PLAY_PRESET = "play_preset"
SERVICE_SET_VOLUME = "set_volume"
SERVICE_TOGGLE_LIKE = "toggle_like"
SERVICE_TOGGLE_MUTE = "toggle_mute"

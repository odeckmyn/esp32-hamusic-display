"""Display rules (pure functions)."""

from custom_components.esp32_hamusic_display.display import (
    PlayerSnapshot,
    Station,
    build_now,
    clean,
    is_stream_name,
    name_color,
    slug,
    text_on,
)

STATIONS = [Station("FIP", bg="#E2007A"), Station("Radio Meuh", bg="#FFFFFF"), Station("NTS 1")]


def snap(**kw):
    base = dict(state="playing", station="FIP", stations=STATIONS)
    base.update(kw)
    return PlayerSnapshot(**base)


def test_clean():
    assert clean(None) == ""
    assert clean("None") == ""
    assert clean(" unavailable ") == ""
    assert clean("Dolce Vita") == "Dolce Vita"


def test_stream_names():
    assert is_stream_name("fip-hifi.aac")
    assert is_stream_name("http://x/y")
    assert not is_stream_name("Dolce Vita")


def test_colors():
    assert text_on("#FFFFFF") == "#000000"
    assert text_on("#E2007A") == "#FFFFFF"
    assert name_color("NTS 1") == name_color("NTS 1")


def test_radio_with_metadata():
    now = build_now(snap(title="Dolce Vita", artist="Ryan Paris", picture="http://ha/cover.jpg"))
    assert (now.state, now.kind, now.context) == ("playing", "radio", "FIP")
    assert (now.title, now.artist, now.hint, now.status) == ("Dolce Vita", "Ryan Paris", "", "live")
    assert now.live and not now.ad
    assert now.cover == "http://ha/cover.jpg"
    assert (now.bg, now.fg, now.preset) == ("#E2007A", "#FFFFFF", "fip")
    assert now.can == {"play_pause": True, "next": True, "previous": True, "volume": True, "mute": False, "like": False}
    assert not now.muted


def test_stream_name_and_none_hidden():
    now = build_now(snap(title="fip-hifi.aac", artist="None", picture="None"))
    assert (now.title, now.hint) == ("", "no_title")
    assert now.artist == "" and now.cover == ""


def test_artist_equal_to_station_and_junk():
    assert build_now(snap(station="NTS 1", title="Track", artist="NTS 1")).artist == ""
    assert build_now(snap(title="y", artist="C")).hint == "no_title"


def test_extra_metadata_wins():
    now = build_now(snap(title="fip-hifi.aac", extra_title="Dolce Vita", extra_artist="Ryan Paris", extra_cover="c.jpg"))
    assert (now.title, now.artist, now.cover) == ("Dolce Vita", "Ryan Paris", "c.jpg")


def test_ad():
    now = build_now(snap(title="Annonce", artist="X", picture="p.jpg", ad_volume=0.3, ad_since=1000.0))
    assert now.ad and not now.live
    assert (now.title, now.hint, now.status, now.cover, now.ad_until) == ("", "ad", "ad", "", 1045.0)
    assert now.can["volume"] is False


def test_placeholder_title_hidden():
    stations = [Station("FIP", placeholder_title="FIP, la radio")]
    now = build_now(snap(stations=stations, title="FIP, la radio", picture="p.jpg"))
    assert now.hint == "no_title" and now.cover == ""


def test_loading_and_stopped():
    now = build_now(snap(state="playing", loading=True, title="Old", picture="p.jpg"))
    assert (now.state, now.hint, now.status, now.cover) == ("loading", "loading", "loading", "")
    now = build_now(snap(state="idle", title="Old", picture="p.jpg"))
    assert (now.hint, now.status, now.cover, now.live) == ("stopped", "stopped", "", False)
    now = build_now(snap(state="idle", error="unreachable"))
    assert (now.status, now.error) == ("error", "unreachable")
    assert build_now(snap(state="playing", error="unreachable")).error == ""


def test_track():
    now = build_now(snap(title="Song", artist="Band", album="Album", duration=200, position=12, position_at=5.0,
                         can_next_track=True))
    assert (now.kind, now.context, now.status, now.live, now.preset) == ("track", "Album", "", False, "")
    assert (now.duration, now.position, now.position_at) == (200, 12, 5.0)
    assert now.can["next"] and not now.can["previous"]


def test_kind_decided_by_ha():
    # Radio with timed metadata: stays a radio
    assert build_now(snap(title="Song", artist="Band", duration=200, radio_content=True)).kind == "radio"
    # Track without duration: stays a track
    assert build_now(snap(title="Song", artist="Band", radio_content=False)).kind == "track"


def test_slug():
    assert slug("Radio Meuh") == "radio_meuh"
    assert slug("NTS 1") == "nts_1"
    assert slug("France Inter") == "france_inter"
    assert slug("Élan · Café") == "elan_cafe"


def test_unknown_station():
    now = build_now(snap(station="Autre", title="Hello there"))
    assert now.context == "Autre" and now.bg.startswith("#") and now.preset == "autre"


def test_muted():
    now = build_now(snap(title="Dolce Vita", artist="Ryan Paris", muted=True, can_mute=True))
    assert now.muted and now.can["mute"]

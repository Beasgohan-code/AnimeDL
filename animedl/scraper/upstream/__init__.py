"""Fourteen individually registered upstream video scrapers."""
from .video_akai import AnimeKaiWebs
from .video_allanime import AllAnimeWebs
from .video_gogo import GogoAnimeWebs
from .video_hanime import HAnimeTVWebs
from .video_hcity import HentaiCityWebs
from .video_hocean import HentaiOceanWebs
from .video_hsh import HentaiShWebs
from .video_hstream import HStreamWebs
from .video_hverse import HentaverseWebs
from .video_mhmovie import MyHentaiMovieWebs
from .video_ohstuff import OnlyHentaiStuffWebs
from .video_oppai import OppaiStreamWebs
from .video_pahe import AnimePaheWebs
from .video_whentai import WatchHentaiWebs

VIDEO_SOURCES = [
    AnimeKaiWebs,
    AllAnimeWebs,
    GogoAnimeWebs,
    HAnimeTVWebs,
    HentaiCityWebs,
    HentaiOceanWebs,
    HentaiShWebs,
    HStreamWebs,
    HentaverseWebs,
    MyHentaiMovieWebs,
    OnlyHentaiStuffWebs,
    OppaiStreamWebs,
    AnimePaheWebs,
    WatchHentaiWebs,
]
__all__ = ["VIDEO_SOURCES"] + [cls.__name__ for cls in VIDEO_SOURCES]

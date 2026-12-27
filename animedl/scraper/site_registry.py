"""Load every individual anime scraper into one registry."""
from . import anime_sites as core
from . import sites

SITES = {module.site.key: module.site for module in sites.MODULES}
# Apply the live-audit disabled list after every module has registered its
# Site object.  Disabled sources remain in SITES for diagnostics/UI status but
# are skipped by search, series and stream resolution.
for _key, _reason in core.DEAD_SOURCES.items():
    if _key in SITES:
        SITES[_key].enabled = False
        SITES[_key].disabled_reason = _reason
# The shared search/health functions intentionally use this same registry.
core.SITES = SITES
core.PRIORITY = [key for key in core.PRIORITY if key in SITES]

__all__ = ["SITES", "core"]

"""Load every individual anime scraper into one registry."""
from . import anime_sites as core
from . import sites

SITES = {module.site.key: module.site for module in sites.MODULES}
# The shared search/health functions intentionally use this same registry.
core.SITES = SITES
core.PRIORITY = [key for key in core.PRIORITY if key in SITES]

__all__ = ["SITES", "core"]

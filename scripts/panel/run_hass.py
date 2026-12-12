"""Start Home Assistant for the page tests, reachable from this machine only.

Home Assistant resolves names with an mDNS resolver that listens on every
network interface (UDP 5353). The page tests need no name resolution, so this
starter swaps it for the plain resolver of aiohttp; together with
`server_host: 127.0.0.1` nothing listens beyond the loopback interface, and the
desktop firewall has nothing to ask about.

It also shortens one wait of the integration, so the page tests need not sit
through it: how long the gateway must route over a cellular backup it reports
offline before the integration calls that status stuck (two minutes live).

Usage: python -I run_hass.py -c <config dir> [--stale-carried-seconds <s>]
"""

from datetime import timedelta
import sys

import aiohttp

import homeassistant.helpers.aiohttp_client as aiohttp_client


class _LocalResolver(aiohttp.ThreadedResolver):
    """The resolver of aiohttp, closed the way Home Assistant closes its own."""

    async def real_close(self) -> None:
        await self.close()


aiohttp_client._async_make_resolver = lambda hass: _LocalResolver()


def _shorten_stale_wait() -> None:
    """Take the wait from the command line, before Home Assistant reads it."""
    if "--stale-carried-seconds" not in sys.argv:
        return
    at = sys.argv.index("--stale-carried-seconds")
    seconds = int(sys.argv[at + 1])
    del sys.argv[at : at + 2]
    # Home Assistant finds the integration in the configuration's custom_components
    # and imports it once; imported here first, it keeps the shorter wait
    sys.path.insert(0, sys.argv[sys.argv.index("-c") + 1])
    import custom_components.network_plus.coordinator as coordinator

    coordinator.STALE_CARRIED_DELAY = timedelta(seconds=seconds)


_shorten_stale_wait()

from homeassistant.__main__ import main

sys.exit(main())

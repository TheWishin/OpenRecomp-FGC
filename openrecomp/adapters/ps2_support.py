# SPDX-License-Identifier: MIT
"""The PS2 releases use the same controls.ini editor and cleaned report as Tekken 4."""
import os

from .t4_controls import T4Controls
from .t4_support import T4Support


class PS2Support(T4Controls, T4Support):
    support_catalog = "ps2"

    @property
    def support_product(self):
        return self.profile["name"]

    @property
    def support_prefix(self):
        return self.m["id"]

    def _support_build_id(self):
        return self.core.build_id()

    def _support_private(self):
        values = super()._support_private()
        iso = self.s.get("iso")
        if iso:
            values.extend((iso, os.path.basename(iso)))
        return values

    def _support_entry(self, address, listed=None):
        # The same address syntax as T4, but a bare host belongs to this game's port.
        if listed:
            listed = {"port": self.online_port, **listed}
        else:
            host, separator, pin = address.partition("#")
            if ":" not in host.lower().removeprefix("tls://"):
                address = f"{host}:{self.online_port}" + separator + pin
        return super()._support_entry(address, listed)

    def controls_local_setup(self):
        return dict(super().controls_local_setup(), online_hint="@ps2.controls_online")

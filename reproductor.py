"""Donde suena la música: Pear, con su cuenta, si está; si no, Nuclear."""

import pear
from nuclear import Nuclear

MUSICA = pear.PEAR if pear.se_puede() else Nuclear()

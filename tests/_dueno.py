"""Tests that check the owner's own data (his first projects, institutions, routines, ground truth).

They run in the owner's copy (pulso/perfil_dueno.py present) and are skipped in a copy without it: the public
repository and the family edition start empty, so there is nothing of his to check there.
"""
import unittest

from pulso import perfil

requiere_dueno = unittest.skipUnless(perfil.DUENO, "usa los datos del dueño (pulso/perfil_dueno.py)")

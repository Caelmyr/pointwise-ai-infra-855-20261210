import unittest

from motion_codes.application import Workstation
from motion_codes.diagnostics.sample import DEMO_PROBES, codebook


class LocalBench(unittest.TestCase):
    def setUp(self):
        self.desk = Workstation(":memory:")
        self.addCleanup(self.desk.close)
        self.desk.save(codebook("old"))
        self.desk.switch(dict(name="old", epoch=0))

    def package(self, device="w7", name="old"):
        return self.desk.issue(dict(device=device, name=name, probes=DEMO_PROBES))["package"]

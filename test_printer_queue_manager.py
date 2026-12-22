import subprocess
import unittest

from printer_queue_manager import CupsClient


class FakeRunner:
    def __init__(self, responses):
        self.responses = list(responses)
        self.commands = []

    def __call__(self, command):
        self.commands.append(list(command))
        return self.responses.pop(0)


def completed(stdout="", stderr="", returncode=0):
    return subprocess.CompletedProcess([], returncode, stdout, stderr)


class CupsClientTests(unittest.TestCase):
    def test_parses_printers_and_default(self):
        runner = FakeRunner([
            completed("system default destination: Office\n"),
            completed("printer Office is idle. enabled since Monday\nprinter Label disabled since Tuesday\n"),
        ])
        printers = CupsClient(runner).list_printers()
        self.assertEqual([p.name for p in printers], ["Office", "Label"])
        self.assertTrue(printers[0].is_default)
        self.assertFalse(printers[1].is_default)

    def test_parses_jobs(self):
        runner = FakeRunner([completed("Office-42 alice 2048 Mon 22 Dec 2026 10:00:00 HKT\n")])
        jobs = CupsClient(runner).list_jobs()
        self.assertEqual(jobs[0].job_id, "Office-42")
        self.assertEqual(jobs[0].printer, "Office")
        self.assertEqual(jobs[0].size_bytes, 2048)

    def test_cancel_uses_argument_list(self):
        runner = FakeRunner([completed()])
        CupsClient(runner).cancel_job("Office-42")
        self.assertEqual(runner.commands, [["/usr/bin/cancel", "Office-42"]])

    def test_clear_all_printers_omits_destination(self):
        runner = FakeRunner([completed()])
        CupsClient(runner).cancel_all_printers()
        self.assertEqual(runner.commands, [["/usr/bin/cancel", "-a"]])


if __name__ == "__main__":
    unittest.main()

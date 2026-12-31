"""Which program names run in the command line without --cli.

    python -m unittest discover -s tests -v
"""

import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
try:
    import builtins
    builtins.__dict__.setdefault('_', lambda s: s)
    from subsync import cmdargs
except ImportError:         # the app's packages (pysubs2...) aren't installed
    cmdargs = None


@unittest.skipIf(cmdargs is None, "SubSync's packages not installed")
class CmdProgramTest(unittest.TestCase):
    def test_command_line_programs(self):
        for path in [ 'subsync-cmd', 'subsync-echo-cmd', '/opt/subsync/subsync-cmd',
                      os.path.join('dir', 'subsync-cmd.exe'), os.path.join('dir', 'subsync-echo-cmd.exe') ]:
            self.assertTrue(cmdargs.isCmdProgram(path), path)

    def test_window_programs(self):
        for path in [ 'subsync', 'subsync-echo', os.path.join('dir', 'subsync-echo.exe'), 'run.py',
                      os.path.join('subsync-cmd', 'subsync.exe') ]:
            self.assertFalse(cmdargs.isCmdProgram(path), path)


if __name__ == '__main__':
    unittest.main()

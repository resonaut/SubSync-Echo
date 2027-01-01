"""Unit tests for tests/e2e/fetch.py, the film tests' downloads, against a
local server that gets stuck, cuts off, is too slow or can't continue.

    python -m unittest discover -s tests -v
"""

import contextlib
import http.server
import importlib.util
import io
import os
import socketserver
import tempfile
import threading
import time
import unittest

_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'e2e', 'fetch.py')
_spec = importlib.util.spec_from_file_location('e2e_fetch', _path)
fetch = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(fetch)

DATA = bytes(bytearray(i * 7 % 251 for i in range(300000)))
HALF = len(DATA) // 2


class Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
    """Answers each request with the next of plan: ok, stuck, cut, slow or a
    status code."""
    daemon_threads = True

    def __init__(self, plan, ranges=True):
        super().__init__(('127.0.0.1', 0), Handler)
        self.plan, self.ranges = list(plan), ranges
        self.asked = []         # the Range header of each request
        self.over = threading.Event()

    def handle_error(self, request, address):
        pass                    # the client hung up, as it should


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        srv = self.server
        rng = self.headers.get('Range')
        srv.asked.append(rng)
        step = srv.plan.pop(0) if srv.plan else 'ok'
        if isinstance(step, int):
            self.send_error(step)
            return
        start = int(rng[len('bytes='):-1]) if rng and srv.ranges else 0
        body = DATA[start:]
        self.send_response(206 if start else 200)
        if start:
            first = start + 1 if step == 'wrong part' else start
            self.send_header('Content-Range', 'bytes {}-{}/{}'.format(first, len(DATA) - 1, len(DATA)))
        if step != 'no length':
            self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        if step in ('stuck', 'cut'):
            self.wfile.write(body[:HALF])
            self.wfile.flush()
            if step == 'stuck':
                srv.over.wait(10)
        elif step == 'slow':
            for i in range(0, len(body), 100):
                self.wfile.write(body[i:i + 100])
                self.wfile.flush()
                if srv.over.wait(0.02):
                    return
        else:
            self.wfile.write(body)


class FetchTest(unittest.TestCase):
    def run_fetch(self, *plan, **kw):
        self.server = Server(plan, kw.pop('ranges', True))
        threading.Thread(target=self.server.serve_forever, kwargs={ 'poll_interval': 0.02 }, daemon=True).start()
        opts = dict(tries=3, timeout=0.5, window=0.3, minSpeed=50000, pause=0)
        opts.update(kw)
        self.out = io.StringIO()
        with tempfile.TemporaryDirectory() as folder:
            path = os.path.join(folder, 'film.mp4')
            try:
                with contextlib.redirect_stdout(self.out):
                    fetch.fetch('http://127.0.0.1:{}/film'.format(self.server.server_port), path, **opts)
                with open(path, 'rb') as fp:
                    self.assertEqual(fp.read(), DATA)
            finally:
                self.server.over.set()
                self.server.shutdown()
                self.server.server_close()
                # whatever happened, nothing half done is left
                self.assertIn(os.listdir(folder), ([], ['film.mp4']))
                self.left = os.listdir(folder)
        return self.server.asked

    def test_normal_download(self):
        self.assertEqual(self.run_fetch('ok'), [None])

    def test_stuck_download_goes_on_where_it_stopped(self):
        self.assertEqual(self.run_fetch('stuck', 'ok'), [None, 'bytes={}-'.format(HALF)])
        self.assertIn('no data for 0.5 s', self.out.getvalue())

    def test_cut_off_download_goes_on_where_it_stopped(self):
        self.assertEqual(self.run_fetch('cut', 'ok'), [None, 'bytes={}-'.format(HALF)])
        self.assertIn('cut off at {} of {}'.format(HALF, len(DATA)), self.out.getvalue())

    def test_too_slow_download_given_up(self):
        # data keeps arriving, so the timeout alone would never notice
        start = time.monotonic()
        asked = self.run_fetch('slow', 'ok')
        self.assertLess(time.monotonic() - start, 5)
        self.assertEqual(len(asked), 2)
        self.assertIn('too slow', self.out.getvalue())

    def test_server_that_cannot_go_on_starts_over(self):
        self.assertEqual(len(self.run_fetch('cut', 'ok', ranges=False)), 2)

    def test_wrong_part_is_not_used(self):
        asked = self.run_fetch('cut', 'wrong part', 'ok')
        self.assertEqual(asked, [None, 'bytes={}-'.format(HALF), None])

    def test_gives_up_after_the_last_try(self):
        with self.assertRaisesRegex(IOError, r'no data for 0.5 s \(attempt 3 of 3\)'):
            self.run_fetch('stuck', 'stuck', 'stuck', ranges=False)
        self.assertEqual(self.left, [])

    def test_server_error_tried_again(self):
        self.assertEqual(len(self.run_fetch(503, 'ok')), 2)

    def test_missing_file_not_tried_again(self):
        with self.assertRaisesRegex(IOError, '404'):
            self.run_fetch(404, 'ok')
        self.assertEqual(len(self.server.asked), 1)

    def test_size_not_announced(self):
        self.assertEqual(len(self.run_fetch('no length')), 1)


if __name__ == '__main__':
    unittest.main()

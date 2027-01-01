"""Downloads for the film tests: a connection that gets stuck, is far too slow
or is cut off is given up and tried again, going on from where it stopped when
the server allows it. Standard library only.
"""

import http.client
import os
import re
import time
import urllib.error
import urllib.request

USER_AGENT = 'subsync-e2e-test'
TRIES = 5
TIMEOUT = 60            # seconds without any data: stuck
WINDOW = 60             # the speed is checked, and progress shown, this often
MIN_SPEED = 50000       # bytes a second; Sita would take 2.7 hours


def fetch(url, path, tries=TRIES, timeout=TIMEOUT, window=WINDOW, minSpeed=MIN_SPEED, pause=5):
    """Downloads url to path, which appears only once it is complete."""
    print('downloading', url, flush=True)
    part = path + '.part'
    if os.path.exists(part):
        os.remove(part)     # from an earlier run, maybe of another file
    total = None
    for attempt in range(1, tries + 1):
        try:
            total = _attempt(url, part, total, timeout, window, minSpeed)
            os.replace(part, path)
            return
        except (OSError, http.client.HTTPException) as err:
            # a page that doesn't exist won't appear by asking again
            final = isinstance(err, urllib.error.HTTPError) and err.code < 500 and err.code not in (408, 429)
            if isinstance(err, _Cut):
                total = err.total
            if final or attempt == tries:
                if os.path.exists(part):
                    os.remove(part)
                raise IOError('{} could not be downloaded: {} (attempt {} of {})'.format(
                    url, err or type(err).__name__, attempt, tries))
            print('  attempt {} of {} failed after {}: {}; trying again'.format(
                attempt, tries, _mb(_size(part)), err or type(err).__name__), flush=True)
            time.sleep(pause * attempt)


class _Cut(IOError):
    """A download given up part way; total is the whole file's size."""
    def __init__(self, message, total):
        super().__init__(message)
        self.total = total


def _size(path):
    return os.path.getsize(path) if os.path.exists(path) else 0


def _mb(size):
    return '{:.1f} MB'.format(size / 1e6)


def _attempt(url, part, total, timeout, window, minSpeed):
    """Downloads what's missing from part. total is the file's size as an
    earlier attempt learned it, or None. Returns the size, or None when the
    server doesn't say."""
    done = _size(part)
    headers = { 'User-Agent': USER_AGENT }
    if done and total:
        headers['Range'] = 'bytes={}-'.format(done)
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout) as src:
        rng = re.match(r'bytes (\d+)-\d+/(\d+)$', src.headers.get('Content-Range') or '')
        if src.status == 206 and rng and int(rng.group(1)) == done and int(rng.group(2)) == total:
            print('  going on from {}'.format(_mb(done)), flush=True)
        else:
            if src.status == 206:
                # not the part asked for, or the file changed meanwhile
                os.remove(part)
                raise _Cut('the server sent another part than asked for', None)
            done = 0            # the whole file again
            total = int(src.headers.get('Content-Length') or 0) or None
        with open(part, 'ab' if done else 'wb') as dst:
            since, before = time.monotonic(), done
            while True:
                try:
                    # read1 returns what has arrived; read would wait for a
                    # full block, and a slow connection would go unnoticed
                    block = src.read1(1 << 20)
                except OSError as err:
                    raise _Cut('no data for {:g} s'.format(timeout) if 'timed out' in str(err)
                               else str(err) or type(err).__name__, total)
                if not block:
                    break
                dst.write(block)
                done += len(block)
                took = time.monotonic() - since
                if took >= window:
                    speed = (done - before) / took
                    print('  {}{}, {:.0f} kB/s'.format(_mb(done),
                        ' of ' + _mb(total) if total else '', speed / 1e3), flush=True)
                    if speed < minSpeed:
                        raise _Cut('too slow, {:.0f} kB/s'.format(speed / 1e3), total)
                    since, before = time.monotonic(), done
    # a dropped connection can end a download early without an error
    if total and done != total:
        raise _Cut('cut off at {} of {} bytes'.format(done, total), total)
    return total

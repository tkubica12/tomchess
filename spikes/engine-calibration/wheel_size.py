"""Installed size of a wheel without downloading or installing it.

Reads only the ZIP central directory via HTTP range requests (about 1 MB for torch),
which lists the uncompressed size of every file. Used for the CPU-only PyTorch wheels,
which are published only on download.pytorch.org (not an approved package source on
the measuring machine, so nothing is installed from it). Results:
results/torch_cpu_wheel.json.
"""

from __future__ import annotations

import argparse
import io
import urllib.request
import zipfile

from common import RESULTS, write_json

BASE = "https://download.pytorch.org/whl/cpu/"
DEFAULT = [
    "torch-2.15.0%2Bcpu-cp313-cp313-manylinux_2_28_x86_64.whl",
    "torch-2.15.0%2Bcpu-cp313-cp313-win_amd64.whl",
]


class HttpRangeFile(io.RawIOBase):
    def __init__(self, url: str):
        self.url, self.pos, self.fetched = url, 0, 0
        head = urllib.request.urlopen(urllib.request.Request(url, method="HEAD"), timeout=60)
        self.size = int(head.headers["Content-Length"])

    def seekable(self):
        return True

    def readable(self):
        return True

    def tell(self):
        return self.pos

    def seek(self, offset, whence=0):
        self.pos = offset if whence == 0 else self.pos + offset if whence == 1 else self.size + offset
        return self.pos

    def readinto(self, buf):
        n = min(len(buf), self.size - self.pos)
        if n <= 0:
            return 0
        req = urllib.request.Request(self.url, headers={"Range": f"bytes={self.pos}-{self.pos + n - 1}"})
        data = urllib.request.urlopen(req, timeout=60).read()
        buf[:len(data)] = data
        self.pos += len(data)
        self.fetched += len(data)
        return len(data)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("wheels", nargs="*", default=DEFAULT)
    args = ap.parse_args()
    out = {}
    for name in args.wheels:
        f = HttpRangeFile(BASE + name)
        infos = zipfile.ZipFile(io.BufferedReader(f, buffer_size=1 << 20)).infolist()
        largest = max(infos, key=lambda i: i.file_size)
        out[name.replace("%2B", "+")] = {
            "download_mb": round(f.size / 2**20, 1),
            "installed_mb": round(sum(i.file_size for i in infos) / 2**20, 1),
            "files": len(infos),
            "largest_file": [largest.filename, round(largest.file_size / 2**20, 1)],
            "metadata_fetched_mb": round(f.fetched / 2**20, 2),
        }
        print(name, out[name.replace("%2B", "+")])
    write_json(RESULTS / "torch_cpu_wheel.json", out)


if __name__ == "__main__":
    main()

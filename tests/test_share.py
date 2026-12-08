"""LAN share server. Run with: python tests/test_share.py

Binds to loopback only, on a free port.
"""

import json
import os
import sys
import urllib.error
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from apoeditor.share import ShareServer

FAILURES = []


def check(label, condition, detail=""):
    if not condition:
        FAILURES.append(label)
    status = "PASS" if condition else "FAIL"
    print(f"{status}  {label}" + (f"   {detail}" if detail else ""))


def fetch(url, method="GET"):
    request = urllib.request.Request(url, method=method)
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            return response.status, response.read().decode("utf-8")
    except urllib.error.HTTPError as error:
        return error.code, ""


def main():
    share = ShareServer(lifetime=30, host="127.0.0.1")
    share.update("My preset", "Preamp: -3 dB\n", "GraphicEQ: 20 0; 20000 0\n")
    url = share.start()
    try:
        check("URL carries the token", share.token in url and url.endswith("/"), url)
        status, body = fetch(url + "preset.txt")
        check("serves the preset", status == 200 and body == "Preamp: -3 dB\n", f"{status}")
        status, body = fetch(url + "wavelet.txt")
        check("serves the wavelet line", status == 200 and body.startswith("GraphicEQ:"))
        status, body = fetch(url + "meta.json")
        check("serves metadata", status == 200 and json.loads(body)["name"] == "My preset")

        base = url.rsplit("/", 2)[0]
        check("wrong token is 404", fetch(base + "/nottoken/preset.txt")[0] == 404)
        check("unknown document is 404", fetch(url + "config.txt")[0] == 404)
        check("path traversal is 404", fetch(url + "../preset.txt")[0] == 404)
        check("root is 404", fetch(base + "/")[0] == 404)
        check("POST is refused", fetch(url + "preset.txt", "POST")[0] == 405)

        share.update("Changed", "Preamp: -6 dB\n", "GraphicEQ: 20 0\n")
        check("updates are served", fetch(url + "preset.txt")[1] == "Preamp: -6 dB\n")
    finally:
        share.stop()
    check("stops", not share.running)

    print("\nALL PASS" if not FAILURES else f"\n{len(FAILURES)} FAILED: {FAILURES}")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())

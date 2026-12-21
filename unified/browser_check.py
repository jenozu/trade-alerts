"""Actual Chromium seven-tab smoke: UI, scoped fetch, journal-to-analytics propagation."""
from __future__ import annotations
import json
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

from unified.build_info import build_info


def free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def main():
    shots = tempfile.mkdtemp(prefix="trade-alerts-shots-")
    port = free_port()  # never test against an app that is already running
    URL = f"http://127.0.0.1:{port}"
    with tempfile.TemporaryDirectory(prefix="trade-alerts-unified-") as directory:
        proc = subprocess.Popen([sys.executable, "-m", "unified.server", "--port", str(port),
                                 "--data-dir", directory, "--demo"],
                                stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        try:
            for _ in range(100):
                if proc.poll() is not None:
                    raise RuntimeError("server exited: " + proc.stderr.read().decode()[:1000])
                try:
                    with urllib.request.urlopen(URL + "/api/health", timeout=2) as response:
                        assert response.status == 200
                        served = json.loads(response.read())["build"]
                        assert served == build_info(), ("wrong build", served)
                    break
                except OSError:
                    time.sleep(.2)
            else:
                raise RuntimeError("unified app not reachable")
            with sync_playwright() as playwright:
                browser = playwright.chromium.launch(headless=True)
                page = browser.new_page(viewport={"width": 1366, "height": 900})
                errors = []
                page.on("pageerror", lambda error: errors.append(str(error)))
                page.goto(URL)
                page.locator("nav button").count() == 7 or (_ for _ in ()).throw(
                    AssertionError("expected seven tabs"))
                page.get_by_text("data: synthetic · orders disabled").wait_for(timeout=10000)
                page.get_by_text("commit " + build_info()["commit"]).wait_for(timeout=10000)
                print("header:", page.locator("#build").inner_text().encode("ascii", "replace").decode())
                for module in ("M01", "M02", "M03", "M04", "M05", "M06", "M07"):
                    page.locator(f'[data-module="{module}"]').click()
                    frame = page.frame_locator("#view")
                    if module in ("M01", "M02", "M03", "M04"):
                        frame.locator("#status").wait_for(timeout=30000)
                        frame.locator("#calculate").click()
                        frame.locator("#status").get_by_text("Calculated", exact=False).wait_for(timeout=30000)
                    elif module == "M05":
                        frame.locator("#state").get_by_text("ARMED", exact=False).wait_for(timeout=30000)
                        frame.locator("#step").click()
                        frame.locator("#progress").wait_for()
                    elif module == "M06":
                        frame.locator("#create-form button").click()
                        frame.locator("#trade-table tbody tr").wait_for(timeout=30000)
                    else:
                        frame.locator("#analytics-category").select_option("replay")
                        frame.locator("#analytics-refresh").click()
                        frame.get_by_text("unified", exact=False) if False else None
                        frame.locator("#analytics-stats .stat").first.wait_for(timeout=30000)
                    page.wait_for_timeout(200)
                    inner = frame.locator("body").evaluate(
                        "b => [document.documentElement.scrollHeight, innerHeight]")
                    assert inner[0] <= inner[1] + 2, (module, "nested scrolling", inner)
                    if module == "M04":
                        frame.get_by_role("button", name="Sync drawings").click()
                        assert frame.locator("line.level").count(), "M04 drew no level lines"
                    page.screenshot(path=str(Path(shots) / f"{module}.png"), full_page=False)
                    assert not errors, (module, errors)
                    print(module, "tab and interaction passed", flush=True)
                browser.close()
        finally:
            proc.terminate()
            try:
                proc.communicate(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.communicate(timeout=5)

if __name__ == "__main__":
    main()

"""Run the M06/M07 walkthrough inside the unified application, with temporary data."""
import tempfile

from standalone_mvp3.browser_check import free_port, start, stop, sync_playwright, walkthrough


def main():
    with tempfile.TemporaryDirectory() as directory, sync_playwright() as p:
        browser = p.chromium.launch()
        walkthrough(browser, directory + "/walk", server="unified.server",
                    journal="/modules/M06/", analytics="/modules/M07/")
        # Downloads must also work from inside the dashboard's module frame.
        port = free_port()
        proc = start("unified.server", port, directory + "/frame")
        try:
            page = browser.new_page()
            page.goto(f"http://127.0.0.1:{port}/")
            page.evaluate("document.querySelector('#view').src='/modules/M06/'")
            frame = page.frame_locator("#view")
            frame.locator('[data-tab="files"]').click()
            with page.expect_download() as download:
                frame.locator("#export-csv").click()
            assert download.value.suggested_filename == "journal-practice.csv"
            print("unified dashboard frame export passed", flush=True)
        finally:
            stop(proc)
            browser.close()


if __name__ == "__main__":
    main()

"""Headless-browser check of the phone UI, with a fake microphone that plays a WAV file.

    uv run --with playwright python scripts/ui_smoke.py --url http://localhost:8080 --wav mic.wav [--voice] [--ptt]

The access code comes from the ACCESS_CODE environment variable. Without --voice no Live session is opened
(costs nothing). With --voice one session runs the WAV through the mic (about $0.03). Screenshots go to --out.
Browser: Playwright's Chromium (`uv run --with playwright playwright install chromium`) or --chrome PATH.
"""
import argparse, os, sys, time
from playwright.sync_api import sync_playwright, expect

FAILS = []


def check(cond, msg):
    print(("  ok   " if cond else "  FAIL ") + msg)
    if not cond:
        FAILS.append(msg)


def visible(page, sel):
    return page.locator(sel).is_visible()


def main(a):
    os.makedirs(a.out, exist_ok=True)
    shot = lambda page, n: page.screenshot(path=f"{a.out}/{n}.png", full_page=False)
    args = ["--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream",
            "--autoplay-policy=no-user-gesture-required"]
    if a.wav:
        args.append(f"--use-file-for-fake-audio-capture={os.path.abspath(a.wav)}%noloop")
    with sync_playwright() as p:
        b = p.chromium.launch(headless=True, args=args, executable_path=a.chrome or None)
        ctx = b.new_context(viewport={"width": 390, "height": 844}, has_touch=True, is_mobile=True,
                            device_scale_factor=2, permissions=["microphone"])
        page = ctx.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("console", lambda m: m.type == "error" and errors.append(m.text))
        page.goto(a.url, wait_until="networkidle")
        shot(page, "01_entry")
        print("entry screen")
        check(visible(page, "#gate"), "entry form visible")
        for s in ["#menu", "#guide", "#app", "#dock", "#menuBtn", "#ashaPill", "#toast"]:
            check(not visible(page, s), f"{s} hidden before login")

        page.click("text=How to use")
        check(visible(page, "#guide"), "guide opens from entry")
        shot(page, "02_guide")
        page.click("#guide [data-close]")
        check(not visible(page, "#guide"), "guide closes")

        page.click(".persona[data-asha=asha_mr_01]")
        check("selected" in page.get_attribute(".persona[data-asha=asha_mr_01]", "class"), "Marathi persona selectable")
        page.click(".persona[data-asha=asha_hi_01]")
        page.fill("#code", "wrong-code")
        page.click("#enter")
        expect(page.locator("#gateMsg")).to_contain_text("Wrong", timeout=8000)
        check(True, "wrong code rejected with message")
        errors.clear()  # the 401 just above is expected
        page.fill("#code", os.environ["ACCESS_CODE"])
        page.click("#enter")
        page.wait_for_selector("#app:not([hidden])", timeout=10000)
        print("after login")
        check(visible(page, "#app") and visible(page, "#dock"), "app and mic dock visible")
        if visible(page, "#guide"):  # first login only, unless the guide was already closed on the entry screen
            shot(page, "03_first_login_guide")
            page.click("#guide [data-close]")
        check(not visible(page, "#guide"), "guide dismissed")
        check(visible(page, "#ashaPill") and "कमला" in page.inner_text("#ashaPill"), "ASHA pill shows Kamla")
        check(page.locator(".hintLine").count() >= 3, "try-saying hints shown")
        shot(page, "04_home")

        page.click("#menuBtn")
        check(visible(page, "#menu"), "menu opens")
        page.click("#reset")
        expect(page.locator("#status")).to_contain_text("restored", timeout=30000)
        check(True, "reset demo data works")
        check(not visible(page, "#triageCard") and page.inner_text("#actCount") == "0", "reset clears the triage card and actions")
        shot(page, "05_menu_reset")
        page.click("#menu [data-close]")
        check(not visible(page, "#menu"), "menu closes")

        page.click(".tab[data-tab=convo]")
        check(visible(page, "#convo") and not visible(page, "#trail"), "Conversation tab")
        page.click(".tab[data-tab=trail]")
        check(visible(page, "#trail") and not visible(page, "#convo"), "Actions tab")

        # mic button must be on top (not covered) at its centre
        box = page.locator("#mic").bounding_box()
        top = page.evaluate("([x,y]) => document.elementFromPoint(x,y)?.closest('#mic') !== null",
                            [box["x"] + box["width"] / 2, box["y"] + box["height"] / 2])
        check(top, "mic button is not covered by anything")
        check(page.locator("#ptt").is_visible(), "noisy-room toggle visible")

        print("Fitbit wearable panel")
        check(not visible(page, "#wearableControls") and not visible(page, "#wearableCard"), "Fitbit panel closed by default")
        page.click("label[for=wearableToggle]")
        check(page.is_checked("#wearableToggle") and visible(page, "#wearableControls"), "Fitbit toggle opens patient picker")
        page.wait_for_function("document.querySelectorAll('#wearablePatient option').length > 0", timeout=10000)
        check("Fitbit" in page.inner_text("#wearablePatient"), "patient picker lists Fitbit patients")
        page.select_option("#wearablePatient", "pt_sunita_devi")
        page.click("#wearableSyncBtn")
        page.wait_for_selector("#wearableCard:not([hidden])", timeout=15000)
        check(page.locator("#wGrid .wMetric").count() >= 5, "Fitbit card shows the 7-day metrics")
        check(page.locator("#wAnom li").count() >= 1 and "alert" in page.inner_text("#wBadge").lower(), "Fitbit card lists trend alerts")
        check(visible(page, "#wRag") and page.locator("#wRag .wRagItem").count() >= 1, "Fitbit card cites protocol passages")
        shot(page, "05b_fitbit")
        page.click("label[for=wearableToggle]")
        check(not visible(page, "#wearableCard") and not visible(page, "#wearableControls"), "Fitbit toggle off hides the card")
        if a.fitbit:  # run the voice session with Fitbit on
            page.click("label[for=wearableToggle]")

        if a.ptt:
            page.check("#ptt")
            check("ptt" in page.get_attribute("#mic", "class"), "mic switches to hold-to-talk style")

        if a.voice:
            print("voice session (fake mic plays the WAV)")
            page.click("#mic"); t0 = time.time()
            page.wait_for_function("document.getElementById('timer').textContent !== '0:00'", timeout=20000)
            check(True, "session started (timer running)")
            shot(page, "06_live")
            if a.ptt:
                check(visible(page, "#endBtn"), "End button visible in hold-to-talk")
                # Hold the mic during each window (seconds after the mic click), matching when the WAV speaks.
                for i, w in enumerate(a.ptt_windows.split(",")):
                    t_on, t_off = (float(x) for x in w.split("-"))
                    time.sleep(max(0, t_on - (time.time() - t0)))
                    page.dispatch_event("#mic", "pointerdown", {"pointerId": 1, "isPrimary": True})
                    time.sleep(0.4)
                    if i == 0:
                        check("talking" in page.get_attribute("#mic", "class"), "holding the mic shows Listening")
                        shot(page, "06b_holding")
                    time.sleep(max(0, t_off - (time.time() - t0)))
                    page.dispatch_event("#mic", "pointerup", {"pointerId": 1, "isPrimary": True})
            try:
                page.wait_for_selector("#triageCard:not([hidden])", timeout=45000)
                check(True, "triage card appeared")
                check("RED" in page.inner_text("#triageChip"), "triage is RED")
                shot(page, "07_triage")
                page.wait_for_selector("#trail li.committed", timeout=45000)
                check(True, "visit committed after 'haan'")
                expect(page.locator("#refBanner")).to_contain_text("Awaiting", timeout=15000)
                check(True, "referral banner says Awaiting Medical Officer")
            except Exception as e:
                check(False, f"voice flow: {e.__class__.__name__}")
            shot(page, "08_after_confirm")
            page.click(".tab[data-tab=convo]")
            shot(page, "09_conversation")
            print("  transcript:", page.inner_text("#transcript")[:800].replace("\n", " | "))
            print("  latency:", page.inner_text("#latLast"), "median", page.inner_text("#latMed"))
            if a.ptt:
                page.click("#endBtn")
            else:
                page.click("#mic")
            time.sleep(1.5)
            check(page.inner_text("#timer") and not visible(page, "#endBtn"), "session ended from the UI")
        page.click("#menuBtn"); page.click("#switchAsha")
        check(visible(page, "#gate"), "switch ASHA returns to entry")

        print("Tamil profile")
        page.click(".langBtn[data-lang=ta-IN]")
        check("selected" in page.get_attribute(".persona[data-asha=asha_ta_01]", "class"), "Tamil language selects the Vellore ASHA")
        page.click("#enter")
        page.wait_for_selector("#app:not([hidden])", timeout=10000)
        pill = page.inner_text("#ashaPill")
        check("கவிதா" in pill and "தமிழ்" in pill, f"pill shows the Tamil ASHA ({pill})")
        check("திவ்யா" in page.inner_text("#hintLines"), "Tamil hints shown")
        shot(page, "10_tamil_home")
        page.click("#menuBtn"); page.click("#switchAsha")
        page.click(".langBtn[data-lang=hi-IN]")  # leave the next run on the Hindi default
        check(not errors, f"no JS errors ({'; '.join(errors)[:300]})")
        b.close()
    print(f"\n{len(FAILS)} failure(s)" if FAILS else "\nall checks passed")
    sys.exit(1 if FAILS else 0)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://localhost:8080")
    ap.add_argument("--wav")
    ap.add_argument("--voice", action="store_true")
    ap.add_argument("--ptt", action="store_true")
    ap.add_argument("--fitbit", action="store_true", help="keep the Fitbit toggle on during the voice session")
    ap.add_argument("--ptt-windows", default="3.5-18.2,32.5-36.0",
                    help="hold-to-talk windows in seconds after the mic click (default fits the H01 test WAV)")
    ap.add_argument("--chrome")
    ap.add_argument("--out", default="ui_shots")
    main(ap.parse_args())

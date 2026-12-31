"""
    There are 2 problems here
    Loading: Due to react's dynamic loading, the page won't load completely and there is a literal loading page which will make our wait_until="document_loaded" useless
    Server Busy: The server might be down for some reason which will make our search for LA/CA complicated. Fix: search for academic service unreachable inside the page, if it fails to get any we can proceed with search for LA/CA courses

"""



from playwright.sync_api import sync_playwright
from datetime import datetime
import time
import re
from plyer import notification
import platform
import subprocess
from registration import RegistrationManager

def beep():
    if platform.system() == "Windows":
        import winsound
        winsound.Beep(1000, 1000)

    elif platform.system() == "Linux":
        subprocess.run([
            "paplay",
            "/usr/share/sounds/freedesktop/stereo/complete.oga"
        ], check=False)

    elif platform.system() == "Darwin":
        subprocess.run([
            "afplay",
            "/System/Library/Sounds/Glass.aiff"
        ], check=False)


def notify_registration_success(code):
    notification.notify(
        title="Course Registration Confirmed",
        message=f"{code} is registered. Verified in My registrations.",
        timeout=10
    )
    beep()


registrar = RegistrationManager(notify_registration_success)

pattern = r"\b(?:LA|CA)\d{4}\b"

previous_matches = set()

prev_matches_dict = {}

def handle_response(response):
    if response.status >= 400:
        print(f"HTTP {response.status}: {response.url}")




with sync_playwright() as p:
    context = p.chromium.launch_persistent_context(
        user_data_dir="./profile",
        headless=False
    )

    page = context.pages[0]
    page.goto("https://pulse.iith.ac.in/home")

    input("Log in and press Enter...")

    page.goto(
        "https://pulse.iith.ac.in/academic-registration"
    )

    while True:
        try:
            page.reload(wait_until="domcontentloaded")

            print(f"[{datetime.now():%H:%M:%S}] Refreshed")

            time.sleep(3*60)  # Wait for 180 seconds before checking for courses

            
            section = page.locator(
                '[data-testid="academics-basket-registration"]'
            )

            text = section.inner_text()

            courses = section.locator(
                'article[data-testid^="offering-LA"], '
                'article[data-testid^="offering-CA"]'
            )

            matches_dict = {}

            for course in courses.all():
                code = course.get_attribute("data-testid")
                code = code.removeprefix("offering-")

                matches_dict[code] = course.inner_text()

            if "academics service unreachable" in text.lower():
                print("Academics service is down!")
                time.sleep(5*60)  # Wait for 5 minutes before the next iteration
                continue

            # Registration is independent of whether a course is newly detected.
            # Always reconcile the portal before clicking or retrying.
            if registrar.tick(page):
                break

            # Actual offering cards only: pending/registered codes in the
            # section are no longer "new" offerings and have no matches_dict entry.
            matches = [code for code in matches_dict if re.fullmatch(pattern, code)]

            new_matches = set(matches) - previous_matches
            if new_matches:
                print(f"New matches found: {new_matches}")
                notification.notify(
                    title="New Courses Available",
                    message=f"Found new courses: {', '.join(sorted(new_matches))}",
                    timeout=10
                )
                beep()  # Play a beep sound
                for code in new_matches:
                    notification.notify(
                        title=f"New Course: {code}",
                        message=matches_dict[code],
                        timeout=10
                    )
                
            
            previous_matches.update(matches)
            print(matches)
            print(f"[{datetime.now():%H:%M:%S}] Waiting for 5 minutes before next refresh...")

            time.sleep(5*60)  # Wait for 5 minutes before the next iteration

        except Exception as e:
            print(f"Error: {e}")

        page.wait_for_timeout(120000)

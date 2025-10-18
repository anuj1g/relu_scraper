"""
relu_shoalhaven_scraper.py
Scrapes Shoalhaven City Council MasterView DA records from 01/09/2025 to 30/09/2025
Saves results.csv with the exact headers required by the challenge.
"""

import time
import csv
import re
from urllib.parse import urljoin
from collections import OrderedDict

from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.chrome.service import Service as ChromeService
from selenium.common.exceptions import (
    NoSuchElementException,
    TimeoutException,
    StaleElementReferenceException,
    ElementClickInterceptedException,
)
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from webdriver_manager.chrome import ChromeDriverManager

# ----------------------- CONFIG -----------------------
BASE_URL = "https://www3.shoalhaven.nsw.gov.au/masterviewUI/modules/ApplicationMaster/Default.aspx"
FROM_DATE = "01/09/2025"
TO_DATE = "30/09/2025"
OUTPUT_CSV = "results.csv"

# headers required exactly as specified
CSV_HEADERS = [
    "DA_Number",
    "Detail_URL",
    "Description",
    "Submitted_Date",
    "Decision",
    "Categories",
    "Property_Address",
    "Applicant",
    "Progress",
    "Fees",
    "Documents",
    "Contact_Council",
]
# polite wait times
SHORT_WAIT = 5
MEDIUM_WAIT = 15
LONG_WAIT = 25

# ------------------------------------------------------

def setup_driver(headless=True):
    options = webdriver.ChromeOptions()
    # recommended flags for running headless or not
    if headless:
        options.add_argument("--headless=new")
    options.add_argument("--no-sandbox")
    options.add_argument("--disable-dev-shm-usage")
    options.add_argument("--window-size=1600,1200")
    options.add_argument("--disable-gpu")
    # set user-agent (optional)
    options.add_argument("user-agent=Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Safari/537.36")
    service = ChromeService(ChromeDriverManager().install())
    driver = webdriver.Chrome(service=service, options=options)
    driver.set_page_load_timeout(60)
    return driver

def find_and_click(driver, by, selector, timeout=MEDIUM_WAIT, name_for_log=None):
    name_for_log = name_for_log or selector
    try:
        el = WebDriverWait(driver, timeout).until(
            EC.element_to_be_clickable((by, selector))
        )
        el.click()
        return True
    except Exception as e:
        print(f"[WARN] could not click {name_for_log!r}: {repr(e)}")
        return False

def safe_text(el):
    try:
        return el.text.strip()
    except:
        return ""

def element_text_by_xpath(driver, xpath, timeout=SHORT_WAIT):
    try:
        el = WebDriverWait(driver, timeout).until(EC.presence_of_element_located((By.XPATH, xpath)))
        return safe_text(el)
    except TimeoutException:
        return ""

def set_input_value(driver, element, value):
    # attempt to clear and set value via JS to avoid format/widgets issues
    try:
        driver.execute_script("arguments[0].value = arguments[1]; arguments[0].dispatchEvent(new Event('change'));", element, value)
    except Exception:
        try:
            element.clear()
            element.send_keys(value)
        except Exception:
            pass

def click_element_by_text(driver, tag, text, timeout=MEDIUM_WAIT):
    xpath = f"//{tag}[normalize-space(text())='{text}']"
    return find_and_click(driver, By.XPATH, xpath, timeout, name_for_log=f"{tag} text={text}")

def extract_detail_fields(driver):
    """
    Extracts fields from a detail page. Returns a dict with keys matching CSV_HEADERS
    Extract raw content under each section. Because actual DOM varies, tries several heuristics.
    """
    data = {k: "" for k in CSV_HEADERS}
    # DA number: the page often shows a unique number/header
    # Try common patterns:
    possible_da = element_text_by_xpath(driver, "//h1") or element_text_by_xpath(driver, "//h2") or element_text_by_xpath(driver, "//span[contains(@id,'lblApplication')]")
    if possible_da:
        data["DA_Number"] = possible_da
    else:
        # fallback: look for label "Application Number" or "DA Number"
        label = element_text_by_xpath(driver, "//*[contains(text(),'Application Number') or contains(text(),'DA Number')]/following-sibling::*[1]")
        data["DA_Number"] = label

    # always record current URL in Detail_URL
    data["Detail_URL"] = driver.current_url

    # Define dictionary of fields to find on page by label keywords mapping to our columns
    field_map = {
        "Description": ["Description", "Proposal"],
        "Submitted_Date": ["Submitted Date", "Lodged Date", "Submitted"],
        "Decision": ["Decision", "Determination"],
        "Categories": ["Category", "Categories", "Type"],
        "Property_Address": ["Property", "Property Address", "Address", "Location"],
        "Applicant": ["Applicant", "Owner"],
        "Progress": ["Progress", "Status", "Application Status"],
        "Fees": ["Fees", "Fee"],
        "Documents": ["Documents", "Attachments"],
        "Contact_Council": ["Contact Council", "Contact", "Contact Council:"]
    }

    # For each desired column, try multiple heuristics:
    for col, keywords in field_map.items():
        text = ""
        # 1) Look for label text then the sibling or following element
        for kw in keywords:
            try_xpaths = [
                # label followed by value
                f"//*[normalize-space(text())='{kw}']/following::node()[1]",
                f"//*[contains(normalize-space(.),'{kw}')]/following::node()[1]",
                # row where label is left then right contains value
                f"//tr[td[1][contains(normalize-space(.),'{kw}')]]/td[2]",
                # common pattern in MasterView pages
                f"//label[contains(normalize-space(.),'{kw}')]/following-sibling::*[1]",
                f"//*[contains(@class,'{kw.lower()}') or contains(@id,'{kw.replace(' ','')})']",
            ]
            for xp in try_xpaths:
                val = element_text_by_xpath(driver, xp, timeout=3)
                if val:
                    text = val
                    break
            if text:
                break

        # 2) fallback: search by small headings
        if not text:
            # try searching inside div sections with strong/b tags as label
            try:
                possible = driver.find_elements(By.XPATH, f"//strong[contains(normalize-space(.),'{keywords[0]}')]/..")
                for p in possible:
                    t = safe_text(p)
                    if t and len(t) > 0:
                        text = t
                        break
            except Exception:
                pass

        # 3) fallback to empty string if still nothing
        if not text:
            text = ""

        # Save raw text
        data[col] = text.strip()

    # Apply the EXACT cleaning rules from the challenge
    # Rule 1 (Fees)
    fees_text = data.get("Fees", "").strip()
    if fees_text == "No fees recorded against this application.":
        data["Fees"] = "Not required"

    # Rule 2 (Contact Council)
    contact_text = data.get("Contact_Council", "").strip()
    if contact_text == "Application Is Not on exhibition, please call Council on 1300 293 111 if you require assistance.":
        data["Contact_Council"] = "Not required"

    # Ensure all headers present
    for k in CSV_HEADERS:
        data.setdefault(k, "")

    return data

def collect_results_on_page(driver):
    """
    Collects detail page links from search results on a single page.
    Returns list of distinct absolute URLs.
    """
    links = []
    try:
        # Common patterns: results may be in table rows with anchors to details
        anchors = driver.find_elements(By.XPATH, "//a[contains(@href,'ApplicationMaster') or contains(@href,'/ApplicationDetails') or contains(@href,'Application')]")
        for a in anchors:
            try:
                href = a.get_attribute("href")
                if href and href.startswith("http"):
                    links.append(href)
            except Exception:
                continue
    except Exception:
        pass

    # dedupe preserving order
    seen = set()
    unique = []
    for l in links:
        if l not in seen:
            seen.add(l)
            unique.append(l)
    return unique

def go_to_next_page(driver):
    """
    Attempts to click the 'Next' or page arrow in pagination.
    Returns True if moved to next page, else False.
    """
    # Try multiple pagination selectors used by different grids
    candidates = [
        "//a[@title='Next']",
        "//a[contains(@class,'rgPageNext')]",
        "//a[contains(text(),'Next')]",
        "//button[contains(text(),'Next')]",
        "//a[contains(@aria-label,'Next')]",
        "//a[contains(@href,'__Next')]",
    ]
    for xp in candidates:
        try:
            el = driver.find_element(By.XPATH, xp)
            if el and el.is_displayed() and el.is_enabled():
                try:
                    el.click()
                    time.sleep(1)
                    WebDriverWait(driver, SHORT_WAIT).until(EC.staleness_of(el))
                    return True
                except Exception:
                    try:
                        driver.execute_script("arguments[0].click();", el)
                        time.sleep(1)
                        return True
                    except Exception:
                        continue
        except NoSuchElementException:
            continue
    return False

def main():
    driver = setup_driver(headless=True)
    try:
        print("[INFO] Opening base URL ...")
        driver.get(BASE_URL)
        time.sleep(1)

        # Step 1: Click Agree
        # Try several ways to identify agree button (text-based, id-based)
        clicked = False
        agree_candidates = [
            ("//button[normalize-space(text())='Agree']","Agree button"),
            ("//input[@type='button' and (translate(@value,'ABCDEFGHIJKLMNOPQRSTUVWXYZ','abcdefghijklmnopqrstuvwxyz')='agree' or contains(@value,'Agree'))]","Agree input"),
            ("//a[normalize-space(text())='Agree']","Agree link"),
            ("//button[contains(., 'Agree')]","Agree contains"),
        ]
        for xp, name in agree_candidates:
            if find_and_click(driver, By.XPATH, xp, timeout=5, name_for_log=name):
                clicked = True
                time.sleep(1)
                break
        if not clicked:
            print("[WARN] Could not find the 'Agree' button automatically. Trying JS fallback to remove overlay ...")
            # fallback: try to remove overlay or submit via form
            try:
                driver.execute_script("""
                var btn = Array.from(document.querySelectorAll('button,input,a')).find(x=>/agree/i.test(x.innerText||x.value||''));
                if(btn){ btn.click(); }
                """)
                time.sleep(1)
            except Exception:
                pass

        # Step 2: Click DA Tracking
        # Try to find a tab or link labelled "DA Tracking"
        if not click_element_by_text(driver, "a", "DA Tracking", timeout=6):
            # fallback: look for menu items
            try:
                # find any nav link containing 'DA' and 'Tracking'
                link = driver.find_element(By.XPATH, "//a[contains(translate(., 'ABCDEFGHIJKLMNOPQRSTUVWXYZ', 'abcdefghijklmnopqrstuvwxyz'), 'da tracking') or contains(translate(., 'abcdefghijklmnopqrstuvwxyz', 'ABCDEFGHIJKLMNOPQRSTUVWXYZ'), 'DA Tracking')]")
                driver.execute_script("arguments[0].click();", link)
            except Exception:
                print("[WARN] Could not directly click 'DA Tracking' tab. You may need to inspect selectors if script fails here.")

        time.sleep(1)

        # Step 3: Click Advanced Search
        if not click_element_by_text(driver, "a", "Advanced Search", timeout=6):
            # try other ways
            find_and_click(driver, By.XPATH, "//button[contains(., 'Advanced') or contains(., 'Advanced Search')]", timeout=4, name_for_log="Advanced Search button")

        time.sleep(1)

        # Step 4: Set date range fields
        # Heuristics: look for inputs whose name/id/placeholder contains 'From' and 'To' or 'DateFrom', 'DateTo'
        def locate_date_input(possible_names):
            for nm in possible_names:
                try:
                    inp = driver.find_element(By.XPATH, f"//input[contains(translate(@id,'ABCDEFGHIJKLMNOPQRSTUVWXYZ','abcdefghijklmnopqrstuvwxyz'), '{nm.lower()}') or contains(translate(@name,'ABCDEFGHIJKLMNOPQRSTUVWXYZ','abcdefghijklmnopqrstuvwxyz'), '{nm.lower()}') or contains(@placeholder,'{nm}')]")
                    return inp
                except NoSuchElementException:
                    continue
            return None

        from_input = locate_date_input(["from", "datefrom", "start", "fromdate", "txtFrom"])
        to_input = locate_date_input(["to", "dateto", "end", "todate", "txtTo"])

        if from_input:
            set_input_value(driver, from_input, FROM_DATE)
        else:
            print("[WARN] From-date input not found via heuristics. Trying JS to set known control ids...")

        if to_input:
            set_input_value(driver, to_input, TO_DATE)
        else:
            print("[WARN] To-date input not found via heuristics.")

        # Extra: some date widgets require clicking to open datepicker then setting value via JS on hidden fields
        # Try to set any input with type text and name containing 'Date'
        try:
            all_text_inputs = driver.find_elements(By.XPATH, "//input[@type='text' or @type='date']")
            for inp in all_text_inputs:
                idv = (inp.get_attribute("id") or "").lower()
                namev = (inp.get_attribute("name") or "").lower()
                ph = (inp.get_attribute("placeholder") or "").lower()
                if 'from' in idv or 'from' in namev or 'from' in ph:
                    set_input_value(driver, inp, FROM_DATE)
                if 'to' in idv or 'to' in namev or 'to' in ph:
                    set_input_value(driver, inp, TO_DATE)
        except Exception:
            pass

        time.sleep(0.5)

        # Click Search button
        search_clicked = False
        for text in ["Search", "search", "Find"]:
            if click_element_by_text(driver, "button", text, timeout=4):
                search_clicked = True
                break
            if click_element_by_text(driver, "a", text, timeout=4):
                search_clicked = True
                break
        if not search_clicked:
            # fallback common ids
            find_and_click(driver, By.XPATH, "//input[@type='submit' and (contains(@value,'Search') or contains(@value,'Find'))]", timeout=4, name_for_log="Search submit fallback")

        time.sleep(2)

        # Step 5: Click "Show" to display results
        # The "Show" button may be on the page (sometimes label 'Show' or 'Apply')
        if not click_element_by_text(driver, "button", "Show", timeout=4):
            click_element_by_text(driver, "a", "Show", timeout=4)
        time.sleep(2)

        # Now iterate over result pages and collect detail links
        all_links = []
        page_count = 0
        while True:
            page_count += 1
            print(f"[INFO] Collecting links on page {page_count} ...")
            links = collect_results_on_page(driver)
            # extend ensuring unique order-preserving
            for l in links:
                if l not in all_links:
                    all_links.append(l)
            # try go to next page
            moved = go_to_next_page(driver)
            if not moved:
                break
            # give page a moment to load
            time.sleep(1.5)

        print(f"[INFO] Total unique detail links found: {len(all_links)}")
        if len(all_links) == 0:
            print("[WARN] No links detected. The page structure may differ — open browser and inspect selectors.")
        # Now visit each detail link and extract fields
        results = []
        seen_da = set()
        for idx, link in enumerate(all_links, start=1):
            try:
                print(f"[INFO] Opening detail ({idx}/{len(all_links)}): {link}")
                driver.get(link)
                # wait for detail content to load - heuristics:
                time.sleep(1)
                WebDriverWait(driver, SHORT_WAIT).until(EC.presence_of_element_located((By.TAG_NAME, "body")))
                # extract fields
                record = extract_detail_fields(driver)
                # avoid duplicates by DA_Number or Detail_URL
                unique_key = (record.get("DA_Number") or "") + "|" + link
                if unique_key in seen_da:
                    print("[INFO] Duplicate record found, skipping.")
                    continue
                seen_da.add(unique_key)

                # if Documents field left empty, try to collect any attachments links
                if not record.get("Documents"):
                    try:
                        docs = driver.find_elements(By.XPATH, "//a[contains(@href,'/Documents') or contains(., 'Attachment') or contains(., 'Download')]")
                        doc_texts = []
                        for d in docs:
                            txt = safe_text(d)
                            href = d.get_attribute("href") or ""
                            doc_texts.append(f"{txt} {href}".strip())
                        record["Documents"] = " | ".join(doc_texts)
                    except Exception:
                        pass

                results.append(record)
                # polite delay
                time.sleep(0.6)
            except Exception as e:
                print(f"[ERROR] Failed to process {link}: {repr(e)}")
                continue

        # Write to CSV with exact headers
        print(f"[INFO] Writing {len(results)} rows to {OUTPUT_CSV} ...")
        with open(OUTPUT_CSV, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=CSV_HEADERS)
            writer.writeheader()
            for r in results:
                # ensure only the required keys - leave others out
                row = {h: r.get(h, "") for h in CSV_HEADERS}
                writer.writerow(row)

        print("[DONE] Scraping finished. CSV saved:", OUTPUT_CSV)

    finally:
        driver.quit()

if __name__ == "__main__":
    main()

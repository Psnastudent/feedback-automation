"""
PSNA iBoss EMS — Dynamic Student Feedback Automation
====================================================
Works dynamically for any PSNA College student across all semesters (1 to 8).
Supports:
  - Curriculum Feedback (radio-button forms)
  - Teacher Feedback (ExtJS EditorGrid forms: Theory, Lab/Practical, etc.)
  - Auto-detecting current semester, picking a specific semester (1-8),
    picking multiple semesters (e.g. 1,2 or 1-4), or running across 'all'
    available semesters in the portal dropdown.
  - Interactive prompts (double-click run.bat) OR CLI flags (--help).

Usage:
    python fill_feedback.py
    python fill_feedback.py --semester auto --rating 5
    python fill_feedback.py --semester all --rating mix

Requirements:
    pip install playwright
    playwright install chromium
"""

import argparse
import getpass
import os
import random
import re
import sys
import time
from playwright.sync_api import sync_playwright, TimeoutError as PwTimeout

# ── Configuration ────────────────────────────────────────────────────────────
BASE_URL = "https://psna.ibossems.com/student/"
SCREENSHOT_DIR = "screenshots"

RATING_PROFILES = {
    "5": [
        "excellent", "5-excellent", "strongly agree", "outstanding",
        "very good", "4-very good", "good", "3-good", "agree",
    ],
    "4": [
        "very good", "4-very good", "agree", "excellent",
        "5-excellent", "good", "3-good",
    ],
    "3": [
        "good", "3-good", "satisfactory", "very good", "4-very good", "agree",
    ],
}

BAD_RATING_KEYWORDS = [
    "poor", "very poor", "bad", "worst", "unsatisfactory",
    "strongly disagree", "disagree", "below average", "need improvement",
]

FEEDBACK_FORM_KEYWORDS = [
    "Curriculum Feedback",
    "Teacher Feedback",
]

ROMAN_TO_INT = {
    "I": "1", "II": "2", "III": "3", "IV": "4",
    "V": "5", "VI": "6", "VII": "7", "VIII": "8",
}
INT_TO_ROMAN = {v: k for k, v in ROMAN_TO_INT.items()}

PAUSE_BETWEEN_ACTIONS = 0.4


# ── Helpers ──────────────────────────────────────────────────────────────────
def log(msg):
    print(f"  -> {msg}")


def save_screenshot(page, filename):
    os.makedirs(SCREENSHOT_DIR, exist_ok=True)
    path = os.path.join(SCREENSHOT_DIR, filename)
    try:
        page.screenshot(path=path)
    except Exception:
        pass
    return path


def _safe_slug(text):
    return re.sub(r"[^A-Za-z0-9_-]+", "_", text).strip("_")


def parse_semester_spec(spec):
    """
    Parse user semester input into (mode, list_of_semester_numbers).
      - '' / 'auto' -> ('auto', [])
      - 'all'       -> ('all', [])
      - '7' / 'VII' -> ('list', ['7'])
      - '1,3,5'     -> ('list', ['1', '3', '5'])
      - '1-4'       -> ('list', ['1', '2', '3', '4'])
    """
    raw = (spec or "").strip()
    if not raw or raw.lower() == "auto":
        return ("auto", [])
    if raw.lower() == "all":
        return ("all", [])

    result = []
    for part in raw.split(","):
        token = part.strip().upper()
        if not token:
            continue
        # Range like 1-4
        m_range = re.fullmatch(r"(\d+)\s*-\s*(\d+)", token)
        if m_range:
            start, end = int(m_range.group(1)), int(m_range.group(2))
            step = 1 if end >= start else -1
            for n in range(start, end + step, step):
                s = str(n)
                if s not in result:
                    result.append(s)
            continue
        # Roman numeral like VII
        if token in ROMAN_TO_INT:
            s = ROMAN_TO_INT[token]
            if s not in result:
                result.append(s)
            continue
        # Plain number or "SEMESTER - 7"
        m_num = re.search(r"\d+", token)
        if m_num:
            s = str(int(m_num.group(0)))
            if s not in result:
                result.append(s)
            continue
        if token not in result:
            result.append(part.strip())

    if not result:
        return ("auto", [])
    return ("list", result)


def extract_semester_number(text):
    """Extract normalized semester string ('1'..'8') from e.g. 'SEMESTER - 7' or 'Sem IV'."""
    if not text:
        return None
    t = text.strip()
    if re.search(r"select\s+semester|--\s*select", t, re.I):
        return None
    m = re.search(r"\b(\d{1,2})\b", t)
    if m:
        return str(int(m.group(1)))
    m_rom = re.search(r"\b(VIII|VII|VI|IV|V|III|II|I)\b", t.upper())
    if m_rom:
        return ROMAN_TO_INT.get(m_rom.group(1))
    return None


def semester_matches(option_text, target_sem):
    """Return True if `option_text` (e.g. 'SEMESTER - 7') matches `target_sem` ('7' or 'VII')."""
    if not option_text or not target_sem:
        return False
    norm_target = extract_semester_number(str(target_sem)) or str(target_sem).strip()
    norm_opt = extract_semester_number(option_text)
    if norm_opt is not None:
        return norm_opt == norm_target
    return option_text.strip().lower() == str(target_sem).strip().lower()


def _is_bad_label(txt):
    t = txt.lower()
    return any(re.search(rf"\b{re.escape(bad)}\b", t) for bad in BAD_RATING_KEYWORDS)


def _choose_rating_key(rating_pref):
    if rating_pref == "mix":
        return random.choice(["5", "4"])
    return rating_pref if rating_pref in RATING_PROFILES else "5"


def pick_best_option(options, rating_pref="5", default_first=True):
    """From a list of (element, text) pairs, return the option matching `rating_pref`."""
    if not options:
        return None

    effective_pref = _choose_rating_key(rating_pref)
    keywords = RATING_PROFILES[effective_pref]

    # 1. Match positive keywords in priority order (excluding negative words)
    for keyword in keywords:
        for el, txt in options:
            t = txt.lower().strip()
            if not t or _is_bad_label(t):
                continue
            if re.search(rf"\b{re.escape(keyword)}\b", t):
                return el

    # 2. Exact numeric scale fallback
    numeric_order = (
        ("4", "5", "3") if effective_pref == "4"
        else ("3", "4", "5") if effective_pref == "3"
        else ("5", "4", "3")
    )
    for num in numeric_order:
        for el, txt in options:
            if re.fullmatch(num, txt.strip()):
                return el

    # 3. Last-resort fallback: avoid negative words, prefer first option (Excellent -> Poor)
    non_bad = [el for el, txt in options if not _is_bad_label(txt)]
    if non_bad:
        return non_bad[0] if default_first else non_bad[-1]
    return options[0][0] if default_first else options[-1][0]


def safe_click(el, timeout=5000):
    """Scroll into view and click."""
    try:
        el.scroll_into_view_if_needed(timeout=timeout)
        el.click(timeout=timeout)
        return True
    except PwTimeout:
        return False


def wait_for_extjs_load(page, extra_ms=1500):
    """Wait for ExtJS loading masks to clear."""
    time.sleep(extra_ms / 1000)
    try:
        page.wait_for_selector(".x-mask", state="hidden", timeout=8000)
    except PwTimeout:
        pass


def check_and_dismiss_modal(page):
    """
    If an ExtJS alert/message box is visible, read its text, click OK/Close/Yes,
    and return the text; otherwise return None.
    """
    dialog_selectors = [
        ".x-window.x-window-plain",
        ".x-message-box",
        ".x-window:has(.x-window-mc)",
    ]
    for dsel in dialog_selectors:
        for win in page.query_selector_all(dsel):
            if not win.is_visible():
                continue
            msg = (win.inner_text() or "").strip()
            for bsel in [
                "button:has-text('OK')",
                "button:has-text('Yes')",
                "button:has-text('Close')",
                ".x-tool-close",
            ]:
                btn = win.query_selector(bsel)
                if btn and btn.is_visible():
                    safe_click(btn)
                    time.sleep(0.8)
                    break
            return re.sub(r"\s+", " ", msg)
    return None


# ── Login ────────────────────────────────────────────────────────────────────
def do_login(page, username, password):
    log("Navigating to login page …")
    page.goto(BASE_URL, wait_until="networkidle", timeout=30000)
    time.sleep(2)

    user_selectors = [
        "input[name='username']", "input[name='userid']",
        "input[name='user_id']", "input[name='loginid']",
        "input[name='user']",    "input[name='txtUserName']",
        "input[name='studentid']",
        "input[type='text']",
    ]
    pass_selectors = [
        "input[name='password']", "input[name='passwd']",
        "input[name='txtPassword']", "input[name='pass']",
        "input[type='password']",
    ]
    login_btn_selectors = [
        "button:has-text('Login')", "button:has-text('Sign In')",
        "a:has-text('Login')",      "input[type='submit']",
        "#loginBtn",                ".x-btn:has-text('Login')",
        "button:has-text('Submit')",
    ]

    user_field = next(
        (el for sel in user_selectors if (el := page.query_selector(sel)) and el.is_visible()),
        None,
    )
    if not user_field:
        path = save_screenshot(page, "login_debug.png")
        sys.exit(f"Could not find the username field. Check {path}.")

    user_field.click()
    user_field.fill(username)
    time.sleep(0.3)

    pass_field = next(
        (el for sel in pass_selectors if (el := page.query_selector(sel)) and el.is_visible()),
        None,
    )
    if not pass_field:
        path = save_screenshot(page, "login_debug.png")
        sys.exit(f"Could not find the password field. Check {path}.")

    pass_field.click()
    pass_field.fill(password)
    time.sleep(0.3)

    for sel in login_btn_selectors:
        btn = page.query_selector(sel)
        if btn and btn.is_visible():
            btn.click()
            break
    else:
        pass_field.press("Enter")

    log("Submitted login — waiting for dashboard …")
    time.sleep(4)
    wait_for_extjs_load(page)

    modal_msg = check_and_dismiss_modal(page)
    if modal_msg and any(w in modal_msg.lower() for w in ("invalid", "incorrect", "failed", "wrong")):
        save_screenshot(page, "login_failed.png")
        sys.exit(f"Login failed: {modal_msg}")

    still_password = page.query_selector("input[type='password']")
    if still_password and still_password.is_visible():
        path = save_screenshot(page, "login_failed.png")
        sys.exit(f"Login failed — verify your credentials (see {path}).")

    log("Logged in successfully!")


# ── Navigate to a feedback form ─────────────────────────────────────────────
def navigate_to_feedback(page, keyword):
    """Open the Masters dropdown (or Search Menu) and open `keyword`."""
    log(f"Opening 'Masters' menu to find '{keyword}' …")

    item_selectors = [
        f"a:has-text('{keyword}')",
        f"li:has-text('{keyword}')",
        f"span:has-text('{keyword}')",
        f".x-menu-item:has-text('{keyword}')",
        f"div:has-text('{keyword}')",
    ]

    def try_click_item():
        for sel in item_selectors:
            for item in page.query_selector_all(sel):
                if item.is_visible():
                    log(f"  Found: '{item.inner_text().strip()[:60]}'")
                    safe_click(item)
                    time.sleep(2)
                    wait_for_extjs_load(page)
                    return True
        return False

    masters_selectors = [
        "a:has-text('Masters')",
        "button:has-text('Masters')",
        "span:has-text('Masters')",
        ".x-btn:has-text('Masters')",
    ]
    for msel in masters_selectors:
        for m in page.query_selector_all(msel):
            if m.is_visible():
                safe_click(m)
                time.sleep(1)
                if try_click_item():
                    return True
                try:
                    m.hover()
                    time.sleep(1)
                    if try_click_item():
                        return True
                except Exception:
                    pass

    search_box = page.query_selector("input[placeholder*='Search Menu' i]")
    if search_box and search_box.is_visible():
        log(f"  Trying 'Search Menu' for '{keyword}' …")
        search_box.click()
        search_box.fill(keyword)
        time.sleep(1.5)
        if try_click_item():
            return True

    path = save_screenshot(page, f"nav_debug_{_safe_slug(keyword)}.png")
    log(f"Could not find '{keyword}' in navigation (saved {path}).")
    return False


# ── Dynamic Semester Discovery & Selection ───────────────────────────────────
def get_semester_dropdown_info(page):
    """
    Inspect the 'Select Semester To Fill Feedback' dropdown.
    Returns (current_value, list_of_option_texts).
    """
    # Strategy 1: ExtJS ComboBox store inspection (avoids Theme dropdown)
    try:
        info = page.evaluate("""() => {
            if (typeof Ext === 'undefined') return null;
            const mgr = Ext.ComponentMgr || Ext.ComponentManager;
            if (!mgr) return null;
            const all = [];
            if (mgr.all && typeof mgr.all.each === 'function') mgr.all.each(c => all.push(c));
            else if (typeof mgr.each === 'function') mgr.each((id, c) => all.push(c));

            for (const cmp of all) {
                if (!cmp || !cmp.store || typeof cmp.store.each !== 'function') continue;
                const label = String(cmp.fieldLabel || cmp.emptyText || cmp.name || cmp.id || '').toLowerCase();
                if (label.includes('theme') || label.includes('font')) continue;

                const df = cmp.displayField || 'text';
                const vf = cmp.valueField || 'value';
                const opts = [];
                cmp.store.each(r => {
                    const txt = String(r.get(df) || r.get(vf) || '').trim();
                    if (txt) opts.push(txt);
                });

                const rawVal = typeof cmp.getRawValue === 'function' ? String(cmp.getRawValue() || '').trim() : '';
                const looksLikeSem = label.includes('sem')
                    || /sem/i.test(rawVal)
                    || opts.some(o => /sem/i.test(o));
                if (looksLikeSem && (opts.length > 0 || rawVal)) {
                    return { current: rawVal, options: opts };
                }
            }
            return null;
        }""")
        if info:
            return info.get("current", ""), info.get("options", [])
    except Exception:
        pass

    # Strategy 2: DOM inspection of non-Theme selects / ExtJS combos
    for sel_el in page.query_selector_all("select"):
        if not sel_el.is_visible():
            continue
        opts = [o.inner_text().strip() for o in sel_el.query_selector_all("option") if o.inner_text().strip()]
        if any("sem" in o.lower() for o in opts):
            cur = ""
            try:
                cur = sel_el.evaluate("el => el.options[el.selectedIndex]?.text || ''").strip()
            except Exception:
                pass
            return cur, opts

    for trig in page.query_selector_all(".x-form-trigger, .x-combo-trigger"):
        if not trig.is_visible():
            continue
        # Skip Theme combo in top bar
        is_theme = trig.evaluate("""el => {
            const box = el.closest('div, td, tr');
            const txt = box ? (box.innerText || '') : '';
            const inp = box ? box.querySelector('input') : null;
            const iv = inp ? (inp.value || '') : '';
            return /theme|azure|font/i.test(txt + ' ' + iv);
        }""")
        if is_theme:
            continue
        cur_val = trig.evaluate("""el => {
            const inp = el.parentElement ? el.parentElement.querySelector('input') : null;
            return inp ? (inp.value || '').trim() : '';
        }""")
        safe_click(trig)
        time.sleep(0.8)
        items = [
            li.inner_text().strip()
            for li in page.query_selector_all(".x-combo-list-item, .x-boundlist-item, .x-list-plain div")
            if li.is_visible() and li.inner_text().strip()
        ]
        page.keyboard.press("Escape")
        if items and any("sem" in it.lower() or extract_semester_number(it) for it in items):
            return cur_val, items

    return "", []


def resolve_target_semesters(page, sem_mode, requested_sems):
    """Determine which semester numbers to run for the current feedback page."""
    current_val, options = get_semester_dropdown_info(page)
    valid_nums = []
    for opt in options:
        num = extract_semester_number(opt)
        if num and num not in valid_nums:
            valid_nums.append(num)

    if sem_mode == "list":
        return requested_sems

    if sem_mode == "all":
        if valid_nums:
            log(f"Detected available semesters in portal: {', '.join(valid_nums)}")
            return valid_nums
        log("Could not enumerate semester list from dropdown; trying semesters 1 through 8 …")
        return [str(i) for i in range(1, 9)]

    # sem_mode == "auto"
    cur_num = extract_semester_number(current_val)
    if cur_num:
        log(f"Auto-detected active semester from portal: {current_val} (Sem {cur_num})")
        return [cur_num]
    if valid_nums:
        # Sort numerically descending and pick the latest semester available
        latest = sorted(valid_nums, key=lambda x: int(x) if x.isdigit() else 0)[-1]
        log(f"Auto-selected latest available semester: Sem {latest} (from {', '.join(valid_nums)})")
        return [latest]

    log("Could not detect semester automatically — continuing with current form selection.")
    return [""]


def select_semester(page, sem):
    """Select `sem` ('1'..'8') in the semester dropdown without touching Theme/Font combos."""
    if not sem:
        return True
    log(f"Selecting Semester {sem} …")

    # 1. Native <select>
    for sel_el in page.query_selector_all("select"):
        if not sel_el.is_visible():
            continue
        for opt in sel_el.query_selector_all("option"):
            txt = opt.inner_text().strip()
            if semester_matches(txt, sem):
                sel_el.select_option(label=opt.inner_text())
                log(f"  Selected '{txt}'")
                time.sleep(1)
                wait_for_extjs_load(page)
                return True

    # 2. ExtJS ComboBox triggers (skipping top bar Theme/Font widgets)
    triggers = page.query_selector_all(".x-form-trigger, .x-combo-trigger")
    for trig in triggers:
        if not trig.is_visible():
            continue
        is_header_widget = trig.evaluate("""el => {
            const box = el.closest('div, td, tr');
            const txt = box ? (box.innerText || '') : '';
            const inp = box ? box.querySelector('input') : null;
            const iv = inp ? (inp.value || '') : '';
            return /theme|azure|font/i.test(txt + ' ' + iv);
        }""")
        if is_header_widget:
            continue

        # Check if already selected
        cur_val = trig.evaluate("""el => {
            const inp = el.parentElement ? el.parentElement.querySelector('input') : null;
            return inp ? (inp.value || '').trim() : '';
        }""")
        if semester_matches(cur_val, sem):
            log(f"  Semester already set to '{cur_val}'.")
            return True

        safe_click(trig)
        time.sleep(0.9)
        list_items = page.query_selector_all(
            ".x-combo-list-item, .x-boundlist-item, .x-list-plain div"
        )
        for li in list_items:
            if not li.is_visible():
                continue
            txt = li.inner_text().strip()
            if semester_matches(txt, sem):
                safe_click(li)
                log(f"  Selected '{txt}'")
                time.sleep(1)
                wait_for_extjs_load(page)
                return True
        page.keyboard.press("Escape")

    # 3. Direct ExtJS ComboBox store selection fallback
    try:
        picked = page.evaluate("""(targetSem) => {
            if (typeof Ext === 'undefined') return null;
            const mgr = Ext.ComponentMgr || Ext.ComponentManager;
            if (!mgr) return null;
            const all = [];
            if (mgr.all && typeof mgr.all.each === 'function') mgr.all.each(c => all.push(c));
            else if (typeof mgr.each === 'function') mgr.each((id, c) => all.push(c));

            const romanMap = {'1':'I','2':'II','3':'III','4':'IV','5':'V','6':'VI','7':'VII','8':'VIII'};
            const rom = romanMap[String(targetSem)] || '';

            for (const cmp of all) {
                if (!cmp || !cmp.store || typeof cmp.store.each !== 'function') continue;
                const label = String(cmp.fieldLabel || cmp.name || '').toLowerCase();
                if (label.includes('theme') || label.includes('font')) continue;
                const df = cmp.displayField || 'text';
                const vf = cmp.valueField || 'value';
                let matchRec = null;
                cmp.store.each(r => {
                    const disp = String(r.get(df) || r.get(vf) || '').trim();
                    const reNum = new RegExp('\\\\b' + String(targetSem) + '\\\\b');
                    const reRom = rom ? new RegExp('\\\\b' + rom + '\\\\b', 'i') : null;
                    if (!matchRec && (reNum.test(disp) || (reRom && reRom.test(disp)))) {
                        matchRec = r;
                    }
                });
                if (matchRec && typeof cmp.setValue === 'function') {
                    cmp.setValue(matchRec.get(vf));
                    if (typeof cmp.fireEvent === 'function') {
                        cmp.fireEvent('select', cmp, matchRec, cmp.store.indexOf(matchRec));
                    }
                    return String(matchRec.get(df) || matchRec.get(vf));
                }
            }
            return null;
        }""", sem)
        if picked:
            log(f"  Selected '{picked}' via ExtJS API.")
            time.sleep(1)
            wait_for_extjs_load(page)
            return True
    except Exception:
        pass

    log(f"Could not find Semester {sem} in dropdown — skipping.")
    return False


# ── Form Filling Helpers ─────────────────────────────────────────────────────
def _get_radio_label(el):
    """Extract the human-readable label for a radio/ExtJS-radio element, including table headers."""
    return el.evaluate("""el => {
        const clean = s => (s || '').replace(/\\s+/g, ' ').trim();

        if (el.id) {
            const lbl = document.querySelector(`label[for="${CSS.escape(el.id)}"]`);
            if (lbl && clean(lbl.innerText)) return clean(lbl.innerText);
        }

        const parentLabel = el.closest('label');
        if (parentLabel && clean(parentLabel.innerText)) return clean(parentLabel.innerText);

        if (el.nextElementSibling && clean(el.nextElementSibling.innerText)) {
            return clean(el.nextElementSibling.innerText);
        }
        if (el.nextSibling && el.nextSibling.nodeType === 3 && clean(el.nextSibling.textContent)) {
            return clean(el.nextSibling.textContent);
        }
        if (el.parentElement && clean(el.parentElement.innerText) && clean(el.parentElement.innerText).length <= 40) {
            return clean(el.parentElement.innerText);
        }

        const td = el.closest('td, th');
        if (td) {
            const tdText = clean(td.innerText);
            if (tdText && tdText.length <= 40) return tdText;

            const tr = td.closest('tr');
            const table = td.closest('table');
            if (tr && table) {
                const colIdx = td.cellIndex;
                const headerRows = table.querySelectorAll('thead tr, tr');
                for (const hrow of headerRows) {
                    if (hrow === tr) break;
                    const cell = hrow.cells && hrow.cells[colIdx];
                    if (cell && clean(cell.innerText) && clean(cell.innerText).length <= 40) {
                        return clean(cell.innerText);
                    }
                }
            }
        }

        return clean(el.getAttribute('aria-label') || el.getAttribute('title') || el.value || '');
    }""")


def _has_rating_keyword(options):
    """Return True if at least one option contains a recognizable rating word."""
    all_words = set(RATING_PROFILES["5"]) | set(RATING_PROFILES["4"]) | set(RATING_PROFILES["3"]) | set(BAD_RATING_KEYWORDS)
    for _, txt in options:
        t = txt.lower()
        if any(re.search(rf"\b{re.escape(w)}\b", t) for w in all_words):
            return True
    return False


def _fill_extjs_grids_in_frame(frame, rating_pref):
    """Fill all ExtJS EditorGridPanel / GridPanel rating cells in `frame` (all rows & columns)."""
    try:
        res = frame.evaluate("""(ratingPref) => {
            if (typeof Ext === 'undefined') return { grids: 0, cells: 0 };

            const mgr = Ext.ComponentMgr || Ext.ComponentManager;
            if (!mgr) return { grids: 0, cells: 0 };

            const all = [];
            if (mgr.all && typeof mgr.all.each === 'function') mgr.all.each(c => all.push(c));
            else if (typeof mgr.each === 'function') mgr.each((id, c) => all.push(c));

            const prefKeywords = {
                '5': ['excellent', '5'],
                '4': ['very good', '4'],
                '3': ['good', '3'],
            };

            const pickComboValue = (fld, targetKey) => {
                if (!fld || !fld.store || typeof fld.store.each !== 'function') return targetKey;
                const vf = fld.valueField || 'value';
                const df = fld.displayField || 'text';
                const wants = prefKeywords[targetKey] || [targetKey];
                let matched = null;
                for (const w of wants) {
                    fld.store.each(r => {
                        if (matched !== null) return;
                        const disp = String(r.get(df) || r.get(vf) || '').toLowerCase().trim();
                        if (disp === w || disp.startsWith(w) || disp.includes(w)) {
                            matched = r.get(vf);
                        }
                    });
                    if (matched !== null) break;
                }
                return matched !== null && matched !== undefined ? matched : targetKey;
            };

            let gridCount = 0;
            let cellCount = 0;

            for (const cmp of all) {
                if (!cmp || typeof cmp.getStore !== 'function') continue;
                const store = cmp.getStore();
                if (!store || typeof store.getCount !== 'function' || store.getCount() === 0) continue;

                let cm = null;
                let cols = [];
                if (typeof cmp.getColumnModel === 'function') {
                    cm = cmp.getColumnModel();
                    if (cm && Array.isArray(cm.config)) cols = cm.config;
                } else if (Array.isArray(cmp.columns)) {
                    cols = cmp.columns;
                }
                if (!cols.length) continue;

                const hasAnyEditable = cm && typeof cm.isCellEditable === 'function'
                    ? cols.some((c, i) => c && !c.hidden && cm.isCellEditable(i, 0))
                    : false;

                const targetCols = [];
                cols.forEach((col, idx) => {
                    if (!col || col.hidden || !col.dataIndex) return;
                    if (col.id === 'numberer' || col.isNumberer) return;
                    const hdr = String(col.header || col.text || '').toLowerCase();
                    const di = String(col.dataIndex || '').toLowerCase();
                    if (/s\\.?no|sl\\.?no|param|question|criteria/.test(hdr) || /sno|slno|param/.test(di)) {
                        return;
                    }
                    if (hasAnyEditable && cm && !cm.isCellEditable(idx, 0)) {
                        return;
                    }
                    if (!hasAnyEditable && idx < 2) {
                        return;
                    }
                    const ed = col.editor || (typeof col.getEditor === 'function' ? col.getEditor() : null);
                    const fld = ed && ed.field ? ed.field : null;
                    targetCols.push({ col, idx, dataIndex: col.dataIndex, fld });
                });

                if (!targetCols.length) continue;
                gridCount++;

                for (let rIdx = 0; rIdx < store.getCount(); rIdx++) {
                    const rec = store.getAt(rIdx);
                    if (!rec) continue;
                    for (const tc of targetCols) {
                        const chosenKey = ratingPref === 'mix'
                            ? (Math.random() < 0.5 ? '5' : '4')
                            : ratingPref;
                        const val = pickComboValue(tc.fld, chosenKey);
                        rec.set(tc.dataIndex, val);
                        if (typeof cmp.fireEvent === 'function') {
                            cmp.fireEvent('afteredit', {
                                grid: cmp,
                                record: rec,
                                field: tc.dataIndex,
                                value: val,
                                originalValue: '',
                                row: rIdx,
                                column: tc.idx,
                            });
                        }
                        cellCount++;
                    }
                }
            }
            return { grids: gridCount, cells: cellCount };
        }""", rating_pref)
        if res and res.get("cells", 0) > 0:
            log(f"  ExtJS Grid API filled {res['cells']} cell(s) across {res['grids']} grid(s) (profile '{rating_pref}').")
            return res["cells"]
    except Exception as e:
        log(f"  ExtJS API grid fill skipped ({e}); falling back to DOM clicking …")

    # 2. DOM click fallback
    dom_filled = 0
    grid_rows = frame.query_selector_all(".x-grid3-row, .x-grid-row")
    if grid_rows:
        log(f"  Found {len(grid_rows)} DOM grid row(s) — clicking cells …")
    for row in grid_rows:
        if not row.is_visible():
            continue
        cells = row.query_selector_all("td.x-grid3-cell, td.x-grid3-col, td.x-grid-cell")
        if len(cells) <= 2:
            continue
        for cell in cells[2:]:
            if not cell.is_visible():
                continue
            try:
                cell.scroll_into_view_if_needed(timeout=3000)
                cell.click(timeout=3000)
                time.sleep(0.15)

                editor_sel = ".x-editor input, .x-grid-editor input, input.x-form-focus"
                editor = next((e for e in frame.query_selector_all(editor_sel) if e.is_visible()), None)
                if not editor:
                    cell.dblclick(timeout=3000)
                    time.sleep(0.15)
                    editor = next((e for e in frame.query_selector_all(editor_sel) if e.is_visible()), None)
                if not editor:
                    inline = cell.query_selector("input")
                    if inline and inline.is_visible():
                        editor = inline

                combo_items = [
                    (li, li.inner_text().strip())
                    for li in frame.query_selector_all(".x-combo-list-item, .x-boundlist-item")
                    if li.is_visible()
                ]
                if combo_items:
                    best = pick_best_option(combo_items, rating_pref)
                    if best:
                        safe_click(best)
                        dom_filled += 1
                        time.sleep(0.1)
                        continue

                if editor:
                    editor.fill(_choose_rating_key(rating_pref))
                    editor.press("Enter")
                    dom_filled += 1
                    time.sleep(0.1)
            except Exception:
                pass
    return dom_filled


def fill_feedback_form(page, rating_pref="5"):
    """Detect radio buttons, dropdowns, ExtJS grids, and textareas, and fill them."""
    log(f"Scanning form for rating controls (profile: {rating_pref}) …")
    filled = 0
    frames = [page.main_frame] + [f for f in page.frames if f != page.main_frame]

    for frame in frames:
        # 1. Standard HTML radio-button groups
        radio_groups = {}
        for r in frame.query_selector_all("input[type='radio']"):
            if not r.is_visible() or r.is_disabled():
                continue
            name = r.get_attribute("name") or f"__unnamed_{id(r)}"
            radio_groups.setdefault(name, []).append((r, _get_radio_label(r)))

        for group_name, options in radio_groups.items():
            best = pick_best_option(options, rating_pref)
            if best:
                chosen_txt = next((t for el, t in options if el == best), "")
                log(f"  Radio [{group_name}]: {[t for _, t in options]} -> '{chosen_txt}'")
                safe_click(best)
                filled += 1
                time.sleep(PAUSE_BETWEEN_ACTIONS)

        # 2. ExtJS radio groups
        for grp in frame.query_selector_all(".x-form-radio-group, .x-form-check-group"):
            btn_opts = [
                (btn, _get_radio_label(btn))
                for btn in grp.query_selector_all(".x-form-radio, input[type='radio']")
                if btn.is_visible() and not btn.is_disabled()
            ]
            best = pick_best_option(btn_opts, rating_pref)
            if best:
                chosen_txt = next((t for el, t in btn_opts if el == best), "")
                log(f"  ExtJS Radio: {[t for _, t in btn_opts]} -> '{chosen_txt}'")
                safe_click(best)
                filled += 1
                time.sleep(PAUSE_BETWEEN_ACTIONS)

        # 3. Native <select> rating dropdowns
        for sel_el in frame.query_selector_all("select"):
            if not sel_el.is_visible() or sel_el.is_disabled():
                continue
            opt_pairs = [
                (o, o.inner_text().strip())
                for o in sel_el.query_selector_all("option")
                if o.get_attribute("value")
            ]
            if not _has_rating_keyword(opt_pairs):
                continue
            best = pick_best_option(opt_pairs, rating_pref)
            if best:
                sel_el.select_option(value=best.get_attribute("value"))
                log(f"  Select: {[t for _, t in opt_pairs]} -> '{best.inner_text().strip()}'")
                filled += 1
                time.sleep(PAUSE_BETWEEN_ACTIONS)

        # 4. ExtJS rating combo-boxes (never touches Theme/Semester combos)
        for combo in frame.query_selector_all(".x-form-trigger, .x-combo-trigger"):
            if not combo.is_visible():
                continue
            try:
                safe_click(combo)
                time.sleep(0.6)
                item_opts = [
                    (li, li.inner_text().strip())
                    for li in frame.query_selector_all(".x-combo-list-item, .x-boundlist-item, .x-list-plain div")
                    if li.is_visible()
                ]
                if item_opts and _has_rating_keyword(item_opts):
                    best = pick_best_option(item_opts, rating_pref)
                    if best:
                        log(f"  ExtJS Combo: {[t for _, t in item_opts]} -> '{best.inner_text().strip()}'")
                        safe_click(best)
                        filled += 1
                        time.sleep(PAUSE_BETWEEN_ACTIONS)
                else:
                    page.keyboard.press("Escape")
            except Exception:
                pass

        # 5. ExtJS EditorGrid cells (Teacher Feedback matrix)
        filled += _fill_extjs_grids_in_frame(frame, rating_pref)

        # 6. Optional remarks textareas
        for ta in frame.query_selector_all("textarea"):
            if ta.is_visible() and not ta.is_disabled():
                ta.fill("Good")
                filled += 1
                time.sleep(PAUSE_BETWEEN_ACTIONS)

    log(f"Filled {filled} form control(s).")
    return filled


def click_submit_to_fill(page):
    """Click 'Submit To Fill Feedback' after selecting semester; return modal text if blocked."""
    log("Clicking 'Submit To Fill Feedback' …")
    selectors = [
        "button:has-text('Submit To Fill Feedback')",
        ".x-btn:has-text('Submit To Fill Feedback')",
        "a:has-text('Submit To Fill Feedback')",
        "span:has-text('Submit To Fill Feedback')",
        "input[value*='Submit To Fill Feedback' i]",
    ]
    for sel in selectors:
        btn = page.query_selector(sel)
        if btn and btn.is_visible():
            safe_click(btn)
            time.sleep(2.5)
            wait_for_extjs_load(page)
            return check_and_dismiss_modal(page)
    log("  ('Submit To Fill Feedback' button not shown — form may already be open.)")
    return check_and_dismiss_modal(page)


def _is_button_disabled(btn):
    try:
        if btn.is_disabled():
            return True
    except Exception:
        pass
    return btn.evaluate("""el => {
        if (el.disabled) return true;
        const wrap = el.closest('.x-btn, .x-item-disabled');
        return !!(wrap && wrap.classList.contains('x-item-disabled'));
    }""")


def submit_form(page):
    """Click the form's Save/Submit button (excluding 'Submit To Fill Feedback')."""
    log("Looking for Save / Submit button …")
    btn_selectors = [
        "button:has-text('Save')",    ".x-btn:has-text('Save')",
        "button:has-text('Submit')",  "input[type='submit']",
        "a:has-text('Submit')",       ".x-btn:has-text('Submit')",
    ]
    frames = [page.main_frame] + [f for f in page.frames if f != page.main_frame]
    for frame in frames:
        for sel in btn_selectors:
            for btn in frame.query_selector_all(sel):
                if not btn.is_visible():
                    continue
                txt = (btn.inner_text() or btn.get_attribute("value") or "").strip().lower()
                if "submit to fill" in txt:
                    continue
                if _is_button_disabled(btn):
                    log("  Save/Submit button is disabled (form already submitted or read-only).")
                    return False

                safe_click(btn)
                log(f"  Clicked '{txt or 'Save/Submit'}'.")
                time.sleep(2.5)
                wait_for_extjs_load(page)

                confirm_btns = page.query_selector_all(
                    "button:has-text('Yes'), button:has-text('OK'), "
                    "button:has-text('Confirm'), .x-btn:has-text('Yes')"
                )
                for cb in confirm_btns:
                    if cb.is_visible():
                        safe_click(cb)
                        log("  Confirmed dialog.")
                        time.sleep(1.5)
                check_and_dismiss_modal(page)
                return True

    path = save_screenshot(page, "submit_debug.png")
    log(f"Could not find an active Save/Submit button (see {path}).")
    return False


# ── Main ─────────────────────────────────────────────────────────────────────
def parse_args():
    parser = argparse.ArgumentParser(
        description="Dynamic PSNA iBoss EMS Student Feedback Automation (Semesters 1-8)."
    )
    parser.add_argument("-u", "--username", help="Student Roll No / Username")
    parser.add_argument("-p", "--password", help="Portal password (prompted securely if omitted)")
    parser.add_argument(
        "-s", "--semester",
        help="Target semester: 1-8, Roman I-VIII, comma list (e.g. 5,6), range (1-4), 'all', or 'auto'",
    )
    parser.add_argument(
        "-r", "--rating",
        choices=["5", "4", "3", "mix"],
        help="Rating level: 5 (Excellent), 4 (Very Good), 3 (Good), or mix (5 & 4)",
    )
    parser.add_argument(
        "--forms",
        choices=["both", "curriculum", "teacher"],
        default="both",
        help="Which feedback forms to process (default: both)",
    )
    parser.add_argument(
        "--headless",
        action="store_true",
        help="Run Chromium without a visible window",
    )
    return parser.parse_args()


def main():
    args = parse_args()
    print("=" * 64)
    print("  PSNA iBoss EMS — Dynamic Feedback Automation (Semesters 1-8)")
    print("=" * 64)
    print()

    username = (args.username or input("Enter your Student Roll No / Username: ")).strip()
    password = args.password or getpass.getpass("Enter your Password: ")
    if not username or not password:
        sys.exit("Username and password are required.")

    sem_input = args.semester
    if sem_input is None:
        sem_input = input(
            "Enter Semester (1-8, e.g. 3 or 1,2 or 'all', or press Enter for auto-detect): "
        ).strip()
    sem_mode, requested_sems = parse_semester_spec(sem_input)

    rating_pref = args.rating
    if rating_pref is None:
        r_in = input("Rating preference [5=Excellent, 4=Very Good, 3=Good, mix] (Enter for 5): ").strip().lower()
        rating_pref = r_in if r_in in ("5", "4", "3", "mix") else "5"

    forms_to_run = (
        ["Curriculum Feedback"] if args.forms == "curriculum"
        else ["Teacher Feedback"] if args.forms == "teacher"
        else FEEDBACK_FORM_KEYWORDS
    )

    with sync_playwright() as p:
        browser = p.chromium.launch(
            headless=args.headless,
            slow_mo=200,
        )
        context = browser.new_context(
            viewport={"width": 1280, "height": 800},
            ignore_https_errors=True,
        )
        page = context.new_page()

        do_login(page, username, password)
        save_screenshot(page, "after_login.png")

        for keyword in forms_to_run:
            print()
            print(f"{'─' * 56}")
            print(f"  Form: {keyword}")
            print(f"{'─' * 56}")

            if not navigate_to_feedback(page, keyword):
                log(f"Skipping '{keyword}' — could not open menu item.")
                continue

            target_sems = resolve_target_semesters(page, sem_mode, requested_sems)
            log(f"Target semester(s) for '{keyword}': {target_sems}")

            for idx, sem in enumerate(target_sems):
                if idx > 0:
                    # Re-open the form cleanly for each additional semester
                    page.goto(BASE_URL, wait_until="networkidle", timeout=20000)
                    time.sleep(1.5)
                    wait_for_extjs_load(page)
                    if not navigate_to_feedback(page, keyword):
                        break

                sem_label = f"Sem_{sem}" if sem else "Current"
                print(f"\n  [{keyword} | {sem_label}]")

                if sem and not select_semester(page, sem):
                    continue

                modal_msg = click_submit_to_fill(page)
                if modal_msg:
                    log(f"Portal message for {sem_label}: {modal_msg}")
                    if any(w in modal_msg.lower() for w in ("already", "not", "no ", "closed", "invalid", "unavailable")):
                        log(f"Skipping {sem_label} based on portal message.")
                        continue

                tag = f"{_safe_slug(keyword)}_{sem_label}"
                save_screenshot(page, f"before_fill_{tag}.png")

                count = fill_feedback_form(page, rating_pref)
                if count == 0:
                    save_screenshot(page, f"empty_form_{tag}.png")
                    log(f"No editable controls found for {sem_label} (may already be submitted or closed).")
                    continue

                save_screenshot(page, f"after_fill_{tag}.png")
                submit_form(page)
                save_screenshot(page, f"after_submit_{tag}.png")
                log(f"Completed '{keyword}' for {sem_label}!")

            page.goto(BASE_URL, wait_until="networkidle", timeout=20000)
            time.sleep(1.5)
            wait_for_extjs_load(page)

        print()
        print("=" * 64)
        print("  All requested feedback forms processed!")
        print(f"  Screenshots saved in: {os.path.abspath(SCREENSHOT_DIR)}")
        print("=" * 64)

        if not args.headless:
            input("\nPress Enter to close the browser …")
        browser.close()


if __name__ == "__main__":
    main()

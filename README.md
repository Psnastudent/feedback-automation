# PSNA iBoss EMS — Dynamic Feedback Automation

Automated Playwright tool for [PSNA iBoss EMS](https://psna.ibossems.com/student/) that fills both **Curriculum Feedback** and **Teacher Feedback** dynamically for **any student across Semesters 1 to 8**.

![Automation Workflow](assets/demo-workflow.png)

---

## Features

- **Works for All Semesters (`1` to `8`):** Auto-detects your active/latest semester from the portal dropdown, targets a specific semester (`1`–`8` or `I`–`VIII`), runs a custom list/range (`1,3,5` or `1-4`), or processes `all` available semesters.
- **Handles Both Feedback Types:**
  - **Curriculum Feedback:** Detects radio-button questions (including table-header scales) and picks your chosen positive rating (`Excellent`, `Very Good`, or `Good`).
  - **Teacher Feedback (Theory / Lab Grids):** Fills every row and every course/faculty column inside ExtJS `EditorGridPanel` / `GridPanel` matrices automatically.
- **Configurable Rating Profiles:** Choose `5` (`Excellent`), `4` (`Very Good`), `3` (`Good`), or `mix` (randomly mixes `5` and `4` across items).
- **Safe & Local:** Your Roll No and masked password (`getpass`) stay strictly on your own computer—nothing is saved or sent anywhere else.
- **Zero-Friction Windows Launcher:** `run.bat` automatically locates Python and installs `playwright` + Chromium on first launch.

---

## Demo Preview

### Interactive Terminal Run
![Interactive Terminal Demo](assets/demo-terminal.png)

### Curriculum & Teacher Feedback Auto-Fill Preview
![Forms Preview](assets/demo-forms-preview.png)

---

## How to Use

### Option 1: Quick Start on Windows (Recommended)

1. Install **Python 3.10+** from [python.org](https://www.python.org/downloads/) (check **Add Python to PATH** during install).
2. Download or clone this repository:
   ```bat
   git clone https://github.com/Psnastudent/feedback-automation.git
   cd feedback-automation
   ```
3. Double-click **`run.bat`** (or run `run.bat` in Command Prompt / PowerShell).
   - On the first run, `run.bat` automatically installs `playwright` and the Chromium browser.
4. When prompted in the terminal:
   - **Student Roll No / Username:** Enter your iBoss EMS Roll No (e.g., `23XX000`).
   - **Password:** Type your portal password (characters stay hidden for privacy) and press **Enter**.
   - **Semester:**
     - Press **Enter** (or type `auto`) to auto-detect your active/latest semester.
     - Type a number `1`–`8` (or Roman `I`–`VIII`) for a single semester.
     - Type `1,2` or `1-4` for multiple semesters, or `all` to check every semester in the dropdown.
   - **Rating Preference:** Press **Enter** for `5` (`Excellent`), or enter `4` (`Very Good`), `3` (`Good`), or `mix`.
5. Watch the visible Chromium window fill and submit both **Curriculum Feedback** and **Teacher Feedback**, then press **Enter** in the terminal when finished to close the browser.

### Option 2: Run Manually with Python (Windows / macOS / Linux)

```bash
git clone https://github.com/Psnastudent/feedback-automation.git
cd feedback-automation
pip install playwright
playwright install chromium
python fill_feedback.py
```

---

## CLI Options & Examples

You can also pass arguments directly to `run.bat` or `fill_feedback.py`:

| Flag | Values | Description |
| :--- | :--- | :--- |
| `-u`, `--username` | Roll No | Student Roll No / Username |
| `-p`, `--password` | Password | Portal password (prompted securely if omitted) |
| `-s`, `--semester` | `auto`, `all`, `1`–`8`, `I`–`VIII`, `1,3`, `1-4` | Target semester(s) |
| `-r`, `--rating` | `5`, `4`, `3`, `mix` | `5`=Excellent, `4`=Very Good, `3`=Good, `mix`=5 & 4 |
| `--forms` | `both`, `curriculum`, `teacher` | Which feedback forms to fill (default: `both`) |
| `--headless` | flag | Run Chromium without opening a visible window |

**Examples:**

```bat
:: Auto-detect current semester and fill with 5 (Excellent)
run.bat --semester auto --rating 5

:: Run across all available semesters with a mix of 5 and 4
run.bat --semester all --rating mix

:: Run only Teacher Feedback for Semester 3 with 4 (Very Good)
run.bat --semester 3 --forms teacher --rating 4
```

---

## Verification & Troubleshooting

- **Local Screenshots:** During a run, verification screenshots (`after_login.png`, `before_fill_*.png`, `after_fill_*.png`, `after_submit_*.png`) are saved locally inside `screenshots/` (ignored by `.gitignore` so your personal portal pages are never committed).
- **Already Submitted / Closed Semesters:** If a semester's feedback is already submitted or not open yet, the script detects the portal alert or disabled `Save` button, logs the message, and moves on to the next semester/form.
- **Menu or Form Not Found:** Check the image saved in `screenshots/` (`nav_debug_*.png` or `empty_form_*.png`) to see what the portal displayed.

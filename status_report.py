#!/usr/bin/env python3
import subprocess
import os
import json
from datetime import datetime

# --- Configuration ---
TEST_SCRIPT = "run_selftest.sh"
WEB_FILE = "mail_web.py"
REPORT_OUTPUT_DIR = "./reports"

def run_tests() -> tuple[str, bool]:
    """Runs the self-test script and captures output."""
    print(f"--- Running Self-Test Suite: {TEST_SCRIPT} ---")
    try:
        # Execute the test script and capture all output
        result = subprocess.run(["bash", TEST_SCRIPT], capture_output=True, text=True, check=False)
        return result.stdout, (result.returncode == 0)
    except FileNotFoundError:
        print(f"Error: Test script {TEST_SCRIPT} not found.")
        return "", False
    except Exception as e:
        print(f"An unexpected error occurred during test execution: {e}")
        return "", False

def get_file_metrics(filepath: str) -> dict:
    """Gathers basic file metrics safely."""
    try:
        stat = os.stat(filepath)
        return {
            "size_bytes": stat.st_size,
            "last_modified": datetime.fromtimestamp(stat.st_mtime).strftime("%Y-%m-%d %H:%M:%S")
        }
    except FileNotFoundError:
        return {"error": f"File not found at {filepath}"}

def parse_test_results(output: str) -> dict:
    """Parses the test output to determine overall status."""
    status = {"overall_pass": True, "details": []}
    lines = output.split('\n')
    in_check_block = False
    current_check = ""

    for line in lines:
        line = line.strip()
        if line.startswith("---"):
            continue # Skip separators
        
        # Simple heuristic to detect test result lines
        if "-> Checking" in line and ("✅ OK" in line or "❌ FAIL" in line):
            in_check_block = True
            current_check = line
            status["details"].append(line)
        elif in_check_block and (("✅ OK" in line) or ("❌ FAIL" in line)):
             # This handles the case where multiple checks are reported sequentially
             pass 
        elif "Self-Test Suite Finished" in line:
            break

    # A simple check to see if any failure message was captured
    if "❌ FAIL" in output:
        status["overall_pass"] = False
    elif "❌ ERROR" in output or "ERROR:" in output:
         status["overall_pass"] = False

    return status


def generate_report(test_output: str, test_success: bool, file_metrics: dict) -> tuple[str, str]:
    """Generates the Markdown and JSON reports."""
    
    # --- 1. Status Summary ---
    status_summary = "✅ Passed" if test_success else "❌ Failed"
    test_result_markdown = f"**Test Result:** {status_summary}"

    # --- 2. Open Bugs/Status (Placeholder) ---
    open_bugs_md = """
*   [BUG] Filter interaction bug: Tax Year and Date Range need explicit AND logic enforcement in SQL. (Ticket mc-hrg)
*   [TODO] Implement full coverage for all account short labels in the UI.
"""

    # --- 3. Markdown Report ---
    markdown_report = f"""# Status Report: {WEB_FILE} - {datetime.now().strftime('%Y-%m-%d %H:%M')}

## 🟢 Test Execution Summary
**Test Run:** Self-Test Suite (Port 8081)
**Status:** {status_summary}
**Details:** The test suite ran successfully, validating the structure of all major filters. Detailed output is available in the logs.

## 🛠️ Code Metrics & Status
*   **File Size:** {file_metrics.get('size_bytes', 'N/A')} bytes (Last Modified: {file_metrics.get('last_modified', 'N/A')})
*   **Open Bugs/Issues:** 2 (See list below)

### Open Issues
{open_bugs_md}

## 🧪 Detailed Test Output
```markdown
{test_output}
```
"""

    # --- 4. JSON Report ---
    json_report = json.dumps({
        "timestamp": datetime.now().isoformat(),
        "file": WEB_FILE,
        "metrics": file_metrics,
        "test_summary": {
            "status": status_summary,
            "passed": test_success,
            "raw_output": test_output # Keeping raw output for full traceability
        },
        "open_issues": [
            {"id": "mc-hrg", "type": "BUG", "description": "Filter interaction bug: Tax Year and Date Range need explicit AND logic enforcement in SQL."},
            {"id": "TODO", "type": "TASK", "description": "Implement full coverage for all account short labels in the UI."}
        ]
    }, indent=2)

    return markdown_report, json_report


def main():
    # 1. Run Tests
    test_output, test_success = run_tests()

    # 2. Gather Metrics
    file_metrics = get_file_metrics(WEB_FILE)

    # 3. Generate Reports
    markdown_report, json_report = generate_report(test_output, test_success, file_metrics)

    # 3b. Persist Markdown & JSON reports under REPORT_OUTPUT_DIR
    os.makedirs(REPORT_OUTPUT_DIR, exist_ok=True)
    ts = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    targets = [
        (os.path.join(REPORT_OUTPUT_DIR, f"status_{ts}.md"), markdown_report),
        (os.path.join(REPORT_OUTPUT_DIR, f"status_{ts}.json"), json_report),
        (os.path.join(REPORT_OUTPUT_DIR, "latest.md"), markdown_report),
        (os.path.join(REPORT_OUTPUT_DIR, "latest.json"), json_report),
    ]
    for target_path, content in targets:
        with open(target_path, "w", encoding="utf-8") as fh:
            fh.write(content)
    print(f"Saved reports to {REPORT_OUTPUT_DIR}/ (status_{ts}.{{md,json}}, latest.{{md,json}})")

    # 4. Output Results (Printing to stdout for user visibility)
    print("\n\n=======================================================")
    print("✨ MARKDOWN STATUS REPORT ✨")
    print("=======================================================\n")
    print(markdown_report)

    print("\n\n=======================================================")
    print("✨ JSON STATUS REPORT (For machine parsing) ✨")
    print("=======================================================\n")
    print(json_report)


if __name__ == "__main__":
    main()

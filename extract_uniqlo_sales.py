"""
Extract Uniqlo Japan monthly sales bulletin PDFs (Fast Retailing IR page)
into a single tidy CSV for SQL analysis.

Each bulletin covers a fiscal year (Sep -> Aug) and reports "% Change Over
Previous Year" for three metrics (Net Sales, Customer Numbers, Average
Purchase per Customer), for two store groupings (Same Stores + Online,
Own Stores + Online), across 12 months plus two half-year rollups and a
full-year rollup.

NOTE: each bulletin only contains written sales commentary for its single
most recent month (the month the bulletin was published for) -- not for
all 12 months in its table. That commentary is captured in `sales_comment`
and `other_info`, and will be null for every month except the one the PDF
was actually issued for.

Usage:
    python extract_uniqlo_sales.py /path/to/pdf/dir /path/to/output.csv
"""

import csv
import re
import sys
from pathlib import Path

import pdfplumber

# Row labels as they appear in the second column of the table, in table order
ROW_METRICS = ["Net Sales", "Customer Numbers", "Average Purchase"]

# The 12 fiscal-year month column headers appear in this order; each may be
# suffixed with "'YY" (e.g. "Sep '19") or bare (e.g. "Sep"), depending on
# the bulletin's year.
MONTH_ORDER = ["Sep", "Oct", "Nov", "Dec", "Jan", "Feb",
               "Mar", "Apr", "May", "Jun", "Jul", "Aug"]


def month_to_calendar_year(month_abbr: str, fiscal_end_year: int) -> int:
    """Sep-Dec belong to the calendar year before the fiscal end year;
    Jan-Aug belong to the fiscal end year itself."""
    if month_abbr in ("Sep", "Oct", "Nov", "Dec"):
        return fiscal_end_year - 1
    return fiscal_end_year


def parse_fiscal_end_year(page_text: str) -> int:
    match = re.search(r"Year to August (\d{4})", page_text)
    if not match:
        raise ValueError("Could not find 'Year to August YYYY' in PDF text")
    return int(match.group(1))


def parse_report_month_year(page_text: str) -> tuple[str, int]:
    """The sales comment always starts with '<Month> <YYYY> same-store
    sales...' -- extract which specific month/year this bulletin's
    commentary applies to."""
    match = re.search(
        r"(January|February|March|April|May|June|July|August|September|"
        r"October|November|December)\s+(\d{4})\s+same-store sales",
        page_text,
    )
    if not match:
        return None, None
    month_name, year = match.group(1), int(match.group(2))
    month_abbr = month_name[:3]
    return month_abbr, year


def parse_sales_comment(page_text: str) -> str:
    match = re.search(
        r"Sales Comment\n(.*?)(?:\nOther Information|\n\*\*Comment\*\*|$)",
        page_text, re.DOTALL,
    )
    return match.group(1).strip().replace("\n", " ") if match else None


def parse_other_info(page_text: str) -> str:
    match = re.search(
        r"Other Information\n(.*?)(?:\n% Change Over Previous Year|"
        r"\nSame Stores \+|\nData target|$)",
        page_text, re.DOTALL,
    )
    return match.group(1).strip().replace("\n", " ") if match else None


def extract_bulletin(pdf_path: Path) -> list[dict]:
    with pdfplumber.open(pdf_path) as pdf:
        page = pdf.pages[0]
        page_text = page.extract_text()
        tables = page.extract_tables()

    fiscal_end_year = parse_fiscal_end_year(page_text)
    comment_month, comment_year = parse_report_month_year(page_text)
    sales_comment = parse_sales_comment(page_text)
    other_info = parse_other_info(page_text)

    data_table = tables[0]  # first table always holds the numeric grid

    # Row indices: 0 = title row, 1 = month headers, 2-4 = Same Stores
    # (Net Sales, Customer Numbers, Average Purchase), 5-7 = Own Stores
    same_rows = data_table[2:5]
    own_rows = data_table[5:8]

    # Column layout (0-indexed) is NOT 12 contiguous month columns:
    # 0-1: row labels
    # 2-7:   Sep, Oct, Nov, Dec, Jan, Feb
    # 8:     "Six months to Feb" rollup  <-- must be skipped
    # 9-14:  Mar, Apr, May, Jun, Jul, Aug
    # 15:    "Six months to Aug" rollup  <-- must be skipped
    # 16:    "Year to Aug" rollup        <-- must be skipped
    MONTH_COL_INDICES = [2, 3, 4, 5, 6, 7, 9, 10, 11, 12, 13, 14]

    rows_out = []
    for store_type, metric_rows in (("same_store", same_rows), ("own_store", own_rows)):
        for metric_label, row in zip(ROW_METRICS, metric_rows):
            monthly_values = [row[i] for i in MONTH_COL_INDICES]
            for month_abbr, value in zip(MONTH_ORDER, monthly_values):
                calendar_year = month_to_calendar_year(month_abbr, fiscal_end_year)
                is_comment_month = (month_abbr == comment_month and
                                     calendar_year == comment_year)
                rows_out.append({
                    "report_year": calendar_year,
                    "report_month": month_abbr,
                    "fiscal_year_end": fiscal_end_year,
                    "store_type": store_type,
                    "metric": metric_label,
                    "yoy_pct_change": float(value) if value else None,
                    "sales_comment": sales_comment if is_comment_month else None,
                    "other_info": other_info if is_comment_month else None,
                    "source_file": pdf_path.name,
                })
    return rows_out


def main():
    if len(sys.argv) != 3:
        print("Usage: python extract_uniqlo_sales.py <pdf_dir> <output_csv>")
        sys.exit(1)

    pdf_dir = Path(sys.argv[1])
    output_csv = Path(sys.argv[2])

    all_rows = []
    for pdf_path in sorted(pdf_dir.glob("*.pdf")):
        print(f"Parsing {pdf_path.name} ...")
        try:
            all_rows.extend(extract_bulletin(pdf_path))
        except Exception as e:
            print(f"  FAILED: {e}")

    if not all_rows:
        print("No rows extracted.")
        sys.exit(1)

    fieldnames = list(all_rows[0].keys())
    with open(output_csv, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(all_rows)

    print(f"\nWrote {len(all_rows)} rows to {output_csv}")


if __name__ == "__main__":
    main()

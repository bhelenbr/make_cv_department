#!/usr/bin/env python3
"""
Sync a directory of make_cv faculty folders with a faculty spreadsheet.

For every row in the spreadsheet, a folder named
    "Lastname, Firstname - EmployeeID"
is created with `make_cv -b` if it does not already exist. In every faculty
folder, "employeeid = <ID>" is set in make_cv/PersonalData/personal_data.txt.

In every faculty folder, make_cv/PersonalData/ContactInfo.tex is then filled
in from the spreadsheet (name, \\mynames, email, phone and webpage), but only
where the file still holds make_cv's template placeholders (Jane U. Doe,
Doe/J, myemail@somewhere.edu, (xxx) xxx-xxxx, https://mysite/). Anything a
faculty member has already changed is left alone.

Usage:
    python sync_faculty_folders.py CU_BH_MONTHLY_FACULTY_DATA.xls [target_dir]
        [--archive Archived] [--dry-run] [--no-contact]
"""

import argparse
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pandas as pd

ID_PATTERN = re.compile(r" - (\S+)$")   # employee ID at the end of a folder name
PERSONAL_DATA = Path("make_cv") / "PersonalData" / "personal_data.txt"


def write_employee_id(folder, emp_id, dry_run=False):
    """Set "employeeid = <id>" in the folder's personal_data.txt.

    Replaces an existing employeeid line, or appends one, leaving the other
    IDs (googleid, scopusid, orcid, ...) untouched. Writes only if the file
    changes; returns True if it changed (or would, with dry_run).
    """
    path = folder / PERSONAL_DATA
    old = path.read_text() if path.is_file() else None
    text = old if old is not None else "# Personal data (IDs) for make_cv\n"
    line = f"employeeid = {emp_id}"
    pattern = re.compile(r"(?im)^[ \t]*employeeid[ \t]*=.*$")
    if pattern.search(text):
        text = pattern.sub(line, text, count=1)
    else:
        if text and not text.endswith("\n"):
            text += "\n"
        text += line + "\n"
    if text == old:
        return False
    if not dry_run:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    return True


def _clean(value):
    return "" if pd.isna(value) else str(value).strip()


def read_faculty(xls):
    """Return {employee_id: {"folder", "first", "last", "email", "phone", "web"}}.

    Reads the monthly faculty export: a title row, then a header row with
    ID, First Name, Last, Email, Phone, ... The webpage column's header is a
    truncated link ('https://www.clarkson.edu/peop...).
    """
    df = pd.read_excel(xls, header=1, dtype=str)
    df.columns = [str(c).strip() for c in df.columns]
    web = next((c for c in df.columns if c.lstrip("'").startswith("http")), None)
    missing = [c for c in ("ID", "First Name", "Last", "Email", "Phone") if c not in df.columns]
    if web is None:
        missing.append("webpage ('https://...)")
    if missing:
        sys.exit(f"Missing expected column(s) in spreadsheet: {', '.join(missing)}")

    df = df.dropna(subset=["ID", "First Name", "Last"])
    faculty = {}
    for _, row in df.iterrows():
        emp_id, first, last = (_clean(row[c]) for c in ("ID", "First Name", "Last"))
        if not emp_id or not first or not last:
            continue
        name = f"{last}, {first} - {emp_id}"
        # Strip characters that are illegal in file names on Windows/macOS
        name = re.sub(r'[\\/:*?"<>|]', "", name)
        faculty[emp_id] = {
            "folder": name, "first": first, "last": last,
            "email": _clean(row["Email"]),
            "phone": _clean(row["Phone"]),
            "web": _clean(row[web]),
        }
    return faculty


# --- ContactInfo.tex -------------------------------------------------------

CONTACT_INFO = Path("make_cv") / "PersonalData" / "ContactInfo.tex"

# Placeholders in make_cv's template ContactInfo.tex
DEFAULT_ADDRESS = "Somewhere University, Somewhere, XX 16753"
DEFAULT_NAME = re.compile(r"Jane U\.?\\?\s*Doe(, Ph\.D\.)?")
DEFAULT_MYNAMES = re.compile(r"\\mynames\{\s*Doe/J\s*\}")
DEFAULT_EMAIL = "myemail@somewhere.edu"
DEFAULT_EMAIL2 = "mymail@clarkson.edu"
DEFAULT_PHONE = "(xxx) xxx-xxxx"
DEFAULT_WEB = "https://mysite/"
DEFAULT_WEB2 = "https://sites.clarkson.edu/"
DEFAULT_LINKEDIN = "https://www.linkedin.com/in/copylinkhere/"

LATEX_SPECIAL = {"&": r"\&", "%": r"\%", "$": r"\$", "#": r"\#", "_": r"\_",
                 "{": r"\{", "}": r"\}", "~": r"\textasciitilde{}",
                 "^": r"\textasciicircum{}", "\\": r"\textbackslash{}"}


def latex_escape(text):
    return "".join(LATEX_SPECIAL.get(ch, ch) for ch in text)


def format_phone(phone):
    """Turn 315/268-4429, 315.268.4429, 3152684429 ... into (315) 268-4429."""
    digits = re.sub(r"\D", "", phone)
    if len(digits) == 11 and digits.startswith("1"):
        digits = digits[1:]
    if len(digits) == 10:
        return f"({digits[:3]}) {digits[3:6]}-{digits[6:]}"
    return phone


def update_contact_info(folder, info, dry_run=False):
    """Fill template placeholders in ContactInfo.tex from spreadsheet info.

    Returns the list of fields that were (or would be) changed.
    """
    path = folder / CONTACT_INFO
    if not path.is_file():
        return []
    text = path.read_text(encoding="utf-8")
    new = text
    changed = []

    first, last = info["first"], info["last"]
    if DEFAULT_MYNAMES.search(new):
        initial = first[0].upper()
        new = DEFAULT_MYNAMES.sub(lambda m: f"\\mynames{{{latex_escape(last)}/{initial}}}", new)
        changed.append("mynames")
    if DEFAULT_NAME.search(new):
        full = latex_escape(f"{first} {last}")
        new = DEFAULT_NAME.sub(lambda m: full, new)
        changed.append("name")
    if info["email"] and DEFAULT_EMAIL in new:
        new = new.replace(DEFAULT_EMAIL, info["email"])
        changed.append("email")
    if info["email"] and DEFAULT_EMAIL2 in new:
        new = new.replace(DEFAULT_EMAIL2, info["email"])
        changed.append("email")
    if info["phone"] and DEFAULT_PHONE in new:
        new = new.replace(DEFAULT_PHONE, latex_escape(format_phone(info["phone"])))
        changed.append("phone")
    if info["web"] and DEFAULT_WEB in new:
        # Inside \href{...}, only % and # need escaping
        url = info["web"].replace("%", r"\%").replace("#", r"\#")
        new = new.replace(DEFAULT_WEB, url)
        changed.append("webpage")
    DW2 = DEFAULT_WEB2+first+ "-" +last
    if info["web"] and DW2 in new:
        # Inside \href{...}, only % and # need escaping
        url = info["web"].replace("%", r"\%").replace("#", r"\#")
        new = new.replace(DW2, url)
        changed.append("webpage")
    if DEFAULT_LINKEDIN in new:
        initial = first[0].upper()
        new = new.replace(DEFAULT_LINKEDIN, f"https://www.linkedin.com/in/{first.lower()}-{last.lower()}/")
        changed.append("LinkedIn")
    if DEFAULT_ADDRESS in new:
        new = new.replace(DEFAULT_ADDRESS, "Clarkson University, Potsdam, NY 13699")
        changed.append("address")

    if changed and not dry_run:
        path.write_text(new, encoding="utf-8")
    return changed


def unique_path(path):
    """Return path, or path with ' (2)', ' (3)', ... appended if it exists."""
    if not path.exists():
        return path
    n = 2
    while True:
        candidate = path.with_name(f"{path.name} ({n})")
        if not candidate.exists():
            return candidate
        n += 1


def main():
    p = argparse.ArgumentParser(description=__doc__,
                                formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("xlsx", help="monthly faculty data spreadsheet (.xls)")
    p.add_argument("target", nargs="?", default=".",
                   help="directory holding the faculty folders (default: current)")
    p.add_argument("--archive", default="Archived",
                   help="name of archive subfolder (default: Archived)")
    p.add_argument("--dry-run", action="store_true",
                   help="show what would happen without changing anything")
    p.add_argument("--no-contact", action="store_true",
                   help="don't fill in ContactInfo.tex")
    args = p.parse_args()

    target = Path(args.target).resolve()
    if not target.is_dir():
        sys.exit(f"Target directory does not exist: {target}")
    archive = target / args.archive

    records = read_faculty(args.xlsx)
    faculty = {emp_id: r["folder"] for emp_id, r in records.items()}
    id_of = {name: emp_id for emp_id, name in faculty.items()}
    wanted = set(faculty.values())
    print(f"{len(faculty)} faculty in spreadsheet")

    # Existing folders (ignore the archive folder and hidden folders)
    existing = [d for d in target.iterdir()
                if d.is_dir() and d.name != args.archive and not d.name.startswith(".")]

    created = renamed = archived = 0
    present = {d.name for d in existing}

    # 1. Rename folders whose employee ID matches but whose name changed
    for d in existing:
        if d.name in wanted:
            continue
        m = ID_PATTERN.search(d.name)
        if m and m.group(1) in faculty and faculty[m.group(1)] not in present:
            new = target / faculty[m.group(1)]
            print(f"RENAME   {d.name}  ->  {new.name}")
            if not args.dry_run:
                d.rename(new)
            present.discard(d.name)
            present.add(new.name)
            renamed += 1

    # 2. Archive folders that don't belong to anyone in the spreadsheet
    for name in sorted(present - wanted):
        dest = unique_path(archive / name)
        print(f"ARCHIVE  {name}  ->  {args.archive}/{dest.name}")
        if not args.dry_run:
            archive.mkdir(exist_ok=True)
            shutil.move(str(target / name), str(dest))
        archived += 1

    # 3. Create missing folders with make_cv -b
    failed = []
    for name in sorted(wanted - present):
        print(f"CREATE   {name}")
        if args.dry_run:
            created += 1
            continue
        result = subprocess.run(["make_cv", "-b", name], cwd=target)
        if result.returncode == 0 and (target / name).is_dir():
            created += 1
        else:
            failed.append(name)

    # 4. Set the employee ID and fill template placeholders in ContactInfo.tex
    ids = contacts = 0
    for name in sorted(wanted):
        folder = target / name
        if not folder.is_dir():
            continue   # dry run, or make_cv -b failed
        if write_employee_id(folder, id_of[name], args.dry_run):
            print(f"ID       {name}")
            ids += 1
        if args.no_contact:
            continue
        changed = update_contact_info(folder, records[id_of[name]], args.dry_run)
        if changed:
            print(f"CONTACT  {name}: {', '.join(changed)}")
            contacts += 1

    print(f"\nDone{' (dry run)' if args.dry_run else ''}: "
          f"{created} created, {renamed} renamed, {archived} archived, "
          f"{len(wanted & present) - renamed} already up to date, "
          f"{ids} employee IDs set, {contacts} ContactInfo.tex updated")
    if failed:
        print(f"{len(failed)} folder(s) failed to create:")
        for name in failed:
            print(f"   {name}")
        sys.exit(1)


if __name__ == "__main__":
    main()

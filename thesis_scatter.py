#! /usr/bin/env python3

import os,sys,platform,shutil
import pandas as pd
import argparse
from pathlib import Path

from make_cv.copy_with_timestamp import copy_with_timestamp
from make_cv.stringprotect import abbreviate_name
from merge_df import merge_and_dedup, mark_existing_status, STATUS_COL
from faculty_folder import display_name

def modify_title_for_coadvising(row, faculty_abbrev):
	a1 = row.get("Advisor 1")
	a2 = row.get("Advisor 2")

	# Only modify if there are two advisors
	if pd.notna(a1) and pd.notna(a2):
		if a1 == faculty_abbrev and a2 != faculty_abbrev:
			return f"{row['Title']} (co-advised with {a2})"
		elif a2 == faculty_abbrev and a1 != faculty_abbrev:
			return f"{row['Title']} (co-advised with {a1})"

	return row["Title"]

parser = argparse.ArgumentParser(description='This script scatters the thesis data to the faculty thesis files')
parser.add_argument('file', help='the name of the file to scatter')
parser.add_argument('destination', help='the destination folder')
parser.add_argument('-y', '--year',type=int,help='the calendar year of data to be scattered')
args = parser.parse_args()

facultyFolder = args.destination
source = args.file
backup_dir = "make_cv/Backups"
destination = "Scholarship" +os.sep +"thesis data.xlsx"
destination_committee = "Scholarship" +os.sep +"thesis committee data.xlsx"

# Columns we care about
output_columns = ["Student","Title","Year","Degree"]

theses = pd.read_excel(source)
theses = theses.rename(columns={"Degree Date": "Year"})

if args.year:
	theses = theses[theses["Year"].astype(int) >= args.year]

theses = theses[theses['Status'].str.match('Published by ProQuest')]
theses['Degree'] = theses['Degree'].apply(lambda x: x.replace("Master of Arts", "MA"))
theses['Degree'] = theses['Degree'].apply(lambda x: x.replace("Master of Science", "MS"))
theses['Degree'] = theses['Degree'].apply(lambda x: x.replace("Doctor of Philosophy", "PhD"))
for col in ["Advisor 1", "Advisor 2"]:
	theses[col] = theses[col].apply(lambda x: x.replace("Dr. ", "") if pd.notna(x) else x)
	theses[col] = theses[col].apply(lambda x: abbreviate_name(x,first_initial_only=True) if pd.notna(x) else x)

for ncol in range(1,11):
	colname = f"Committee member {ncol}"
	if colname in theses.columns:
		theses[colname] = theses[colname].apply(lambda x: x.replace("Dr. ", "") if pd.notna(x) else x)
		theses[colname] = theses[colname].apply(lambda x: abbreviate_name(x,first_initial_only=True) if pd.notna(x) else x)
theses['Student'] = theses['Student Last Name'] + ", " + theses['Student First Name']


faculty_path = Path(facultyFolder)
if not faculty_path.is_dir():
	print(f"Error: destination '{facultyFolder}' is not a directory")
	sys.exit(2)

# Map each abbreviated faculty name ("B. Helenbrook") to its folder(s).
# Folder names may carry an employee ID ("Last, First - EMPLID"), so drop it first.
folders_by_abbrev = {}
for faculty_dir in faculty_path.iterdir():
	if faculty_dir.is_dir() and "," in faculty_dir.name:
		abbrev = abbreviate_name(display_name(faculty_dir.name), first_initial_only=True)
		folders_by_abbrev.setdefault(abbrev, []).append(faculty_dir)

# Loop over the advisor names that appear in the data
advisor_names = sorted(set(theses["Advisor 1"].dropna()) | set(theses["Advisor 2"].dropna()))
no_folder = []

for abbrev in advisor_names:
	print(f'Adding theses for {abbrev} ', end='')

	folders = folders_by_abbrev.get(abbrev, [])
	if not folders:
		print("— no faculty folder")
		no_folder.append(abbrev)
		continue
	if len(folders) > 1:
		print("— skipped, matches more than one folder: " + "; ".join(f.name for f in folders))
		continue
	faculty_dir = folders[0]

	# Get entries for this advisor
	entries = theses[(theses["Advisor 1"] == abbrev) | (theses["Advisor 2"] == abbrev)].copy()

	# Modify thesis titles for co-advised cases
	entries["Title"] = entries.apply(modify_title_for_coadvising,axis=1,faculty_abbrev=abbrev)

	toAppend = entries[output_columns]

	filename = faculty_dir / destination

	if filename.is_file():
		backup_path = faculty_dir / backup_dir
		copy_with_timestamp(filename, str(backup_path))
		existing_data = pd.read_excel(filename, sheet_name='Data')
		mark_existing_status(existing_data)
	else:
		existing_data = pd.DataFrame(columns=output_columns)

	result = (
		merge_and_dedup([existing_data, toAppend], ignore_cols=['Title','Comments','Start Date'], status_col=STATUS_COL)
		.sort_values(by=["Year", "Degree", "Student"])
	)

	with pd.ExcelWriter(filename) as writer:
		result.to_excel(writer, sheet_name='Data', index=False)

	print(f"({faculty_dir.name}) appended {result.shape[0] - existing_data.shape[0]}")

if no_folder:
	print(f"\nAdvisors with no faculty folder ({len(no_folder)}): " + "; ".join(no_folder))


# Now output the thesis data for committee members, which may include faculty who are not advisors.  This is similar to the above, but we don't modify titles for co-advising
# Loop over the committee names that appear in the data
output_columns = ["Student","Title","Year","Degree","Advisor 1","Advisor 2"]

jury_names = set()
for ncol in range(1,11):
	colname = f"Committee member {ncol}"
	if colname in theses.columns:
		theses[colname] = theses[colname].apply(lambda x: x.replace("Dr. ", "") if pd.notna(x) else x)
		theses[colname] = theses[colname].apply(lambda x: abbreviate_name(x,first_initial_only=True) if pd.notna(x) else x)
	jury_names.update(set(theses[colname].dropna()))
jury_names = sorted(jury_names)

no_folder = []

for abbrev in jury_names:
	print(f'Adding thesis committees for {abbrev} ', end='')

	folders = folders_by_abbrev.get(abbrev, [])
	if not folders:
		print("— no faculty folder")
		no_folder.append(abbrev)
		continue
	if len(folders) > 1:
		print("— skipped, matches more than one folder: " + "; ".join(f.name for f in folders))
		continue
	faculty_dir = folders[0]

	# Get entries for this committee member
	inrow = pd.Series(False, index=theses.index)
	for ncol in range(1, 11):
		colname = f"Committee member {ncol}"
		if colname in theses.columns:
			inrow |= theses[colname] == abbrev
	entries = theses[inrow]

	# Modify thesis titles for co-advised cases
	toAppend = entries[output_columns]

	filename = faculty_dir / destination_committee

	if filename.is_file():
		backup_path = faculty_dir / backup_dir
		copy_with_timestamp(filename, str(backup_path))
		existing_data = pd.read_excel(filename, sheet_name='Data')
		mark_existing_status(existing_data)
	else:
		existing_data = pd.DataFrame(columns=output_columns)

	result = (
		merge_and_dedup([existing_data, toAppend], ignore_cols=['Title','Comments','Start Date'], status_col=STATUS_COL)
		.sort_values(by=["Year", "Degree", "Student"])
	)

	with pd.ExcelWriter(filename) as writer:
		result.to_excel(writer, sheet_name='Data', index=False)

	print(f"({faculty_dir.name}) appended thesis committees {result.shape[0] - existing_data.shape[0]}")

if no_folder:
	print(f"\nCommittee members with no faculty folder ({len(no_folder)}): " + "; ".join(no_folder))
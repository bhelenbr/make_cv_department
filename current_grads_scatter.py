#! /usr/bin/env python3

import os,sys,platform,shutil
import pandas as pd
import numpy as np
import datetime
import xlsxwriter
import re
from datetime import date
from pathlib import Path

from make_cv.copy_with_timestamp import copy_with_timestamp
from merge_df import mark_existing_status, finish_status, STATUS_COL

pd.options.mode.chained_assignment = None  # default='warn'

# This reads the current student data then rewrites with updated notes
# You may have to install pandas: pip3 install pandas
# Python code to scatter current student data
# First argument is file to scatter

source = sys.argv[1]
file_destination = sys.argv[2]
emplid_file = Path("make_cv") / "PersonalData" / "personal_data.txt"
backup_dir = Path("make_cv") / "Backups"

df = pd.read_excel(source,skiprows=1,dtype={'ID': str}, engine="xlrd")
df = df[df["Career"]=="GRAD"]

df.drop(columns=['ID','Email','Career','Advisor','Email.1'], inplace=True)
df = df.fillna("")
destination = "Scholarship" +os.sep +"current student data.xlsx"
faculty_path = Path(file_destination)
if not faculty_path.is_dir():
	print(f"Error: destination '{file_destination}' is not a directory")
	sys.exit(2)

for faculty_dir in faculty_path.iterdir():
	if not faculty_dir.is_dir():
		continue
	FacultyName = faculty_dir.name
	if FacultyName.find(",") > -1:
		print(f'Adding graduate advisees for {FacultyName}: ', end="")

		# Get employee id
		personal_file = faculty_dir / emplid_file
		if not personal_file.is_file():
			print(' (missing personal_data.txt)')
			continue
		try:
			personal_file_text = personal_file.read_text() 
			employee_id = int(re.search(r'employeeid[ \t]*=[ \t]*(\d+)', personal_file_text, re.IGNORECASE).group(1))
		except Exception:
			print(' (invalid employee_id)')
			continue

		# Get entries for this faculty
		entries = df.loc[df['Advisor ID'].astype(int) == employee_id]
		if entries.shape[0] > 0:
			entries["Student Name"] = entries["Last"] + ", " + entries["First Name"]
			entries["Current Program"] = entries["Acad Plan"]
			entries["Start Date"] = pd.to_datetime(str(date.today()))
			entries = entries.drop(columns=["Last","First Name","Acad Plan","Advisor ID"])
			entries.sort_values(by=['Current Program','Start Date'],inplace=True)
			

			filename = faculty_dir / destination
			if Path(filename).is_file():
				backup_path = faculty_dir / backup_dir
				copy_with_timestamp(filename, str(backup_path))
				existing_data = pd.read_excel(filename, sheet_name="Data")
				mark_existing_status(existing_data)
				if 'Title' in existing_data.columns:
					join_cols = ['Student Name', 'Current Program', 'Start Date']
					entries = entries.merge(existing_data.drop(columns=[STATUS_COL]), on=join_cols, how='left', sort=False)
				# A student already in the file (same name and program) keeps their status
				status_cols = ['Student Name', 'Current Program']
				if all(c in existing_data.columns for c in status_cols):
					old_status = existing_data.drop_duplicates(subset=status_cols)[status_cols + [STATUS_COL]]
					entries = entries.drop(columns=[STATUS_COL], errors='ignore').merge(old_status, on=status_cols, how='left', sort=False)
			entries = finish_status(entries)
			with pd.ExcelWriter(filename,date_format='YYYY-MM-DD', datetime_format='YY-MM-DD') as writer:
				entries.to_excel(writer,sheet_name='Data',index=False)
			print(f'{entries.shape[0]} entries')
		else:
			print('No entries')

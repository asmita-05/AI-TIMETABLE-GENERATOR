📘 Automatic Timetable Generator (AI + OR-Tools)

A Python-based automatic timetable scheduling system that generates conflict-free timetables using Google OR-Tools.
The project reads data from CSV files (teachers, subjects, rooms, sections, timeslots), validates them, applies natural-language updates, and produces final timetables in CSV and Excel formats.

Key Features:
•OR-Tools CP-SAT–based timetable solver
•AI-powered natural language updater for modifying CSV data
•CSV auto-detect and data validation/fixing
•Flat & grid timetable Excel export
•Supports teacher availability, room constraints, double periods, hours per week, and more
Tech Used: Python, OR-Tools, Pandas, OpenPyXL

🔧 Prerequisites (Install Before Running)
1. Python 3.8+
2. Install required Python modules:
       ortools,pandas,openpyxl,csv,re,argparse,os,sys
3. Folder structure must be same as given in the file.
4. Tkinter

How to run:
After installing prerequisites
    cd project
    python main.py
       

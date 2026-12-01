# Moving a school off the reference ERP (a Google Sheet) into AcademicOS

ERP-1..ERP-5. This is the checklist for the school's principal, or for whoever holds the school's sheet. Nothing here
is specific to one school: any school whose office keeps students, fees and salaries in a spreadsheet follows it.

**Do not email, post or paste these files anywhere.** Upload them yourself, signed in as the principal, at
`/school/onboarding`. The raw file is deleted when you apply it, remove it, or after 14 days. Test and demo data
in this repository is synthetic; the school's real rows never go into git, a pull request or a chat.

## 1. Export each tab as CSV

In the Google Sheet, open a tab, then File > Download > Comma-separated values (.csv). One file per tab.
Excel (.xlsx) also works. **Before uploading, delete any column called Username, Password, PIN or similar.**
AcademicOS refuses a file that has one and says so: it never needs the old passwords, and each student, parent and
teacher gets a new sign-in of their own.

| Upload (wizard name) | Take it from the tab | Columns that are read (any of the usual spellings) | Needed first |
|---|---|---|---|
| Classes and sections | Students Details (or write it by hand) | Class, Section. `LKG`, `UKG`, `Nursery`, `1st`, `10th`, `Class 5`, `VIII` all work | none |
| Students | Students Details | AdmNo, Name, Class, Section, Gender, FatherName, Phone (parent), Status, Bus | Classes and sections |
| Fee master | Finance > Fee Master | Class, Tuition, Transport, Other, **and a Due date you add** (the ERP has none) | Classes |
| Opening fee position | Finance > Detailed Fee and Due Report | AdmNo, Previous Due, Concession, Paid, Last Paid | Students, Fee master |
| Staff list | Staff Details | StaffID, Name, Department, Designation, Phone, JoiningDate | none |
| Monthly salary sheet | Salaries | StaffID, Month (2026-05), BasicPay, Allowances, Deductions | Staff list |

Ignored on purpose (reported as "not understood", never stored): NetSalary (AcademicOS works it out), bank account,
PAN, Aadhaar, Username, Password.

## 2. Upload in this order

1. Classes and sections, then Students. Check the preview: row errors name the row and say what to fix.
2. Fee master. Add one `Due` column (for example the first day of each term) before uploading.
3. Opening fee position. This records what each student owed from last year, any concession, and what they have
   already paid this year as opening-balance receipts (method "other", remarks "Brought from the school's earlier
   system"). Re-uploading the same file adds nothing.
4. Staff list, then the salary sheet. Salary months arrive as **drafts**; the principal (or a teacher given payroll)
   approves and marks them paid in AcademicOS. The person who prepared a month cannot approve it, unless they are the
   principal.

Every upload is a preview first. Nothing is written until you press Apply. Apply "all or nothing", or "valid rows
only" and fix the rest from the downloaded rows-to-fix file.

## 3. What the old ERP did that AcademicOS now does differently

- Passwords are never stored in a sheet or shown. Sign-in is by invite, PIN slip or code, with lockout.
- A receipt is never edited or deleted: a wrong one is cancelled with a reason and its number stays.
- Roles are enforced on the server for every action, with an audit log. Salaries are for the principal or a teacher
  granted `payroll` only; a teacher sees only their own paid months.
- Transport is charged only to students marked as using it. Dues carry into the next year once, with a preview.

## 4. Not moved by these uploads

Attendance history, marks and progress-card history, exam definitions, holiday lists and parent accounts. Say if the
school needs any of them carried over.

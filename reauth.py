import os
import sys
import json
from google_auth_oauthlib.flow import InstalledAppFlow

# Full list of required read-only scopes
SCOPES = [
    "https://www.googleapis.com/auth/classroom.courses.readonly",
    "https://www.googleapis.com/auth/classroom.student-submissions.me.readonly",
    "https://www.googleapis.com/auth/classroom.announcements.readonly",
    "https://www.googleapis.com/auth/classroom.courseworkmaterials.readonly",
    "https://www.googleapis.com/auth/calendar.readonly",
    "https://www.googleapis.com/auth/drive.readonly",
    "https://www.googleapis.com/auth/gmail.readonly",
]

print("=" * 65)
print(" 🔐 Google Permissions Reauthorization for Lecture Summaries")
print(" Scopes: Classroom, Drive download, and Gmail (Dr. Nada Sallam lectures)")
print(" (All permissions are strictly READ-ONLY)")
print("=" * 65)

base_dir = os.path.dirname(os.path.abspath(__file__))
creds_path = os.path.join(base_dir, "credentials.json")
token_path = os.path.join(base_dir, "token.json")

if not os.path.exists(creds_path):
    print(f"Error: {creds_path} not found.")
    sys.exit(1)

os.environ["OAUTHLIB_RELAX_TOKEN_SCOPE"] = "1"

flow = InstalledAppFlow.from_client_secrets_file(creds_path, SCOPES)
print("\nOpening your default web browser for Google authorization...")
print("1. Select your university account (@std.pharma.cu.edu.eg).")
print("2. If Google shows 'Google hasn't verified this app', click 'Advanced' -> 'Go to (unsafe)'.")
print("3. Check all checkboxes to grant read-only access.")
print("4. Click 'Continue' / 'Allow'.\n")

creds = flow.run_local_server(port=0)

with open(token_path, "w", encoding="utf-8") as f:
    f.write(creds.to_json())

print("=" * 65)
print(" ✅ SUCCESS! Updated token.json with all required read-only scopes.")
print("=" * 65)

"""YT_REFRESH_TOKEN 1회 발급용. 내 PC에서 실행:  python get_token.py client_secret.json"""
import sys

from google_auth_oauthlib.flow import InstalledAppFlow

if len(sys.argv) != 2:
    sys.exit("사용법: python get_token.py <데스크톱 앱 client_secret.json>")
flow = InstalledAppFlow.from_client_secrets_file(sys.argv[1], ["https://www.googleapis.com/auth/youtube.upload"])
creds = flow.run_local_server(port=0, access_type="offline", prompt="consent")
print("YT_REFRESH_TOKEN=" + creds.refresh_token)

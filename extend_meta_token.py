import requests

APP_ID = "1437158715073155"
APP_SECRET = "36f143608890703e3082fcbae7c9c48a"
SHORT_USER_TOKEN = "EAAUbFpayooMBTKN1TBt4YbzjIpdZChC1IIMJ3braBZAGzn6AxnbZAOzDV9p0NnDGFD1RhGSGC8kk1TCVNb64ETosKa4pzCFyh86uD7r6pzkV2GcZCZCnLAYHHnQMsWVthClUmQYivOn99NJRB3jtIRaJZASjyCbrtQFnfjmYhTmZCWqgmPn4SzyIF28O1QHQhwZC3eVVlTNh7jOiMTxdNyqLf1O4hHCZAKkCQ"

# Step 1: 2-hr User Token -> 60-day Long-Lived User Token
r1 = requests.get(
    "https://graph.facebook.com/v21.0/oauth/access_token",
    params={
        "grant_type": "fb_exchange_token",
        "client_id": APP_ID,
        "client_secret": APP_SECRET,
        "fb_exchange_token": SHORT_USER_TOKEN,
    },
).json()
long_user_token = r1.get("access_token")
if not long_user_token:
    raise SystemExit(f"Error Step 1: {r1}")

# Step 2: Long-Lived User Token -> NEVER-EXPIRING Page Access Token
r2 = requests.get(
    "https://graph.facebook.com/v21.0/me/accounts",
    params={"fields": "id,name,access_token,instagram_business_account", "access_token": long_user_token},
).json()

for p in r2.get("data", []):
    print("\n=== NEVER-EXPIRING PERMANENT META TOKEN ===")
    print("PAGE:", p.get("name"))
    print("FB_PAGE_ID=", p.get("id"))
    print("IG_USER_ID=", (p.get("instagram_business_account") or {}).get("id"))
    print("META_ACCESS_TOKEN=", p.get("access_token"))
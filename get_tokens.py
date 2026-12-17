#!/usr/bin/env python3
"""
One-time helper: turns a short-lived Graph API Explorer token into a long-lived PAGE token
and prints your Facebook Page ID and Instagram Business account ID.

  export APP_ID=...  APP_SECRET=...  SHORT_TOKEN=...
  python get_tokens.py

Copy the printed values into GitHub -> Settings -> Secrets and variables -> Actions.
Never paste them into the code, a chat or a public file.
"""
import os, requests
G = "https://graph.facebook.com/v21.0"
r = requests.get(f"{G}/oauth/access_token", params=dict(grant_type="fb_exchange_token", client_id=os.environ["APP_ID"],
                 client_secret=os.environ["APP_SECRET"], fb_exchange_token=os.environ["SHORT_TOKEN"])).json()
long_user = r["access_token"]
pages = requests.get(f"{G}/me/accounts", params=dict(access_token=long_user, fields="name,id,access_token,instagram_business_account")).json()
for p in pages.get("data", []):
    print("=" * 60)
    print("Page name        :", p["name"])
    print("FB_PAGE_ID       :", p["id"])
    print("IG_USER_ID       :", p.get("instagram_business_account", {}).get("id", "(no Instagram linked to this Page)"))
    print("META_TOKEN (page):", p["access_token"])
if not pages.get("data"): print(pages)

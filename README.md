# ZOOB Auto-Poster (Instagram + Facebook Page)

Every 10 minutes GitHub runs `poster.py`. It reads `schedule.xlsx`, finds posts whose time has come
(Pakistan time), and publishes the caption + images / carousel / video to your Instagram and Facebook Page.
It then writes the result into the sheet (columns F to I) and saves it back to the repo.

    schedule.xlsx            <- your sheet (Date, Time, Caption, Post, Files to upload, Scheduled?)
    content/<date folders>/  <- your images (.jpg) and videos (.mp4)
    poster.py                <- the agent
    .github/workflows/post.yml  <- the timer (GitHub Actions)
    get_tokens.py            <- one-time helper to get your Meta keys

## Part A. Meta (Facebook/Instagram) setup, once

1. Instagram app: Settings -> Account type -> switch to **Professional** (Business or Creator).
2. Link that Instagram account to your **Facebook Page** (Instagram: Edit profile -> Page, or Page settings -> Linked accounts).
3. Go to developers.facebook.com -> **Create App** (type: Business / "Other"). Add the products for
   Instagram API with Facebook Login / Facebook Login for Business, as the console offers.
4. Open **Tools -> Graph API Explorer**. Select your app, click "Generate access token" and tick these permissions:
   `pages_show_list`, `pages_read_engagement`, `pages_manage_posts`, `instagram_basic`, `instagram_content_publish`
   (and `business_management` if asked). Approve with the account that manages the Page.
5. On your computer: `pip install requests`, then run

       export APP_ID=...  APP_SECRET=...  SHORT_TOKEN=...      (Windows: use `set` instead of `export`)
       python get_tokens.py

   It prints **FB_PAGE_ID**, **IG_USER_ID** and **META_TOKEN** (a long-lived Page token).
   While your app is in Development mode and you are its admin, this works for your own accounts without app review.

## Part B. GitHub setup, once

1. Create a **public** repo on GitHub (it must be public: Instagram downloads the images from GitHub's raw links).
2. Upload everything in this folder (drag & drop on the repo page, or `git push`). Keep the folder names exactly.
3. Repo -> **Settings -> Secrets and variables -> Actions -> New repository secret**. Add three secrets:
   `META_TOKEN`, `FB_PAGE_ID`, `IG_USER_ID`  (values from `get_tokens.py`).
4. Repo -> **Settings -> Actions -> General -> Workflow permissions** -> choose **Read and write permissions** -> Save.
5. Repo -> **Actions** tab -> enable workflows if asked.

## Part C. Test before going live

* On your computer: `python poster.py --check` -> must print "All files found."
* `python poster.py --dry-run --now "2026-12-25 15:20"` shows what would be posted, posts nothing.
* First real test: Actions -> "Post to Instagram and Facebook" -> **Run workflow**. Do this when one post is due.
  Check the sheet: columns G/H say `OK <id>` or `ERROR ...` with the reason.
* Tip: to test safely, put today's date/time (a few minutes ahead) on a spare row first.

## Daily use

* Add new rows to `schedule.xlsx` and new files to `content/`, then commit. Nothing else to do.
* Do not edit the sheet at the same moment the bot is saving it (pull before you push).
* `Scheduled?` turns TRUE only when BOTH Instagram and Facebook succeeded. If one fails, only that one is retried next run.
* A post more than 12 hours late is marked `MISSED` and skipped (change `MAX_LATE_HOURS` in post.yml `env` to alter).
* GitHub timers can run a few minutes late. Posts can go out up to ~10 to 20 minutes after the sheet time.

## Good to know

* Instagram only accepts **JPEG** photos, so the content folder has `.jpg` files. The sheet still says `.png`; the script picks the `.jpg` automatically.
* Tokens live only in GitHub Secrets. Never put them in the code, the sheet, or send them in chat.
* If Meta changes its API version, set the repo variable `GRAPH_VERSION` (default v21.0) in post.yml.
* If a video fails with a format error, re-export it as H.264 MP4 with AAC audio (silent track is fine).
* Instagram allows 100 API posts per 24 hours; this plan uses about 4 per day.

"""TASK-023 phase 2: email (invites, password resets, notices) through any SMTP server.

`templates` builds the mails from `messages/<locale>.json`; `sender` sends them in the
background with retries and keeps the last result for the System page.
"""

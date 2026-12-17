# vector

vector is a self-hosted training planner. It builds weeks of strength training from your equipment, your goal and your level, for a small invite-only group of people who share one server.

## What it does

- Plans a single week or a 4-week block, with 2 to 4 sessions a week.
- Offers 12 goals: general fitness, getting stronger, building muscle, getting fitter, a first pull-up, coming back after a break, and sport goals (climbing, running, team sports, racket sports, skiing).
- Works from your own equipment setups, such as a home corner with dumbbells or a full gym, and only picks exercises you can do with them.
- Logs your sets during a session, with a rest timer, and keeps working when the connection drops.
- Adjusts loads and reps from what you logged, week to week.
- Adds mobility to your sessions, or plans mobility-only weeks.
- Answers "Why?" for every exercise: why it was picked, and why it changed.
- Has invites, accounts and a download of all your data.
- Installs on a phone's home screen and works like an app.

## How planning works

Every plan comes from the training rules and the exercise catalogue, not from a guess. The rules are written in YAML files and carry a version number. They set how many sets, reps and exercises a goal gets, how long a session may be, and how loads progress. The catalogue is a curated list of exercises, each with its movement pattern, difficulty and the equipment it needs.

The planner picks exercises from the catalogue that fit your equipment and your level, and fills each session within your time limit. A validator then checks the plan against the same rules before you ever see it. A plan that breaks a rule is never shown. Each plan remembers the rules version it was made with.

A block keeps the same exercises from week to week, so you can see your progress. An exercise only changes for a listed reason, for example when your equipment changed or you swapped it yourself, and the plan tells you which reason applied.

An optional language model, running on the same server, can suggest a goal from a description in your own words and write the short explanations. It never builds the plan itself. Without it, vector uses its built-in texts and works the same way.

## Privacy

- Everything stays on the owner's server. Nothing is sent to an outside service to plan or explain your training.
- Accounts are by invite only.
- No tracking and no analytics. Mails have no outside images and no tracking links.
- You can download all your data at any time, or close your account. A closed account is deleted for good after 7 days, and can be restored until then.

## Built with

- Backend: Python, FastAPI and PostgreSQL.
- Frontend: SvelteKit.
- Optional language model: Ollama, running locally.

## Version

Current version: 1.0.0

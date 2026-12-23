# Repair the benchmark-failure triage package

Our AI research team collects reports of failed benchmark runs of our next model, such as wrong proofs or broken programs. This package merges repeated reports, ranks them, sets deadlines and gives them to researchers, so that the biggest weaknesses are fixed before the next training run starts.

The code lives in a package `triage/`. It runs, but it was written in a hurry and does not follow this spec in several places. Find and fix every place where the code and the spec disagree. Keep the names and arguments of all functions. Hand in the complete contents of every file you change.

**Rules for the whole package**
- A report is a dict with `id`, `received`, `category`, `severity`, `text`, `reporter` and `status`. Later steps add more keys. Functions may be called with reports that did not go through `intake.py`.
- All times are `datetime` objects in UTC that carry their time zone.
- Text is compared without regard to case or surrounding spaces. This holds for categories, skills, statuses, reporters and the keys of `weights`.
- *Standard order* means: earliest `received` first, then `id` in alphabetical order.
- A report whose status is `closed` is ignored by every step after `load_reports`. A report without a status is open.
- No function changes the reports, lists or dicts it is given.

**`triage/common.py`** holds small helpers for these rules.

**`triage/intake.py`**
- `parse_time(value)`: turn an ISO 8601 string into a UTC time. A time with an offset is converted to UTC; a time without one is already UTC. Raise `ValueError` for anything else.
- `parse_report(raw)`: return a clean report from a dict, or raise `ValueError`. `id`, `received`, `category`, `severity` and `text` are required. `id` and `category` are stripped and may not be empty, and `category` is lower-cased. `severity` is a whole number from 1 to 5, given as an int or as a string such as `"3"`; `True`, `False` and fractions are not allowed. In `text`, every run of whitespace becomes one space and the ends are stripped; it may not be empty. `reporter` is stripped and lower-cased and defaults to `unknown`. `status` is stripped and lower-cased, defaults to `open` and must be `open` or `closed`.
- `load_reports(lines)`: each line is a JSON object. Return `(reports, rejected)`, where `rejected` lists the 1-based numbers of lines that are not valid reports. Blank lines are skipped and are not rejected, but they do count when numbering lines. If an `id` appears more than once, the last valid version is kept, in the place of the first.

**`triage/dedupe.py`**
- `similarity(a, b)`: the number of different words the texts share, divided by the number of different words in both together. Words are runs of letters and digits, ignoring case. `0.0` if neither text has any words.
- `merge_repeats(reports, window_hours=24, threshold=0.6)`: take the reports in standard order and put them into groups. A report joins the earliest group whose *first* report has the same category, was received at most `window_hours` earlier, and has a text similarity of at least `threshold`; otherwise it starts a new group. Return one report per group, in the order the groups were started: a copy of the first report with `severity` set to the highest in the group, and with `count` (number of reports in the group), `reporters` (the different reporters, sorted) and `merged_ids` (the ids of the other reports, in the order they joined).

**`triage/priority.py`**
- `score(report, weights, now)`: start with 10 points per step of severity and multiply by the weight of the category (1 if it is not in `weights`). Add 5 points for every different reporter beyond the first, but at most 20. Add 1 point for every full 6 hours since the report was received, but at most 10, and none if it was received after `now`. Round to 1 decimal. A report without `reporters` has one reporter.
- `level(points)`: `urgent` from 60 points, `high` from 35, `normal` from 15, otherwise `low`.
- `rank(reports, weights, now)`: return copies of the reports with `score` and `level` added, highest score first. Equal scores are in standard order.

**`triage/deadlines.py`**
- Working time is Monday to Friday from 09:00 to 17:00 UTC, except on `holidays`, a collection of `date` objects. 09:00 is working time, 17:00 is not.
- `is_working(moment, holidays=())`: whether `moment` is in working time.
- `add_working_hours(start, hours, holidays=())`: the moment when `hours` hours of working time have passed since `start`. If `start` is outside working time, counting begins at the next 09:00 that is working time. If the hours run out exactly at 17:00, the answer is 17:00 on that day.
- `due_time(report, holidays=())`: counted from `received`. `urgent`: 4 hours, counted around the clock. `high`: 8 working hours. `normal`: 24 working hours. `low`: 40 working hours.
- `is_overdue(report, now, holidays=())`: whether `now` is later than the due time.

**`triage/assign.py`**
- `assign(ranked, people)`: `people` is a list of dicts with `name`, `skills` (a list of categories, where `*` means any), `limit` (the most reports this person takes) and optional `away` (default `False`). Go through the reports in the given order. A person can take a report if they are not away, their limit is above 0 and their skills cover the category. Choose among those who are below their limit: first the person whose number of reports divided by their limit is smallest, then someone who lists the category itself over someone who only has `*`, then by name in alphabetical order, ignoring case. If everyone who can take an `urgent` report has reached their limit, choose in the same way among those who are exactly at their limit, so nobody goes more than one over. Return `{"assigned": {name: [report ids]}, "unassigned": [report ids]}`. Everyone in `people` appears in `assigned`, also with an empty list.

**`triage/digest.py`**
- `digest(reports, now, holidays=())`: `reports` are ranked reports. Return a dict with:
  - `total`: the number of reports, counting every report that was merged (see `count`, which is 1 if missing).
  - `by_category`: category -> number of reports, counted like `total`; largest number first, equal numbers in alphabetical order.
  - `by_level`: level -> number of reports after merging. All four levels are present, also with 0.
  - `overdue`: the ids of the overdue reports, in standard order.
  - `oldest`: the id of the first report in standard order, or `None` if there are no reports.
  - `repeat_share`: the share of the `total` that was merged into another report, rounded to 3 decimals (`0.0` if there are no reports).

**`triage/__init__.py`**
- `run(lines, people, weights, now, holidays=())`: load, merge, rank, assign and summarise. Return a dict with `rejected`, `ranked`, `assignments` (the result of `assign`) and `digest`.

# Access Event Pipeline Project

**Author:** Rachel Earl
**DS 3022 Data Project 4, Fall 2026**

## How to run

### 1. Clone Repo

```bash
git clone https://github.com/swt2vv/ds3022-events.git
cd ds3022-events
```

### 2. Virtual Environment and required installations
```bash
python3 -m venv .venv
source .venv/bin/activate # Windows: .venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### 3. Set up running terminals

In T1:
Emulator (leave it running)
``` bash
source .venv/bin/activate
moto_server -p 9324
```

In T2: 
Stack and Lambda (start the Lambda after the stack exists; leave it running)

``` bash
source .venv/bin/activate
cd project4
python kit/stack.py create
python kit/local_lambda.py
```

In T3:
API (leave it running)
``` bash
source .venv/bin/activate
cd project4/access-events
chalice local --stage local --port 8000
```

In T4:
Work terminal
``` bash
source .venv/bin/activate
cd project4/access-events
pytest -q
```

### 4. Add files
In T4:
``` bash
cd .. # leaving access-events and landing in project4 folder
python kit/doors.py normal --files 1 #change 1 to the number of files you wihs to upload
```

### 5. Check for completion
In T4:
``` bash
python kit/check_project.py
```


## Architecture

Reader files flow through the pipeline below, one step at a time. The error path is at the end.

Step 1: Reader files (`kit/doors.py`)
  - Purpose: simulates badge readers by generating and uploading JSON files of access events.
  - Input: a command such as `python kit/doors.py normal --files 1`.
  - Output: JSON files (`{"reader", "uploaded_at", "events": [...]}`) uploaded to the bucket under `uploads/<reader>/<timestamp>.json`.

Step 2: S3 bucket (`ds3022-access-events`, created by `template.yaml` and `kit/stack.py`)
  - Purpose: stores the uploaded files and announces each new one.
  - Input: the uploaded `.json` file.
  - Output: an `ObjectCreated` event with the file's bucket and key. Files that are not `.json` (such as `.txt`) do not trigger anything.

Step 3: Trigger (`kit/local_lambda.py`, standing in for the AWS S3 trigger)
  - Purpose: calls `on_file` once per new file and handles retries.
  - Input: the `ObjectCreated` event.
  - Output: a call to `on_file(event)`, and a `REPORT` line in the Lambda terminal with the result. If `on_file` raises, it retries (see the error path).

Step 4: Handler (`on_file` in `app.py`)
  - Purpose: processes one file from start to finish.
  - Input: the bucket and key of the new file.
  - Output: a summary such as `{"file": key, "status": "ok", "valid": 3, "rejected": 0}`, items written to the tables, and one row in `file_log`.
  - Data error: if the file is not JSON, it logs it as `rejected` and returns, with no retry.

 Step 5: Validation (`validate.check` and `validate.split` in `chalicelib/validate.py`)
  - Purpose: applies the data-quality rules R1 to R6 and converts times to UTC.
  - Input: the parsed document with its list of events.
  - Output: the valid events (normalised, `access_time` as `YYYY-MM-DDTHH:MM:SSZ`) and a list of rejected rows, each with an index and a reason that starts with the rule number.

Step 6: Key design (`items_for` in `chalicelib/model.py`)
  - Purpose: turns one valid event into the items that answer P1, P2 and P3.
  - Input: one valid, normalised event.
  - Output: 3 items, each with the six fields plus `PK` and `SK`:
    - `BLDG#<code>#<day>` / `<access_time>#<event_id>`
    - `USER#<user>` / `<access_time>#<event_id>`
    - `EVENT#<event_id>` / `EVENT`

Step 7: Event storage (DynamoDB table `access`)
  - Purpose: holds every event at three addresses, one per access pattern.
  - Input: the 3 items per event, written with `batch_writer(overwrite_by_pkeys=["PK", "SK"])`.
  - Output: stored items. The same event always gets the same keys, so re-sent events overwrite instead of duplicating.

Step 8: Processing log (DynamoDB table `file_log`, written by `log_file` in `app.py`)
  - Purpose: records what happened to each file.
  - Input: the file key, status (`ok`, `partial` or `rejected`), the valid count, and the rejected rows.
  - Output: one row per file, keyed by `file_key`, with `processed_at` and up to 10 reasons.

Step 9: API (Chalice routes in `app.py`, run with `chalice local --stage local --port 8000`)
  - Purpose: answers questions about the stored data.
  - Input: HTTP requests:
    - `/buildings/{code}/access?date=` (P1)
    - `/buildings/{code}/after-hours?date=`
    - `/users/{user}/access?limit=` (P2)
    - `/events/{event_id}` (P3)
    - `/files`
  - Output: JSON read with one Query or GetItem from `access` (and a small Scan for `/files`). A missing date gives 400 and an unknown event gives 404.


Error path: infrastructure errors (`kit/local_lambda.py`, `access-file-dlq`, `kit/redrive.py`)
  - Purpose: keeps files from being lost when something on the system side is broken (for example a wrong table name).
  - Input: an exception raised by `on_file`.
  - Output: 3 attempts about 10 s apart, then `GAVE UP` and the event goes to the dead-letter queue `access-file-dlq`. After the fix, `python kit/redrive.py --go` sends them back through `on_file`.


## Data model

| Pattern | Table | Partition key | Sort key | Operation |
|---|---|---|---|---|
| P1 building + day | access | ``` BLDG#<building_code>#<YYYY-MM-DD> ``` | ``` <access_time>#<event_id> ``` | Query, oldest first |
| P2 user, newest first | access | ```USER#<user_identity>``` | ```<access_time>#<event_id>``` | Query, ``` ScanIndexForward=False,Limit=N``` |
| P3 one event | access | ```EVENT#<event_id>``` | ```EVENT``` | GetItem |


Example: the event `E05-13-20261203132341-a1d1` (door 13, user `asg3n`, `2026-12-03T13:23:41Z`, granted) becomes three items that share the same six fields:

| PK | SK |
|---|---|
| `BLDG#E05#2026-12-03` | `2026-12-03T13:23:41Z#E05-13-20261203132341-a1d1` |
| `USER#asg3n` | `2026-12-03T13:23:41Z#E05-13-20261203132341-a1d1` |
| `EVENT#E05-13-20261203132341-a1d1` | `EVENT` |

## Design decisions

Answer each in 2-4 sentences, in your own words, with your own numbers.


1. **Keys.** A key is the address DynamoDB uses to find an item. Each of my three questions has its own address that I can build from the question (building + day, user, or event id), so DynamoDB goes straight there instead of reading the whole table. Because an item can only have one address, each event is saved 3 times (3 writes). That is worth it because writing happens once when a file arrives, while reading happens every time someone uses the API. The starting key only had a timestamp, so it could not find a building or a user, and two swipes in the same second would have overwritten each other.


2. **Hot partitions.** The building-and-day address gets the most writes at 08:30 on a Monday, because every swipe in that building that day goes to the same place (for example `BLDG#E05#2026-12-03` holds 21 items, while each event address holds 1). With 100 times more readers I would split a busy building into several smaller addresses, for example one per door. Then a morning rush is spread out, and the building query just checks each smaller address and combines the results.


3. **Idempotency.** Two events are the same when they have the same event id and time because every key is built only from those. A reuploaded file writes the same keys again, so it overwrites the old items and nothing is duplicated (C1: 13 → 13 events). A reader retry has a new file name but the same events, so the events are overwritten and only the file log gets a new row (C2: 21 → 21 events, 16 → 17 rows). An event repeated inside one file has the same key twice, and `overwrite_by_pkeys` in `on_file` keeps one copy.

4. **Data errors vs infrastructure errors.** If the data is bad such as a rule failing, or the file is not JSON I record it in the file log and return normally. Trying again would give the same result. For example, `f4` was not JSON and was logged as `rejected` on the first attempt. If something is broken on my side (such as the database not being reachable), I let the error happen so the file is retried and then sent to the dead-letter queue. In C4, a wrong table name caused 3 failed attempts, then the files went to the queue and were processed after I fixed it and ran `redrive.py --go`.

5. **Time.** Readers send times with different time zones, so I convert everything to UTC to keep one consistent day and a correct sort order. An event at `00:30+01:00` is stored as `23:30Z` on the previous day, so it belongs to that earlier UTC day. My keys use the time the event happened, not when the file arrived, so a late event ends up on the correct day automatically. I did not run C6, so this comes from the key design and not a test.

6. **Cost and limits.** 1 million events in files of 50 is 20,000 files a day, which is about 600,000 Lambda calls a month. AWS gives 1 million Lambda requests a month free, so the Lambda cost would be about $0 ([AWS Lambda pricing](https://aws.amazon.com/lambda/pricing/)). My design makes 3 writes per event, so about 3 million writes a day, or about 90 million a month. At $0.625 per million writes in a standard table class in US East ([DynamoDB on-demand pricing](https://aws.amazon.com/dynamodb/pricing/on-demand)) that costs about $56 a month. I would stop using Lambda if files took very long to process (Lambda has a 15 minute limit) or if traffic became so constant and heavy that an always-running server was cheaper.

## Chaos round

| Card | Prediction | What I did | Numbers before → after | Explanation |
|---|---|---|---|---|
| C1 Same file twice | Same content, event_id, and file therefore would not double count in building count or /files| `doors.py normal --files 1`, then `doors.py again uploads/E05-13/20261203T135307-719b.json` | E05 on 2026-12-03: 13 → 13; `/files` rows: 12 → 12; `processed_at` of that row: 14:22:13 → 16:07:58 UTC; Lambda terminal: 2 REPORTs for the key| Every key in `items_for` is built only from the event (`sk = f"{access_time}#{event_id}"` plus the `PK` values), so the second run writes the same three `PK`/`SK` pairs and overwrites. `file_log` is keyed by `file_key` in `log_file`, so its row is replaced and only `processed_at` changes. |
| C4 Broken config, DLQ, redrive | Valid files, so no data rejection; the write hits a missing table and raises, so each file is attempted 3 times (3 ERROR lines each), then GAVE UP and both go to the DLQ. Nothing stored. After the fix and `--go`, two REPORT ok. | Changed `ACCESS_TABLE` to `acess` in config.json, restarted Lambda, `doors.py normal --files 2` (keys: `uploads/D04-68/20261203T161935-7093.json`, `uploads/E05-59/20261203T161935-6bba.json`), `redrive.py`, fixed the name, restarted, `redrive.py --go` | 3 ERROR lines per file (attempts at 17:19:35, 17:19:45, 17:19:55, 10 s apart), then GAVE UP for both; `redrive.py` listed the 2 C4 files (GAVE UP shown for both); after `--go`: 2 REPORT ok (11 and 8 events stored), DLQ empty | A missing table is an infrastructure error, not bad data. `on_file` does not catch it, so the exception propagates, the runner retries, and after 3 attempts sends the event to `access-file-dlq`. Retrying can succeed once the setting is fixed, whereas a non-JSON file (C3) is caught, logged as rejected and returned, since retrying could never help. Without a DLQ the files would be lost after the last retry. |
| C2 A reader retries | New file name with the same events: one new row in /files (status ok), building count unchanged | `doors.py retry uploads/E05-13/20261203T135307-719b.json`, new key `uploads/E05-13/20261203T165405-9aaf.json` | E05 on 2026-12-03: 21 → 21; `/files` rows: 16 → 17; new row `status: ok`, valid 3; Lambda terminal: `3 stored, 0 rejected`, REPORT ok for the new key | `file_log` is keyed by `file_key`, and the retry has a new file name, so it gets its own row. The events inside are unchanged, and every key in `items_for` is built only from the event (`sk = f"{access_time}#{event_id}"` plus the `PK` values), so the writes land on the same items and the building count stays put. |

### Lambda terminal during card C4
![Lambda terminal during card C4](docs/c4-lambda-terminal.png)

## API


Examples from my running API (`chalice local`, port 8000), shortened.

**P1: `GET /buildings/E05/access?date=2026-12-03`**

```json
{"building_code": "E05", "date": "2026-12-03", "count": 21, "events": [
  {"event_id": "E05-13-20261203132341-a1d1", "building_code": "E05", "building_door_id": "13",
   "user_identity": "asg3n", "access_time": "2026-12-03T13:23:41Z", "result": "granted"},
  {"event_id": "E05-13-20261203132533-9c56", "building_code": "E05", "building_door_id": "13",
   "user_identity": "agn4ko", "access_time": "2026-12-03T13:25:33Z", "result": "granted"},
  "... 19 more, oldest first"
]}
```


**After-hours: `GET /buildings/E05/after-hours?date=2026-12-03`**

```json
{"building_code": "E05", "date": "2026-12-03", "count": 0, "events": []}
```

**P2: `GET /users/agu6f/access?limit=3`**

```json
{"user_identity": "agu6f", "count": 3, "events": [
  {"event_id": "E05-59-20261203160706-d663", "building_code": "E05", "building_door_id": "59",
   "user_identity": "agu6f", "access_time": "2026-12-03T16:07:06Z", "result": "granted"},
  {"event_id": "E05-21-20261203134140-9a18", "building_code": "E05", "building_door_id": "21",
   "user_identity": "agu6f", "access_time": "2026-12-03T13:41:40Z", "result": "granted"},
  "... 1 more, newest first"
]}
```
**P3: `GET /events/E05-13-20261203132341-a1d1`** (an unknown id returns HTTP 404)

```json
{"event_id": "E05-13-20261203132341-a1d1", "building_code": "E05", "building_door_id": "13",
 "user_identity": "asg3n", "access_time": "2026-12-03T13:23:41Z", "result": "granted"}
```

**Processing log: `GET /files`**

```json
[
  {"file_key": "uploads/E05-13/20261203T165405-9aaf.json", "processed_at": "2026-12-03T16:54:05+00:00",
   "status": "ok", "valid": 3, "rejected": 0, "reasons": []},
  {"file_key": "check/J10-12/f3.json", "processed_at": "2026-12-03T14:20:50+00:00",
   "status": "partial", "valid": 6, "rejected": 6,
   "reasons": ["R1 missing user_identity", "R2 unknown building", "..."]}
]
```


## Tests

`pytest -q` in `access-events`: 14 passed.

To check that the tests really guard the rules, I commented out the two R3 lines (door number 10 to 69) in `chalicelib/validate.py`. Result: 1 failed, 13 passed. The failing test was `tests/test_app.py::test_rules[change2-R3]`, with the message
`AttributeError: 'NoneType' object has no attribute 'startswith'`.

![pytest with R3 commented out](docs/test.png)

The test sends an event with `building_door_id: "7"` and expects a rejection reason starting with `R3`. Without the rule, the event is accepted, so the reason is `None` and calling `.startswith` on it fails. The other six rule cases still passed because their rules were untouched. I then removed the two `#` and `pytest -q` gave 14 passed again.

### check_project.py output
![check_project.py output](docs/check-project.png)

## Reflection

Before this project, I thought of a pipeline as steps that work together and when I run the entire pipeline it's because I want a final result from it's work in cleaning and exploring. Here it is different as  nothing runs until a file arrives, and then the Lambda wakes up on its own, which felt very different. Also, another surprise was how much the keys decide the fate of the results. I could only answer my three questions quickly because I stored each event three times, once at each address. I also learned that errors come in two kinds. Bad data is recorded and returned, because a retry would not help, but a broken table name should raise, so the file is retried and ends up in the dead-letter queue until I fix it and redrive it. In chaos card C4 I watched exactly that happen, and it made the idea concrete. Compared with my earlier batch projects, this method is better when data arrives unpredictably in small pieces and I need fast lookups. I would choose the batch style for large one-off analysis where the questions are not known in advance.


## Acknowledgements

Caroline B. peer reviewed my README. I asked my professors questions during class about troubleshooting issues. I used Claude to explain concepts in the chaos round that were unclear from the Chaos card and in class discussion and help read terminal errors when I was first setting up the project. I checked its claims against the professor's slides and conversations with classmates and the professor. 
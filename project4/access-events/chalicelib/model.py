"""Your key design: how one event becomes DynamoDB item(s), and the keys each route queries.

The three access patterns (BRIEF.md) must each be answered by a Query or a GetItem,
never a Scan:
  P1  every access to building B on UTC day D, oldest first
  P2  the latest N accesses of user U, newest first
  P3  one event by its event_id

Write your design here first (it becomes "Data model" in your README):
  TODO A1: table(s), partition key and sort key values for P1, P2 and P3

  | Pattern | Table | Partition key | Sort key | Operation |
|---|---|---|---|---|
| P1 building + day | access | BLDG#<building_code>#<YYY-MM-DD> |  <access_time>#<event_id>  | Query, oldest first |
| P2 user, newest first | access | USER#<user_identity> | <access_time>#<event_id> | Query,  ScanIndexForward=False,Limit=N |
| P3 one event | access | EVENT#<event_id> | EVENT | GetItem |



"""
FIELDS = ["event_id", "building_code", "building_door_id", "user_identity", "access_time", "result"]


def items_for(event):
    """TODO A2: the item(s) to write for one valid, normalised event.
    Writing the same event again must produce exactly the same keys (idempotent)."""

    eid = event["event_id"]
    t = event["access_time"]
    day = t[:10]
    base = {f: str(event[f]) for f in FIELDS if f in event}
    time_sk = f"{t}#{eid}"
    return [
        {**base, "PK": f"BLDG#{event['building_code']}#{day}", "SK": time_sk},
        {**base, "PK": f"USER#{event['user_identity']}", "SK": time_sk},
        {**base, "PK": f"EVENT#{eid}", "SK": "EVENT"},]


    raise NotImplementedError("items_for")


def public(item):
    """The event as the API returns it: the six FIELDS only, without your key attributes."""
    return {f: item[f] for f in FIELDS if f in item}

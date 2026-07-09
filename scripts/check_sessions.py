import urllib.request, json
req = urllib.request.Request('http://localhost:8000/api/v1/conversations/sessions')
req.timeout = 5
d = json.load(urllib.request.urlopen(req))
print("sessions count:", len(d['data']))
for s in d['data']:
    print(f"  {s['session_id'][:8]} title={s.get('title','')[:30]} pinned={s.get('pinned')}")

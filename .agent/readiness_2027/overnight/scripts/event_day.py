"""An event day replayed: the real API, a fake TBA that releases real results in steps, eight users at once.
Usage: DATABASE_URL=(a trimmed copy) event_day.py EVENT PORT STEP TBA_DIR COOKIES. Every prediction is read before its result
exists anywhere in the copy. Stops at 12 minutes."""
import collections, concurrent.futures as cf, datetime as d, json, os, subprocess, sys, threading, time, urllib.error, urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import psycopg
EV, PORT, STEP, SRC = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), sys.argv[4]; ck = json.load(open(sys.argv[5])); T0 = time.time()
assert "/stratai_test_" in os.environ["DATABASE_URL"]; c = psycopg.connect(os.environ["DATABASE_URL"], autocommit=True)
ms = [m for m in json.load(open(f"{SRC}/{EV}_matches.json")) if m.get("time")]; ms.sort(key=lambda m: (m["time"], m["key"]))
ev = next(e for e in json.load(open(f"{SRC}/events_{EV[:4]}.json")) if e["key"] == EV); today = str(d.datetime.now(d.timezone.utc).date()); ev = {**ev, "start_date": today, "end_date": today}
extra = {k: json.load(open(f"{SRC}/{EV}_{k}.json")) for k in ("rankings", "alliances") if os.path.exists(f"{SRC}/{EV}_{k}.json")}
teams = [dict(key=f"frc{n}", team_number=n, nickname=x or str(n), name=x or str(n), city=None, state_prov=None, country=None, rookie_year=None) for n, x in c.execute("select distinct t.team_number,t.name from teams t join match_teams mt using(team_number) join matches m using(match_key) where event_key=%s", (EV,))]
later = "select match_key from matches where scheduled_time > (select min(scheduled_time) from matches where event_key=%s) and event_key<>%s"
c.execute("truncate scouting_assignments cascade")  # the copy's test scouting, which would hold later matches in place
c.execute(f"delete from match_teams where match_key in ({later})", (EV, EV))  # in the copy only: later events have not happened yet
c.execute("delete from matches where scheduled_time > (select min(scheduled_time) from matches where event_key=%s) and event_key<>%s", (EV, EV))
c.execute("update matches set score_red=null,score_blue=null,winning_alliance=null where event_key=%s", (EV,)); c.execute("update events set start_date=%s,end_date=%s where event_key=%s", (today, today, EV)); c.execute("delete from pipeline_runs where scope_key=%s", (EV,))
c.execute("set session_replication_role = replica")  # the finished results of this event are not known yet in the copy
c.execute("delete from raw_source_payloads where source='tba' and source_object_id like %s", (EV + "%",)); c.execute("set session_replication_role = origin")
K, down, asked = [0], [False], collections.Counter()
class H(BaseHTTPRequestHandler):
    def log_message(s, *a): pass
    def do_GET(s):
        p = s.path; asked[p.split(EV)[-1]] += 1
        if down[0]: s.send_response(503); s.end_headers(); return
        out = []
        for i, m in enumerate(ms):
            if i >= K[0]: m = {**m, "score_breakdown": None, "winning_alliance": "", "actual_time": None, "post_result_time": None, "alliances": {k: {**a, "score": -1} for k, a in m["alliances"].items()}}
            out.append(m)
        done = K[0] >= sum(m["comp_level"] == "qm" for m in ms)
        body = out if p.endswith("/matches") else teams if p.endswith("/teams") else (extra.get("rankings") if done else None) if p.endswith("/rankings") else (extra.get("alliances") if done else []) if p.endswith("/alliances") else ev
        b = json.dumps(body).encode(); s.send_response(200); s.send_header("content-type", "application/json"); s.send_header("content-length", str(len(b))); s.end_headers(); s.wfile.write(b)
srv = ThreadingHTTPServer(("127.0.0.1", PORT + 100), H); threading.Thread(target=srv.serve_forever, daemon=True).start()
run = f'import data.clients.tba as t,data.live_refresh as L,datetime as d\nL.PLAYING=d.timedelta(seconds=3)\ni=t.TBAClient.__post_init__\ndef pi(self):\n    self.base_url="http://127.0.0.1:{PORT+100}"; i(self)\nt.TBAClient.__post_init__=pi\nfrom api.__main__ import main\nmain()'
api = subprocess.Popen([sys.executable, "-c", run], env={**os.environ, "LIVE_RESULTS_REFRESH": "true", "TBA_API_KEY": "k", "API_PORT": str(PORT), "PYTHONPATH": ".", "no_proxy": "127.0.0.1,localhost"}, stderr=open(f"{os.environ['LOG']}", "w"))
op = urllib.request.build_opener(urllib.request.ProxyHandler({})); st, slow, bad = collections.Counter(), [], []
def get(path, role="admin"):
    t = time.time()
    try: r = op.open(urllib.request.Request(f"http://127.0.0.1:{PORT}{path}", headers={"Cookie": ck[role]}), timeout=90); out = r.status, json.load(r)
    except urllib.error.HTTPError as e: out = e.code, json.loads(e.read() or b"{}")
    st[out[0]] += 1; slow.append((round(time.time() - t, 2), path.split("?")[0]))
    if out[0] >= 500: bad.append((path, out))
    return out
said = {}
try:
    for _ in range(80):
        try: op.open(f"http://127.0.0.1:{PORT}/ready", timeout=5); break
        except Exception: time.sleep(.5)
    n = len(ms); stored = lambda: c.execute("select count(*) from matches where event_key=%s and score_red is not null", (EV,)).fetchone()[0]; lag = []
    for step, k in enumerate(range(0, n + STEP, STEP)):
        k = min(k, n); t = time.time()
        if step == 3:  # TBA fails for a while: pages must keep answering from what is stored
            down[0] = True; before = stored(); K[0] = k
            with cf.ThreadPoolExecutor(8) as p: list(p.map(get, [f"/events/{EV}/data-status", f"/events/{EV}/analysis"] * 8))
            time.sleep(4); assert stored() == before; down[0] = False
        K[0] = k
        while stored() < sum(1 for m in ms[:k] if min(m["alliances"][a]["score"] if m["alliances"][a]["score"] is not None else -1 for a in ("red", "blue")) >= 0):
            get(f"/events/{EV}/data-status"); time.sleep(.5)
            if time.time() - t > 60: print("NOT STORED in 60 s", stored(), k); break
        lag.append(round(time.time() - t, 1)); nxt = [m["key"] for m in ms[k:k + STEP]]; team = teams[step % len(teams)]["team_number"]
        paths = [f"/events/{EV}/analysis", f"/events/{EV}/qualification-forecast", f"/prediction-scorecard?event_key={EV}", f"/workspace/prediction-scorecard?event_key={EV}", f"/teams/{team}/events/{EV}/strength", f"/predictions/events/{EV}/ranking", f"/workspace/event-standings?event_key={EV}"]
        with cf.ThreadPoolExecutor(8) as p:
            rest = [p.submit(get, x, r) for x in paths for r in ("admin", "drive")]
            for key, (s, b) in zip(nxt, p.map(get, [f"/predictions/matches/{key}/win-probability" for key in nxt])):
                v = b.get("win_probability") or {}
                if s == 200: said[key] = v.get("validated_value") if v.get("validated_value") is not None else v.get("unvalidated_value")
            [f.result() for f in rest]
        if k == n or time.time() - T0 > 720: break
    ok = tot = sure = sok = 0; q = lambda m: m["comp_level"] == "qm"
    for m in ms:
        a, b, p = m["alliances"]["red"]["score"], m["alliances"]["blue"]["score"], said.get(m["key"])
        if p is None or abs(p - .5) < 1e-9 or a == b or not q(m): continue
        r = (p > .5) == (a > b); tot += 1; ok += r; x = max(p, 1 - p) >= .8; sure += x; sok += x and r
    kinds = c.execute("select status,count(*) from pipeline_runs where scope_key=%s group by 1", (EV,)).fetchall()
    print(f"{EV} {os.environ.get('ML_SCORE_RATING_MODEL_VERSION_TAG')}: {stored()}/{n} results stored, seconds to appear {lag}; quals called right {ok}/{tot} = {100*ok/max(tot,1):.1f}%, sure (80%+) {sok}/{sure}; answers {dict(st)}; slowest {sorted(slow)[-2:]}; runs {kinds}; server errors {bad[:2]}; {time.time()-T0:.0f}s")
finally: api.terminate(); api.wait(); srv.shutdown()

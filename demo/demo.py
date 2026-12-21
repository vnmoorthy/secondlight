#!/usr/bin/env python3
"""A guided demo that drives the running service over HTTP. Presenter tooling: the service itself was written by the band.

  python3 demo/demo.py            press Enter between steps
  python3 demo/demo.py --auto     no pauses
  python3 demo/demo.py --plain    use this for stage-1, which has no ecosystems or dashboard
"""
import argparse, json, subprocess, sys, time, urllib.request, urllib.error
a=argparse.ArgumentParser(); a.add_argument("--url",default="http://localhost:8080"); a.add_argument("--auto",action="store_true")
a.add_argument("--plain",action="store_true"); a.add_argument("--container",help="kill and restart this container during the demo"); A=a.parse_args()
FEED,SCAN,OPS="demo-feed","demo-scanner","demo-ops"; n=0
B,D,R,G,Y,T,X=("\033[1m","\033[2m","\033[31m","\033[32m","\033[33m","\033[36m","\033[0m") if sys.stdout.isatty() else [""]*7
def call(m,path,body=None,tok=None,key=None):
    global n
    h={"Content-Type":"application/json"}
    if tok: h["Authorization"]="Bearer "+tok
    if m=="POST" and not path.startswith("/_test"): n+=1; h["Idempotency-Key"]=key or f"demo-{n}"
    q=urllib.request.Request(A.url+path,method=m,headers=h,data=json.dumps(body).encode() if body is not None else None)
    try:
        with urllib.request.urlopen(q,timeout=10) as r: t=r.read(); return r.status,(json.loads(t) if t else {})
    except urllib.error.HTTPError as e: return e.code,json.loads(e.read() or b"{}")
def must(r,*ok):
    if r[0] not in (ok or (200,201,204)): sys.exit(f"{R}Unexpected answer {r}{X}")
    return r[1]
def step(t,why):
    print(f"\n{B}{t}{X}\n{D}{why}{X}")
    if not A.auto: input(f"{D}  [Enter]{X} ")
def eco(e): return {} if A.plain else {"ecosystem":e}
def label(x): return (x.get("ecosystem","")+" "+x["package"]).strip()
def summary():
    s=must(call("GET","/summary",tok=OPS)); print(f"  day {s['day']}   open {B}{s['open_exposures']}{X}   overdue {s['overdue']}   exploited {R}{s['exploited_open']}{X}   risk {Y}{s['risk']:,}{X}"); return s
def exposures(tok=OPS):
    for e in must(call("GET","/exposures?limit=20",tok=tok))["exposures"]:
        st=(R+"exploited" if e["exploited"] else Y+"overdue" if e["overdue"] else "open")+X
        print(f"  {e['deployment_id']:<16}{label(e):<20}{e['version']:<9}{e['advisory_id']:<16}fix by day {e['fix_by']:<5}{st}")
FLEET=[("checkout-eu","payments",5,[0,1,2,3,4,5,6]),("checkout-us","payments",5,[0,1,2,3,4,5,6]),("ledger","payments",4,[2,5]),("storefront","web",3,[0,1,2,3,4,5,6]),("search","web",2,[1,2,3]),("warehouse","data",3,[0,2,4,6])]
P,W,H=("plain",)*3 if A.plain else ("plain","wren","heron")
REL=[(W,"http-core","1.4.0"),(W,"http-core","1.4.2"),(W,"http-core","1.5.0"),(H,"pay-sdk","2.0.0" if A.plain else "2.0"),(H,"pay-sdk","2.1.0" if A.plain else "2.1"),(P,"imagekit","3.0.0"),(P,"imagekit","3.0.1")]
v0,v1=REL[3][2],REL[4][2]
RUN={"checkout-eu":[(W,"http-core","1.4.0"),(H,"pay-sdk",v0)],"checkout-us":[(W,"http-core","1.4.0"),(H,"pay-sdk",v0)],"ledger":[(H,"pay-sdk",v0)],"storefront":[(W,"http-core","1.4.0"),(P,"imagekit","3.0.0")],"search":[(W,"http-core","1.4.0")],"warehouse":[(P,"imagekit","3.0.0")]}
def scan(dep,day): must(call("POST",f"/deployments/{dep}/scans",{"day":day,"packages":[{**eco(e),"package":p,"version":v} for e,p,v in RUN[dep]]},SCAN))
for _ in range(60):   # the container may still be starting
    try:
        if call("GET","/health")[0]==200: break
    except OSError: time.sleep(.5)
else: sys.exit(f"No service answers at {A.url}. Start the container first.")
print(f"{B}Exposure{X}: which of our systems are at risk today, and what do we patch first?")
step("1. A company with six systems","Three teams. Each system has a criticality from 1 to 5 and days when it may be changed.")
must(call("POST","/_test/reset",{"teams":[{"team_id":t,"token":"demo-"+t} for t in("payments","web","data")],"deployments":[{"deployment_id":d,"team_id":t,"criticality":c,"windows":w} for d,t,c,w in FLEET],"feed_token":FEED,"scanner_token":SCAN,"ops_token":OPS}))
for e,p,v in REL: must(call("POST","/releases",{**eco(e),"package":p,"version":v,"day":0},FEED))
for d in RUN: scan(d,1); print(f"  {d:<16}"+", ".join(f"{p} {v}" for _,p,v in RUN[d]))
step("2. Three security advisories arrive","The service works out which systems are exposed, and by when each must be fixed.")
for i,(e,p,fx,sev) in enumerate([(W,"http-core","1.4.2",92),(H,"pay-sdk",v1,75),(P,"imagekit","3.0.1",45)]):
    must(call("POST","/advisories",{**eco(e),"advisory_id":f"ADV-{i+1}","package":p,"ranges":[{"introduced":None,"fixed":fx}],"severity":sev,"likelihood":[300,120,20][i],"day":2},FEED))
exposures(); s0=summary()
step("3. Attackers start using one of them","An exploited advisory weighs ten times more. Watch the risk figure.")
must(call("POST","/advisories/ADV-2/exploited",{"day":2},FEED)); s1=summary()
step("4. Operations has three patch slots today","The service decides which upgrades to make. This is the hard part, and the part two agents competed on.")
body={"day":2,"slots":3}; first=call("POST","/plans",body,OPS,"plan-day-2"); plan=must(first)["plan"]
for u in plan["upgrades"]: print(f"  {G}upgrade{X} {u['deployment_id']:<16}{label(u)} to {u['version']}")
step("5. Teams carry out the plan and the scanner reports back","Only a scan changes what the service believes is running. The plan alone changes nothing.")
for u in plan["upgrades"]: RUN[u["deployment_id"]]=[(e,p,u["version"] if p==u["package"] else v) for e,p,v in RUN[u["deployment_id"]]]
for d in {u["deployment_id"] for u in plan["upgrades"]}: scan(d,2)
s2=summary(); print(f"  {G}Risk fell from {s1['risk']:,} to {s2['risk']:,} with {len(plan['upgrades'])} upgrades.{X}")
step("6. The network drops and the client asks again","The same request with the same key gets the same answer. Nobody is patched twice.")
print("  same answer:",G+"yes"+X if call("POST","/plans",body,OPS,"plan-day-2")==first else R+"NO"+X)
step("7. The web team signs in","A team sees its own systems. Another team's system does not even appear to exist.")
exposures("demo-web"); c=call("GET","/deployments/ledger",tok="demo-web"); print(f"  web asks for the payments ledger: {c[0]} {c[1]['error']['code']}")
if A.container:
    step("8. We pull the plug","The container is killed without warning, then started again. Every answer it gave must still be true.")
    before=must(call("GET","/exposures?limit=500",tok=OPS)); subprocess.run(["docker","kill",A.container],check=True,capture_output=True); subprocess.run(["docker","start",A.container],check=True,capture_output=True)
    for _ in range(120):
        try:
            if call("GET","/health")[0]==200: break
        except OSError: time.sleep(.5)
    print("  state identical after the kill:",G+"yes"+X if must(call("GET","/exposures?limit=500",tok=OPS))==before else R+"NO"+X)
if not A.plain: print(f"\n{B}Now the dashboard:{X} {A.url}/dashboard   token: {OPS}")

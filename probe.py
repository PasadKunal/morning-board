import json,time,collections
import update as U
from urllib.parse import urlsplit
U.DB=U.Store(U.DATA/"jobs.db");U.PAGE="x";now=time.time()
old={r["id"]:r["posted"] for r in U.DB.q("SELECT id,posted FROM jobs")}
def st(n):
    J=[j for j in U.jobs_json()["jobs"] if j["bucket"]=="match" and j["read"] and j["live"]!=0]
    print(n,[(d,sum(j["dated"] for j in J if j["posted"]>now-d*86400),sum(j["posted"]>now-d*86400 for j in J)) for d in(1,3,30)]);return J
st("before");U.run_pages();U.run_pages();J=st("after")
print(collections.Counter((j["source"],urlsplit(j["url"]).netloc) for j in J if not j["dated"]).most_common(40))
for r in U.DB.q("SELECT * FROM jobs"):
    if r["posted"]<old.get(r["id"],0)-2*86400:print("OLDER",r["company"],"|",r["title"],"|",round((now-old[r["id"]])/86400),"->",round((now-r["posted"])/86400),r["url"][:90])

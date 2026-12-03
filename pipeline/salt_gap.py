import sqlite3,sys,json,collections
db=sqlite3.connect(sys.argv[1])
bv=collections.Counter()
for (s,) in db.execute("select salts from brand where discontinued=0"):
    for n,_ in json.loads(s): bv[n]+=1
gap=collections.Counter()
for (s,) in db.execute("select salts from ja_product where mrp>0"):
    for n,_ in json.loads(s):
        if bv[n]<3: gap[n]+=1
json.dump({"gap":sorted(gap),"vocab":[n for n,c in bv.most_common() if c>=3]},open(sys.argv[2],"w"))
print(len(gap), len([n for n,c in bv.items() if c>=3]))

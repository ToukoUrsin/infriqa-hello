import sqlite3,sys,json,random
db=sqlite3.connect(sys.argv[1])
q=lambda s,a=():db.execute(s,a).fetchall()
print("ja keyed",q("select count(*) from ja_product where match_key is not null"), "ja unkeyed", q("select count(*) from ja_product where match_key is null and mrp>0"))
for r in q("select drug_code,generic_name,salts,form,release from ja_product where match_key is null and mrp>0 limit 25"): print("  UNK",r)
for n in ["Glycomet-GP 2","Telma 40","Rosuvas 10","Ecosprin 75","Dolo 650","Pan 40","Augmentin 625","Thyronorm 50","Amlong 5","Montair LC","Shelcal 500","Atorva 10","Metsmall 500","Janumet"]:
    rows=q("select b.id,b.name,b.price,b.pack_label,b.salts,b.form,b.release,b.composition_complete,b.ja_code,j.generic_name,j.mrp,j.unit_size from brand b join brand_fts f on f.rowid=b.id left join ja_product j on j.drug_code=b.ja_code where brand_fts match ? and b.discontinued=0 order by length(b.name) limit 2",('"'+n.replace('-',' ')+'"*',))
    for r in rows: print(n,"=>",r)
random.seed(3)
ids=[r[0] for r in q("select id from brand where ja_code is not null and discontinued=0")]
for i in random.sample(ids,20):
    print("RND",q("select b.name,b.salts,b.form,b.release,j.generic_name from brand b join ja_product j on j.drug_code=b.ja_code where b.id=?",(i,))[0])

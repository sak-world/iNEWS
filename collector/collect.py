import urllib.request, xml.etree.ElementTree as ET, json, hashlib, datetime, pathlib
FEEDS={
'GoogleNewsTamil':'https://news.google.com/rss?hl=ta&gl=IN&ceid=IN:ta',
'GoogleNewsTN':'https://news.google.com/rss/search?q=Tamil+Nadu+when:1d&hl=en-IN&gl=IN&ceid=IN:en',
'HinduTN':'https://www.thehindu.com/news/national/tamil-nadu/feeder/default.rss',
'HinduNational':'https://www.thehindu.com/news/national/feeder/default.rss',
'IndianExpress':'https://indianexpress.com/feed/',
'BBCTamil':'https://feeds.bbci.co.uk/tamil/rss.xml',
'DinamalarGN':'https://news.google.com/rss/search?q=site:dinamalar.com+when:1d&hl=ta&gl=IN&ceid=IN:ta',
'HinduTamilGN':'https://news.google.com/rss/search?q=site:hindutamil.in+when:1d&hl=ta&gl=IN&ceid=IN:ta',
'News18TamilGN':'https://news.google.com/rss/search?q=site:tamil.news18.com+when:1d&hl=ta&gl=IN&ceid=IN:ta',
}
out=[]
for src,url in FEEDS.items():
 try:
  d=urllib.request.urlopen(urllib.request.Request(url,headers={'User-Agent':'Mozilla/5.0'}),timeout=20).read()
  root=ET.fromstring(d)
  for it in root.findall('.//item'):
   title=(it.findtext('title') or '').strip(); link=(it.findtext('link') or '').strip(); pub=(it.findtext('pubDate') or '').strip(); desc=(it.findtext('description') or '').strip()
   if title: out.append({'source':src,'title':title,'link':link,'published':pub,'summary':desc,'id':hashlib.md5(title.lower().encode()).hexdigest()})
  print(src,'ok')
 except Exception as e: print(src,'ERR',e)
# dedupe title id keep first, sort published desc string fallback
seen={}; 
for x in out: seen.setdefault(x['id'],x)
items=list(seen.values())
p=pathlib.Path.home()/'workspace/inews/collector/pool.json'; p.write_text(json.dumps({'collected_at':datetime.datetime.now(datetime.timezone.utc).isoformat(),'count':len(items),'items':items},ensure_ascii=False,indent=1))
print('pool',len(items),p)

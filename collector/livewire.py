import json,pathlib,email.utils,re
root=pathlib.Path.home()/'workspace/inews'; d=json.loads((root/'collector/pool.json').read_text())
def ts(x):
 try:return email.utils.parsedate_to_datetime(x['published']).timestamp()
 except:return 0
src={'GoogleNewsTN','HinduTN','DinamalarGN','HinduTamilGN','News18TamilGN'}
bad=re.compile(r'வாஸ்து|பல்லி|ஜோதிட|ராசி பலன்|horoscope|astrology|trailer|box office|வசூல்|WTC|final|ஃபைனல்|sport|cricket|படத்தில்|cinema|movie|டயர்|tyre|சிற்பம்|பட இயக்குநர்|history|வரலாறு|கால்வாய்|recipe|சமையல்|தகன|சிபில்|CIBIL|கடன்',re.I)
tn=re.compile(r'தமிழ்|Tamil|சென்னை|Chennai|மதுரை|Madurai|கோவை|Coimbatore|திருச்சி|Trichy|சேலம்|Salem|விஜய்|Vijay|ஸ்டாலின்|Stalin|உதயநிதி|Udhayanidhi|TVK|DMK|AIADMK|BJP|மாவட்ட|district|அரசு|government|நீதிமன்றம்|court|HC|SC',re.I)
items=[x for x in d['items'] if x['source'] in src and any('\u0b80'<=c<='\u0bff' for c in x['title']) and not bad.search(x['title']) and tn.search(x['title'])]
items=sorted(items,key=ts,reverse=True)[:20]
(root/'collector/livewire.json').write_text(json.dumps(items,ensure_ascii=False,indent=1))
(root/'tn-ta/livewire.json').write_text(json.dumps(items,ensure_ascii=False,indent=1))
print('\n'.join(x['title'] for x in items))

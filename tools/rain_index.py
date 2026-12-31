"""Read the CWA rain player’s public image list. Do not download the PNGs."""
import json, re, time
from datetime import datetime, timezone, timedelta
from pathlib import Path
from playwright.sync_api import sync_playwright

stations = {'RCSL':'樹林','RCNT':'南屯','RCLY':'林園'}
frames = {k:set() for k in stations}
pattern = re.compile(r'CV1_(RCSL|RCNT|RCLY)_3600_(\d{14})_[a-fA-F0-9]{64}\.png')
def collect(text):
    for m in pattern.finditer(text):
        frames[m[1]].add(m[0])

sources=set()
listing_info={}
def inspect_listing(body):
    names=re.findall(r'(?m)(?:^|[;\n])\s*(?:(?:var|let|const)\s+|window\.)?([A-Za-z_$][\w$]*)\s*=',body)
    listing_info['variables']=sorted(set(names))[:30]
    listing_info['count']=len(pattern.findall(body))

def response(r):
    if r.url.startswith('https://www.cwa.gov.tw/') and r.request.resource_type in ('document','script','xhr','fetch'):
        try:
            body=r.text()
            collect(body)
            path=r.url.split('?')[0]
            if len(pattern.findall(body))>1 and path.endswith(('.json','.js','.txt','.xml')):
                sources.add(path)
                inspect_listing(body)
        except Exception:
            pass

def load(page):
    page.on('response',response)
    page.on('request',lambda r: collect(r.url))
    page.route('**/*',lambda route: route.abort() if route.request.resource_type in ('image','media','font') else route.continue_())
    page.goto('https://www.cwa.gov.tw/V8/C/W/OBS_Radar_rain.html',wait_until='domcontentloaded')
    page.wait_for_timeout(1800)
    for code,name in stations.items():
        if len(frames[code])>=90:
            continue
        radio=page.locator('input[type=radio]').evaluate_all("""(items,info)=>items.findIndex(i=>i.value.includes(info[0])||Array.from(i.labels||[]).some(l=>l.innerText.includes(info[1])))""",[code,name])
        if radio>=0:
            page.locator('input[type=radio]').nth(radio).evaluate('e=>e.click()')
        else:
            page.get_by_text(name,exact=False).first.evaluate('e=>e.click()',timeout=3000)
        page.wait_for_timeout(1200)
        collect(page.content())
        if len(frames[code])<80:
            # Trigger the same change events as stepping through the history menu.
            page.evaluate("""async()=> {
              const s=[...document.querySelectorAll('select')].sort((a,b)=>b.length-a.length)[0];
              if(!s||s.length<5)return;
              for(let i=0;i<Math.min(s.length,240);i++){
                s.selectedIndex=i;s.dispatchEvent(new Event('change',{bubbles:true}));
                await new Promise(r=>setTimeout(r,35));
              }
            }""")
            page.wait_for_timeout(600)

if __name__=='__main__':
    import urllib.request
    src='https://www.cwa.gov.tw/Data/js/obs_img/Observe_radar_rain.js'
    try:
        with urllib.request.urlopen(src,timeout=12) as response_file:
            payload=response_file.read().decode('utf-8-sig',errors='replace')
            inspect_listing(payload)
            collect(payload)
            sources.add(src)
            listing_info['cors']=response_file.headers.get('Access-Control-Allow-Origin','')
    except OSError as e:
        print(str(e))
    if min(map(len,frames.values()))<40:
      with sync_playwright() as p:
        browser=p.chromium.launch(channel='chrome')
        load(browser.new_page(locale='zh-TW',timezone_id='Asia/Taipei'))
        browser.close()
    now=time.time()
    def recent(name):
        stamp=pattern.fullmatch(name)[2]
        t=datetime.strptime(stamp,'%Y%m%d%H%M%S').replace(tzinfo=timezone(timedelta(hours=8)))
        return -120<=now-t.timestamp()<=4*3600
    result={k:sorted(n for n in v if recent(n)) for k,v in frames.items()}
    print({k:len(v) for k,v in result.items()})
    if max(map(len,result.values()))<2:
        raise SystemExit('Incomplete CWA listings; keeping last successful index')
    # Test only the newest frame at each station, without retaining images.
    import urllib.request, struct
    verified={}
    for code,names in result.items():
        if not names: continue
        img=f'https://www.cwa.gov.tw/Data/radar_rain/CV1_{code}_3600/{names[-1]}'
        try:
            with urllib.request.urlopen(img,timeout=12) as response:
                header=response.read(24)
                if header[:8]==b'\x89PNG\r\n\x1a\n' and len(header)==24:
                    verified[code]=[names[-1],*struct.unpack('>II',header[16:24])]
        except OSError as e:
            print(code,str(e))
    print(verified)
    result['verified']=verified
    result['generatedAt']=int(now)
    result['listingInfo']=listing_info
    result['publicListings']=sorted(sources)
    Path('rain.json').write_text(json.dumps(result,indent=1))

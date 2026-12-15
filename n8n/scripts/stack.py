import os,sys,json,subprocess as sp,datetime,tempfile,hashlib,shutil,time,fcntl,urllib.request,tarfile,sqlite3,re
from pathlib import Path
os.umask(0o077)
root=Path(__file__).resolve().parents[1]
os.chdir(root)
os.environ['PATH']='/Applications/Docker.app/Contents/Resources/bin:'+os.environ['PATH']
node=shutil.which('node') or '/Applications/ChatGPT.app/Contents/Resources/node'
key=Path(os.getenv('KEY_FILE') or Path.home()/'.n8n-recovery/key')
dest=root/'backups'
source=root
def require(ok,msg):
    if not ok: raise SystemExit(msg)
def run(*args,out=sp.PIPE,inp=None,data=None):
    p=sp.run(args,stdout=out,stderr=sp.PIPE,stdin=inp,input=data)
    require(not p.returncode,'Failed: '+' '.join(map(str,args[:3]))+' (diagnostics suppressed for privacy)')
    return (p.stdout or b'').decode().strip()
def docker(*a,**kw): return run('docker',*a,**kw)
def compose(*a,**kw):
    files=['-f',str(source/'compose.yml')]
    if (source/'restore.yml').exists():files+=['-f',str(source/'restore.yml')]
    return docker('compose','-p','n8n',*files,*a,**kw)
services=['sandbox-api','sandbox-runner-1','searxng','n8n','runners']
paths={'data':'/home/node/.n8n','tls':'/tls','engine':'/var/lib/docker','search':'/etc/searxng','cache':'/var/cache/searxng'}
def inspect_stack():
    info=json.loads(docker('inspect',*compose('ps','-aq').split()))
    vols={}; images={}; running=[]
    for c in info:
        svc=c['Config']['Labels']['com.docker.compose.service']
        if c['State']['Running']:running.append(svc)
        images[svc]=[c['Config']['Image'],c['Image']]
        for m in c['Mounts']:
            if m['Type']=='bind':
                require(Path(m['Source']).read_bytes()==(source/'searxng-settings.yml').read_bytes(),'Settings bind differs')
            else:
                k=next(k for k,v in paths.items() if v==m['Destination'])
                require(vols.setdefault(k,m['Name'])==m['Name'],'Mount mismatch')
    require(set(vols)==set(paths) and set(images)==set(services+['sandbox-certs']),'Unexpected stack layout')
    return vols,images,running
def digest(f):
    h=hashlib.sha256()
    with f.open('rb') as s:
        for b in iter(lambda:s.read(1048576),b''):h.update(b)
    return h.hexdigest()
def check_key():
    require(key.is_file() and key.stat().st_size==32 and not key.stat().st_mode&0o077,
            'Recovery key must be a private 32-byte file (mode 600)')
    require(shutil.which(node),'Install Node.js before processing a backup')

def crypt(mode,a,b):run(node,root/'scripts/crypt.js',mode,key,a,b)

def check_checksum(archive):
    checksum=archive.with_suffix('.sha256')
    require(checksum.is_file(),'Backup checksum file is missing')
    fields=checksum.read_text().split(maxsplit=1)
    require(len(fields)==2 and fields[1].strip()==archive.name and fields[0]==digest(archive),
            'Encrypted backup checksum mismatch')
def checkdb(dir):
    db=sqlite3.connect(str(dir/'database.sqlite'))
    require(db.execute('pragma integrity_check').fetchone()==('ok',),'SQLite integrity failed')
    require(json.loads((dir/'config').read_text())['encryptionKey'],'Missing key')
    counts={t:db.execute('select count(*) from '+t).fetchone()[0] for t in ['workflow_entity','credentials_entity','execution_entity']}
    db.close()
    print(counts,flush=True)
    return counts
def verify(archive,tmp):
    clear=tmp/'verified.tar'
    crypt('open',archive,clear)
    unpack=tmp/'verified';unpack.mkdir()
    with tarfile.open(clear) as t:
        for m in t:
            require(m.isfile() and Path(m.name).name==m.name,'Invalid member')
            t.extract(m,unpack)
    manifest=json.loads((unpack/'manifest.json').read_text())
    for name,h in manifest['sha256'].items():
        require(Path(name).name==name and digest(unpack/name)==h,'Checksum mismatch')
    test=tmp/'db';test.mkdir()
    with tarfile.open(unpack/'data.tar') as t:
        for m in t:
            if m.name in ['./config','./database.sqlite','./database.sqlite-wal','./database.sqlite-shm']:
                require(m.isfile(),'Unexpected data type')
                t.extract(m,test)
    if manifest['live']:shutil.copyfile(unpack/'online.sqlite',test/'database.sqlite')
    manifest["counts"]=checkdb(test)
    return unpack,manifest
def snapshot(live=False):
    vols,images,running=inspect_stack()
    require(live or not running,'Stack must be stopped')
    dest.mkdir(exist_ok=True,mode=0o700)
    require(key.is_file(),'Missing recovery key')
    require(not key.stat().st_mode&0o077,'Key permissions must be 600')
    stamp=datetime.datetime.utcnow().strftime('%Y%m%dT%H%M%SZ')+('-live' if live else '-cold')
    with tempfile.TemporaryDirectory(dir=dest) as d:
        tmp=Path(d);stage=tmp/'stage';stage.mkdir()
        for name in ['.env','compose.yml','searxng-settings.yml']:
            shutil.copyfile(source/name,stage/name)
        with tarfile.open(stage/'legacy.tar','w') as t:
            for pattern in ('*.json','split/*.json','workflows/private/*.json'):
                for f in root.glob(pattern):t.add(f,arcname=str(f.relative_to(root)))
        if live:
            js="""const s=require('node:sqlite'),fs=require('fs'),p=fs.mkdtempSync('/tmp/n8n-copy-')+'/db';s.backup(new s.DatabaseSync('/home/node/.n8n/database.sqlite',{readOnly:true}),p).then(()=>{fs.createReadStream(p).on('close',()=>fs.unlinkSync(p)).pipe(process.stdout)})"""
            with (stage/'online.sqlite').open('wb') as f:compose('exec','-T','n8n','node','-e',js,out=f)
        for k,v in vols.items():
            print('Copying',k,flush=True)
            exclude=['--exclude=database.sqlite*'] if live and k=='data' else []
            with (stage/(k+'.tar')).open('wb') as f:
                docker('run','--rm','--network=none','--user=0','--mount','type=volume,src='+v+',dst=/src,readonly,volume-nocopy','--entrypoint','tar',images['n8n'][1],'-C','/src',*exclude,'-cf','-','.',out=f)
        refs={svc:docker('image','inspect',h,'--format','{{index .RepoDigests 0}}') for svc,(_,h) in images.items()}
        manifest=dict(refs=refs,live=live,stamp=stamp,volumes=vols,images=images,sha256={f.name:digest(f) for f in stage.iterdir()})
        (stage/'manifest.json').write_text(json.dumps(manifest,indent=2))
        with tarfile.open(tmp/'plain.tar','w') as t:
            for f in stage.iterdir():t.add(f,arcname=f.name)
        archive=tmp/(stamp+'.gcm')
        crypt('seal',tmp/'plain.tar',archive)
        verify(archive,tmp)
        checksum=digest(archive)
        target=dest/archive.name
        require(not target.exists(),'Duplicate timestamp')
        archive.rename(target)
        target.with_suffix('.sha256').write_text(checksum+'  '+target.name+'\n')
        print('Verified',target,flush=True)
def waitfor(fn,label):
    for _ in range(120):
        try:
            if fn():return
        except (OSError,SystemExit):pass
        time.sleep(1)
    raise SystemExit('Timeout: '+label)
def desktop():
    require(not os.getenv('DOCKER_HOST') and docker('context','show') in ['desktop-linux','default'],
            'Use local Docker Desktop')
    def ready():return sp.run(['docker','info'],stdout=sp.DEVNULL,stderr=sp.DEVNULL).returncode==0
    if not ready():
        run('open','-g','-a','Docker')
        waitfor(ready,'Docker Desktop')
    require(docker('info','--format','{{.OperatingSystem}}')=='Docker Desktop','Use local Docker Desktop')
def start():
    inspect_stack()
    for svc in services:
        cid=compose('ps','-aq',svc)
        docker('start',cid)
        if svc=='sandbox-api':
            waitfor(lambda:docker('inspect','-f','{{.State.Health.Status}}',cid)=='healthy','sandbox API')
    waitfor(lambda:urllib.request.urlopen('http://127.0.0.1:5678/healthz/readiness',timeout=2).status==200,'n8n readiness')
    waitfor(lambda:compose('exec','-T','n8n','node','-e',"fetch('http://searxng:8080/').then(r=>console.log(r.ok))")=='true','SearXNG')
    waitfor(lambda:compose('exec','-T','sandbox-runner-1','docker','info','--format','{{.ServerVersion}}'),'sandbox engine')
    for svc,word in [('runners','ready'),('sandbox-api','registered')]:
        since=docker('inspect','-f','{{.State.StartedAt}}',compose('ps','-aq',svc))
        waitfor(lambda:word in compose('logs','--since',since,svc).lower(),svc+' registration')
    require(set(inspect_stack()[2])==set(services),'Incomplete startup')
    print('n8n ready, sandbox API healthy, engine and search responsive')
def stop():
    running=inspect_stack()[2]
    if 'n8n' in running:
        js="""const d=new(require('node:sqlite').DatabaseSync)('/home/node/.n8n/database.sqlite',{readOnly:true});console.log(d.prepare("select count(*) n from execution_entity where status in ('running','new')").get().n)"""
        require(compose('exec','-T','n8n','node','-e',js)=='0','Active executions. Try again later.')
    if 'sandbox-runner-1' in running:
        require(not compose('exec','-T','sandbox-runner-1','docker','ps','-q'),'Sandbox busy')
    if running:compose('stop','-t','120',*services)
    require(not inspect_stack()[2],'Stop incomplete')
    print('Stopped. Zero stack containers running.',flush=True)
def cold(sleep):
    running=inspect_stack()[2]
    require(not running or set(running)==set(services),'Partial stack. Run make wake first.')
    done=False
    try:
        stop()
        snapshot()
        done=True
    finally:
        if running and (not sleep or not done):start()

def recovery_config(refs,volumes):
    volume_keys={'data':'n8n-data','tls':'sandbox-tls','engine':'engine','search':'search','cache':'cache'}
    override={
        'services':{s:{'image':i} for s,i in refs.items()},
        'volumes':{volume_keys[k]:{'external':True,'name':v} for k,v in volumes.items()},
    }
    override['services']['sandbox-runner-1']['volumes']=['engine:/var/lib/docker']
    override['services']['searxng']['volumes']=['search:/etc/searxng','cache:/var/cache/searxng']
    return json.dumps(override)

def restore(drill):
    path=Path(os.environ.get('BACKUP',''))
    require(path.is_file(),'Supply BACKUP=backups/<timestamp>-cold.gcm')
    check_key()
    check_checksum(path)
    with tempfile.TemporaryDirectory(dir=dest) as d:
        files,m=verify(path,Path(d))
        require(not m['live'],'Use a cold snapshot for full recovery')
        refs=m['refs']
        volumes={k:'n8n_'+name for k,name in zip(paths,['n8n-data','sandbox-tls','engine','search','cache'])}
        config=files/'restore.yml'
        config.write_text(recovery_config(refs,volumes))
        model=json.loads(docker('compose','-p','n8n','--env-file',str(files/'.env'),
                                '-f',str(files/'compose.yml'),'-f',str(config),'config','--format','json'))
        require({v['name'] for v in model['volumes'].values() if v.get('external')}==set(volumes.values()),
                'Recovery configuration does not map all five volumes')
        if not drill:
            require(not docker('ps','-aq','--filter','label=com.docker.compose.project=n8n') and not docker('network','ls','-q','--filter','name=^n8n_default$'),'Restore requires a fresh Docker project')
            require(not set(volumes.values()).intersection(docker('volume','ls','-q').split()),'Existing volume')
            require(not any((root/f).exists() for f in ['.env','restore.yml','legacy.tar']),'Use a clean recovery checkout')
            for name in ['compose.yml','searxng-settings.yml']:
                require((root/name).read_bytes()==(files/name).read_bytes(),'Use matching configuration')
            require(input('Type RESTORE to create a stopped n8n project: ')=='RESTORE','Cancelled')
            for ref in set(refs.values()):docker('pull',ref)
            for service,ref in refs.items():
                require(docker('image','inspect',ref,'--format','{{.Id}}')==m['images'][service][1],
                        'Image platform or build differs from the backup: '+service)
        if drill:
            counts=m['counts']
            require(docker('image','inspect',refs['n8n'],'--format','{{.Id}}')==m['images']['n8n'][1],
                    'The exact n8n image from the backup must be available locally')
            print('Confirming CLI exports against database counts',flush=True)
        for k,v in volumes.items():
            print('Testing' if drill else 'Restoring',k,flush=True)
            mount=['--tmpfs','/restore:rw,size=2500m'] if drill else ['-v',v+':/restore']
            if not drill:docker('volume','create',v)
            command='set -e; cd /restore; tar -xpf -'
            if k=='data' and drill:
                command+='; export N8N_USER_FOLDER=/tmp/testuser; mkdir -p "$N8N_USER_FOLDER"; ln -s /restore "$N8N_USER_FOLDER/.n8n"; export N8N_DIAGNOSTICS_ENABLED=false'
                for kind,table in [('credentials','credentials_entity'),('workflow','workflow_entity')]:
                    count=counts[table]
                    if count:
                        opt=' --decrypted' if kind=='credentials' else ''
                        command+=f'; n8n export:{kind} --all{opt} --output=/restore/.check-{kind}.json >/dev/null'
                        command+=f"""; node -e 'const a=require("/restore/.check-{kind}.json");if(a.length!=={count}||("{kind}"==="credentials"&&a.some(c=>!c.data||typeof c.data!=="object")))process.exit(1)'"""
            with (files/(k+'.tar')).open('rb') as f:
                docker('run','--rm','-i','--pull=never','--network=none','--user=0',*mount,'--entrypoint','sh',refs['n8n'],'-c',command,inp=f)
        if drill:
            print('All five extracts and CLI counts passed')
            return
        for name in ['.env','legacy.tar']:shutil.copyfile(files/name,root/name)
        shutil.copyfile(config,root/'restore.yml')
        compose('create','--pull','never')
        print('Recovered stopped. Keep the original offline before make wake.')
def export():
    js="""const db=new(require('node:sqlite').DatabaseSync)('/home/node/.n8n/database.sqlite',{readOnly:true});
    console.log(JSON.stringify(db.prepare('select nodes,connections from workflow_entity order by id').all().map(w=>{
      const nodes=JSON.parse(w.nodes),ids=new Map(nodes.map((n,i)=>[n.name,i])),edges=[];
      for(const [from,types] of Object.entries(JSON.parse(w.connections))) for(const ports of Object.values(types)) for(const port of ports) for(const e of port||[]) edges.push([ids.get(from),ids.get(e.node)]);
      return {types:nodes.map(n=>n.type.split('.').pop()),edges}
    })))"""
    rows=json.loads(compose('exec','-T','n8n','node','-e',js))
    safe=set('scheduleTrigger code agent lmChatAnthropic outputParserStructured googleSheets toolThink mcpClient if wait switch blotato merge stickyNote manualTrigger set httpRequest executeWorkflow executeWorkflowTrigger chainLlm webhook'.split())
    for row in rows:row['types']=[t if t in safe else 'other' for t in row['types']]
    for row in rows:
        require(all(all(type(i) is int and 0<=i<len(row['types']) for i in edge) for edge in row['edges']),
                'A workflow has an unresolved connection')
    output=root/'workflows/structure.json'
    with tempfile.TemporaryDirectory(dir=output.parent) as folder:
        staged=Path(folder)/output.name
        staged.write_text(json.dumps(rows,indent=2)+'\n')
        staged.replace(output)
    print(len(rows),'sanitized workflow graphs')
def main(action):
    dest.mkdir(mode=0o700,exist_ok=True)
    with (root/'.stack.lock').open('a') as lock:
        try:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            raise SystemExit('Another n8n management command is running')
        desktop()
        if action in ['start','wake']:start()
        elif action=='stop':stop()
        elif action=='restart':stop();start()
        elif action in ['verify','restore']:restore(action=='verify')
        elif action=='export':export()
        elif action=='status':
            compose('ps','-a','--format','{{.Service}} {{.Status}}',out=None)
            if inspect_stack()[2]:compose('stats','--no-stream','--format','{{.Name}} {{.CPUPerc}} {{.MemUsage}}',out=None)
        elif action=='logs':
            service=os.getenv('SERVICE')
            require(not service or service in services+['sandbox-certs'],'Unknown n8n service')
            selection=[service] if service else []
            if os.getenv('RAW')=='1':
                os.execvp('docker',['docker','compose','-p','n8n','logs','--timestamps','--tail','100',
                                    '--follow',*selection])
            logs=compose('logs','--no-color','--timestamps','--tail','100',*selection)
            for line in logs.splitlines():
                prefix,_,msg=line.partition('|')
                if not re.fullmatch(r'[a-z0-9-]+\s*',prefix):continue
                tags=[t for t in 'error warning failed timeout ready registered started listening connected stopped success'.split() if re.search(r'\b'+t+r'\b',msg,re.I)]
                if tags:print(prefix.strip(),*tags)
        elif action in ['backup','sleep','deep-sleep']:
            keep=int(os.getenv('KEEP') or '0')
            require(keep>=0,'Invalid KEEP')
            check_key()
            cold(action!='backup')
            if keep:
                for f in sorted(dest.glob('????????T??????Z-cold.gcm'),reverse=True)[keep:]:
                    if re.fullmatch(r'\d{8}T\d{6}Z-cold.gcm',f.name):
                        f.unlink();f.with_suffix('.sha256').unlink(missing_ok=True)
            if action=='deep-sleep':
                require(not docker('ps','-q'),'Other containers running. Leaving Docker open.')
                require(docker('info','--format','{{.Swarm.LocalNodeState}}')=='inactive',
                        'Docker Swarm is enabled. Leaving Docker open.')
                kubernetes=json.loads(docker('desktop','kubernetes','status','--format','json'))
                require(kubernetes.get('status')=='disabled','Kubernetes is enabled. Leaving Docker open.')
                require(not docker('buildx','history','ls','--builder','desktop-linux','--filter',
                                   'status=running','--format','{{.Ref}}'),
                        'A Docker build is running. Leaving Docker open.')
                require(not docker('ps','-q'),'Other containers running. Leaving Docker open.')
                docker('desktop','stop')
if __name__=='__main__':main(sys.argv[1])

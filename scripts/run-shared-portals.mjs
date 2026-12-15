import {spawn,spawnSync} from 'node:child_process';
import {existsSync} from 'node:fs';
import {fileURLToPath} from 'node:url';
const root=fileURLToPath(new URL('../',import.meta.url));
const candidates=[process.env.PORTAL_PYTHON,root+'backend/.venv/bin/python',root+'backend/.venv/Scripts/python.exe','python3.12','python3','python'].filter(Boolean);
const python=candidates.find(candidate=>{
 if(candidate.includes('/')&&!existsSync(candidate))return false;
 return spawnSync(candidate,['-c','import sys;sys.exit(0 if sys.version_info >= (3,12) else 1)'],{stdio:'ignore'}).status===0;
});
if(!python){console.error('Python 3.12+ is required. Install it and the backend dependencies described in README.md.');process.exit(1);}
const child=spawn(python,['-m','scripts.run_shared_portals',...process.argv.slice(2)],{cwd:root+'backend',stdio:'inherit'});
child.on('error',()=>{console.error('Could not start the portal launcher.');process.exitCode=1;});
child.on('exit',code=>{process.exitCode=code??1;});
for(const signal of ['SIGINT','SIGTERM'])process.on(signal,()=>child.kill(signal));

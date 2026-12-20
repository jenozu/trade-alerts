"""Synthetic standalone test runner. Never switches the owner's checkout."""
import argparse, io, json, os, pathlib, socket, subprocess, sys, tempfile, time, urllib.request, webbrowser, zipfile
ROOT=pathlib.Path(__file__).resolve().parent
REPO=ROOT.parent
BRANCHES={**{f"M0{i}":"feat/standalone-m01-m04" for i in range(1,5)},"M05":"feat/modular-m05-standalone","M06":"feat/standalone-m06-m07","M07":"feat/standalone-m06-m07"}
PORTS={**{f"M0{i}":8810+i for i in range(1,5)},"M05":8055,"M06":8766,"M07":8767}
def run(args, cwd=REPO, env=None, timeout=600):
    subprocess.run(args,cwd=cwd,env=env,check=True,timeout=timeout)
def git(*args):
    return subprocess.check_output(["git","-C",str(REPO),*args])
def setup():
    run([sys.executable,"-m","pip","install","pytest","pyyaml","playwright","tzdata"])
    run([sys.executable,"-m","playwright","install","chromium"])
def prepare(m,folder):
    ref="origin/"+BRANCHES[m]
    sha=git("rev-parse",ref).decode().strip()
    print(m,sha,flush=True)
    with zipfile.ZipFile(io.BytesIO(git("archive","--format=zip",sha))) as z:
        z.extractall(folder)
    env={k:v for k,v in os.environ.items() if k.upper() in {"PATH","SYSTEMROOT","WINDIR","COMSPEC","TEMP","TMP","PATHEXT","LOCALAPPDATA","APPDATA","PROGRAMFILES","PROGRAMFILES(X86)","SYSTEMDRIVE"}}
    home=folder/"test-home";home.mkdir()
    env.update(HOME=str(home),USERPROFILE=str(home),PYTHONPATH=str(folder),PYTHONUNBUFFERED="1")
    # Keep installed browser discovery stable while isolating journal storage.
    if os.name=="nt":
        env["PLAYWRIGHT_BROWSERS_PATH"]=str(pathlib.Path(os.environ["LOCALAPPDATA"])/"ms-playwright")
    return env,sha
def check_port(port):
    with socket.socket() as s:
        if s.connect_ex(("127.0.0.1",port))==0:
            raise RuntimeError(f"Port {port} occupied; close the existing application first")
def fetch(port,path="/",data=None):
    return urllib.request.build_opener(urllib.request.ProxyHandler({})).open(urllib.request.Request(f"http://127.0.0.1:{port}"+path,data=data),timeout=3).read()
def command(m,folder):
    if m in ("M06","M07"):
        return [sys.executable,"-m","standalone_mvp3."+("journal" if m=="M06" else "analytics"),"--demo","--data-dir",str(folder/"demo-data")]
    if m=="M05": return [sys.executable,"standalone/m05/app.py"]
    return [sys.executable,"-m","standalone.tools",m]
def test(m,launch=False):
    with tempfile.TemporaryDirectory(prefix="trade-module-") as tmp:
        folder=pathlib.Path(tmp);env,sha=prepare(m,folder);port=PORTS[m]
        check_port(port)
        if m in ("M06","M07"):
            # Use the existing browser smoke test, restricted to the selected module.
            if not launch:
                p=folder/"standalone_mvp3/browser_check.py"
                source=p.read_text(encoding="utf-8")
                old='(("journal",8766),("analytics",8767))'
                new='(("journal",8766),)' if m=="M06" else '(("analytics",8767),)'
                if source.count(old)!=1: raise RuntimeError("Browser test changed; runner needs review")
                p.write_text(source.replace(old,new),encoding="utf-8")
                run([sys.executable,"-m","standalone_mvp3.browser_check"],folder,env)
                return sha
        if not launch:
            if m=="M05": run([sys.executable,"standalone/m05/test_monitor.py"],folder,env)
            else:
                suite={"M01":"test_signed_snr.py","M02":"test_independent_chart_levels.py","M03":"test_premarket_scenario_report.py","M04":"test_independent_chart_levels.py"}[m]
                run([sys.executable,"-m","pytest","-q","tests/"+suite],folder,env)
        proc=subprocess.Popen(command(m,folder),cwd=folder,env=env)
        try:
            for _ in range(100):
                if proc.poll() is not None: raise RuntimeError("Server exited")
                try: page=fetch(port);break
                except OSError: time.sleep(.2)
            else: raise RuntimeError("Server startup timed out")
            if launch:
                webbrowser.open(f"http://127.0.0.1:{port}")
                input("Press Enter to stop the synthetic application...")
            elif m=="M05":
                run([sys.executable,"standalone/m05/browser_test.py"],folder,env)
            else:
                assert m.encode() in page
                result=json.loads(fetch(port,"/calculate",b"null"))
                if m=="M01": assert len(result["completed"])==6 and all(x["availability"]=="available" for x in result["completed"].values())
                if m=="M02": assert len(result["levels"])==8
                if m=="M03": assert result["status"]=="completed_as_of" and not result["actionable"]
                if m=="M04": assert len(result["drawings"])==8
        finally:
            proc.terminate()
            try: proc.wait(timeout=10)
            except subprocess.TimeoutExpired: proc.kill();proc.wait()
        return sha
def main():
    parser=argparse.ArgumentParser();parser.add_argument("mode",choices=["setup","all","launch",*BRANCHES]);a=parser.parse_args()
    if a.mode=="setup":
        setup();print("SETUP PASS");return 0
    if a.mode=="launch":
        m=input("Module M01-M07: ").strip().upper()
        if m not in BRANCHES: raise ValueError("Invalid module")
        test(m,True);return 0
    results={}
    for m in BRANCHES if a.mode=="all" else [a.mode]:
        try: results[m]={"status":"PASS","sha":test(m)}
        except Exception as e: results[m]={"status":"FAIL","reason":str(e)}
        print(m,results[m],flush=True)
    log=ROOT/"results";log.mkdir(exist_ok=True)
    dest=log/(time.strftime("%Y%m%d-%H%M%S")+"-"+a.mode+".json")
    dest.write_text(json.dumps(results,indent=2),encoding="utf-8")
    print("Results:",dest)
    return int(any(x["status"]!="PASS" for x in results.values()))
if __name__=="__main__":
    try: sys.exit(main())
    except Exception as e: print("FAILED:",e);sys.exit(1)

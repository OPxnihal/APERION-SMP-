#!/usr/bin/env python3
"""TickDoctor: cautious Paper server benchmarking and configuration tuning."""
from __future__ import annotations
import argparse, configparser, datetime as dt, html, json, os, re, shutil, shlex, subprocess, sys, time
from pathlib import Path
from typing import Any
from dotenv import load_dotenv
import psutil
from mcrcon import MCRcon
from ruamel.yaml import YAML

ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env")
SAFE = {
    ("server.properties", "view-distance"): (3, 12, int),
    ("server.properties", "simulation-distance"): (3, 10, int),
    ("spigot.yml", "world-settings.default.entity-activation-range.animals"): (8, 48, int),
    ("spigot.yml", "world-settings.default.entity-activation-range.monsters"): (16, 64, int),
    ("config/paper-world-defaults.yml", "chunks.max-auto-save-chunks-per-tick"): (1, 24, int),
}
COLOR = re.compile(r"§[0-9A-FK-ORa-fk-or]|\x1b\[[0-?]*[ -/]*[@-~]")
def env(name: str, default: str = "") -> str:
    return os.getenv(name, default)
def paths() -> dict[str, Path]:
    base = Path(env("SERVER_DIR", ".")).expanduser().resolve()
    return {"base":base, "server.properties":base/"server.properties", "spigot.yml":base/"spigot.yml",
            "config/paper-world-defaults.yml":base/"config"/"paper-world-defaults.yml"}
def stamp() -> str: return dt.datetime.now().strftime("%Y%m%d-%H%M%S-%f")
def log_change(record: dict[str, Any]) -> None:
    with (ROOT/"changes.jsonl").open("a", encoding="utf-8") as f: f.write(json.dumps(record, ensure_ascii=False)+"\n")
def rcon(command: str) -> str:
    host, password = env("RCON_HOST","127.0.0.1"), env("RCON_PASSWORD")
    if not password: raise RuntimeError("RCON_PASSWORD is missing from .env")
    with MCRcon(host, password, port=int(env("RCON_PORT","25575")), timeout=8) as m: return m.command(command)
def save_consistent_copy(dest: Path) -> None:
    """Copy configured files/worlds while saving is disabled; save-on runs on every path."""
    base=paths()["base"]; dest.mkdir(parents=True, exist_ok=True)
    disabled=False
    try:
        rcon("save-off"); disabled=True
        rcon("save-all flush")
        for rel in ("server.properties","spigot.yml","config/paper-world-defaults.yml"):
            src=base/rel
            if src.exists():
                out=dest/rel; out.parent.mkdir(parents=True,exist_ok=True); shutil.copy2(src,out)
        worlds=[x.strip() for x in env("WORLD_DIRS","world,world_nether,world_the_end").split(",") if x.strip()]
        for world in worlds:
            src=base/world
            if src.exists() and src.is_dir(): shutil.copytree(src,dest/world,dirs_exist_ok=True,ignore=shutil.ignore_patterns("session.lock"))
        (dest/"backup-meta.json").write_text(json.dumps({"created":dt.datetime.now().astimezone().isoformat(),"server_dir":str(base)},indent=2),encoding="utf-8")
    finally:
        # Required even when save-off, flush, or copying fails.
        try: rcon("save-on")
        except Exception as exc: print(f"WARNING: save-on could not be confirmed: {exc}",file=sys.stderr)
def latest_backup() -> Path:
    root=ROOT/"backups"
    candidates=sorted((p for p in root.iterdir() if p.is_dir()),reverse=True) if root.exists() else []
    if not candidates: raise RuntimeError("No backups found. Run 'backup' first.")
    return candidates[0]
def backup() -> Path:
    target=ROOT/"backups"/stamp()
    save_consistent_copy(target)
    print(f"Backup created: {target}")
    return target
def parse_number(text: str, pattern: str) -> float | None:
    m=re.search(pattern,text,re.I)
    return float(m.group(1)) if m else None
def java_memory_mb() -> float | None:
    base=str(paths()["base"])
    for proc in psutil.process_iter(["pid","name","cmdline","memory_info"]):
        try:
            name=(proc.info["name"] or "").lower()
            cmd=" ".join(proc.info["cmdline"] or [])
            if "java" in name and (base in cmd or "paper" in cmd.lower() or "spigot" in cmd.lower()):
                return round(proc.info["memory_info"].rss/1024/1024,1)
        except (psutil.NoSuchProcess,psutil.AccessDenied): pass
    return None
def metrics() -> dict[str, Any]:
    tps_text=COLOR.sub("",rcon("tps"))
    mspt_text=COLOR.sub("",rcon("mspt"))
    # Paper /tps prefixes values with time windows (1m, 5m, 15m).
    tps_tail=tps_text.split(":")[-1]
    tps_vals=re.findall(r"\\d+(?:\\.\\d+)?",tps_tail)
    # /mspt usually labels its first value Mean; older output may use 'NN ms'.
    mean=parse_number(mspt_text,r"(?:mean|average)\\s*[:=]\\s*(\\d+(?:\\.\\d+)?)")
    mspt_value=mean if mean is not None else parse_number(mspt_text,r"(\\d+(?:\\.\\d+)?)\\s*ms")
    if mspt_value is None: mspt_value=parse_number(mspt_text,r"(?:^|\\s)(\\d+(?:\\.\\d+)?)")
    return {"tps":float(tps_vals[0]) if tps_vals else None,
            "mspt":mspt_value,
            "ram_mb":java_memory_mb(),"sampled_at":dt.datetime.now().astimezone().isoformat()}
def benchmark(warmup: int | None=None, duration: int | None=None) -> dict[str, Any]:
    warmup=warmup if warmup is not None else int(env("BENCH_WARMUP","15"))
    duration=duration if duration is not None else int(env("BENCH_DURATION","45"))
    if warmup<0 or duration<5: raise ValueError("Warm-up must be >=0 and duration >=5 seconds")
    print(f"Warm-up {warmup}s, measuring {duration}s...")
    time.sleep(warmup); samples=[]; deadline=time.monotonic()+duration
    while time.monotonic()<deadline:
        try: samples.append(metrics())
        except Exception as e: print(f"Sample skipped: {e}",file=sys.stderr)
        time.sleep(min(5,max(.2,deadline-time.monotonic())))
    valid=[s for s in samples if s["mspt"] is not None]
    if not valid: raise RuntimeError("No MSPT samples received. Check Paper RCON and /mspt support.")
    return {"tps":round(sum(s["tps"] for s in valid if s["tps"] is not None)/max(1,sum(s["tps"] is not None for s in valid)),2),
            "mspt":round(sum(s["mspt"] for s in valid)/len(valid),2),
            "ram_mb":round(sum(s["ram_mb"] for s in valid if s["ram_mb"] is not None)/max(1,sum(s["ram_mb"] is not None for s in valid)),1),
            "samples":len(valid),"warmup_seconds":warmup,"duration_seconds":duration}
def read_property(path: Path, key: str) -> str | None:
    if not path.exists(): return None
    for line in path.read_text(encoding="utf-8").splitlines():
        m=re.match(r"^\s*"+re.escape(key)+r"\s*=(.*)$",line)
        if m: return m.group(1).strip()
    return None
def set_property(path: Path,key: str,value: Any) -> None:
    lines=path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    pattern=re.compile(r"^\s*"+re.escape(key)+r"\s*=")
    for i,line in enumerate(lines):
        if pattern.match(line): lines[i]=f"{key}={value}"; break
    else: lines.append(f"{key}={value}")
    path.write_text("\n".join(lines)+"\n",encoding="utf-8")
def yaml_obj(path: Path):
    y=YAML(); y.preserve_quotes=True
    with path.open(encoding="utf-8") as f: return y,y.load(f) or {}
def nested_get(obj: Any,path: str):
    cur=obj
    for part in path.split("."):
        if not isinstance(cur,dict) or part not in cur: return None
        cur=cur[part]
    return cur
def nested_set(obj: Any,path: str,value: Any):
    parts=path.split("."); cur=obj
    for part in parts[:-1]:
        if part not in cur or not isinstance(cur[part],dict): raise KeyError(path)
        cur=cur[part]
    cur[parts[-1]]=value
def get_value(file: str,key: str):
    p=paths()[file]
    if file=="server.properties": return read_property(p,key)
    if not p.exists(): return None
    _,obj=yaml_obj(p); return nested_get(obj,key)
def set_value(file: str,key: str,value: Any):
    p=paths()[file]
    if file=="server.properties": set_property(p,key,value); return
    y,obj=yaml_obj(p); nested_set(obj,key,value)
    with p.open("w",encoding="utf-8") as f: y.dump(obj,f)
def suggestions() -> list[dict[str,Any]]:
    out=[]
    for (file,key),(low,high,typ) in SAFE.items():
        old=get_value(file,key)
        if old is None: continue
        try: current=typ(old)
        except (ValueError,TypeError): continue
        new=current
        if key.endswith("view-distance") and current>8: new=8
        elif key.endswith("simulation-distance") and current>6: new=6
        elif "entity-activation-range" in key and current>32: new=32
        elif key.endswith("max-auto-save-chunks-per-tick") and current>8: new=8
        if new!=current and low<=new<=high:
            out.append({"file":file,"key":key,"old":current,"new":new,"reason":"Reduce server-side work during busy ticks.","impact":"Fewer distant chunks/entities are processed; players may notice reduced simulation or view range." if "distance" in key or "activation" in key else "Autosave work is spread more conservatively; crash recovery may lose a little more recent progress.","risk":"Low to medium; compare the same benchmark before keeping it."})
    return out
def ai_suggestions(base: list[dict[str,Any]]) -> list[dict[str,Any]]:
    endpoint=env("AI_BASE_URL"); model=env("AI_MODEL"); key=env("AI_API_KEY")
    if not (endpoint and model and key): return base
    import urllib.request
    safe_context=[{"file":s["file"],"key":s["key"],"value":s["old"]} for s in base]
    payload={"model":model,"temperature":0,"messages":[{"role":"system","content":"Return only JSON array of objects with file,key,new,reason,impact,risk. You may only use keys and numeric ranges from this allow-list: "+json.dumps({f+"|"+k:[lo,hi] for (f,k),(lo,hi,t) in SAFE.items()})+". Never request secrets, IPs, commands, or other data."},{"role":"user","content":json.dumps(safe_context)}]}
    req=urllib.request.Request(endpoint.rstrip("/")+"/chat/completions",data=json.dumps(payload).encode(),headers={"Authorization":"Bearer "+key,"Content-Type":"application/json"})
    try:
        with urllib.request.urlopen(req,timeout=12) as resp: body=json.loads(resp.read())
        raw=body["choices"][0]["message"]["content"]
        data=json.loads(raw)
        if not isinstance(data,list): raise ValueError("AI response must be a JSON array")
        result=[]
        for item in data:
            if not isinstance(item,dict): continue
            file,keyname=item.get("file"),item.get("key")
            rule=SAFE.get((file,keyname))
            if not rule: continue
            low,high,typ=rule
            if not isinstance(item.get("new"),(int,float)) or isinstance(item["new"],bool) or not low<=item["new"]<=high: continue
            old=get_value(file,keyname)
            if old is None: continue
            result.append({"file":file,"key":keyname,"old":old,"new":typ(item["new"]),
                "reason":str(item.get("reason","AI recommendation"))[:300],"impact":str(item.get("impact","Review gameplay impact"))[:300],"risk":str(item.get("risk","Review before applying"))[:100]})
        return result or base
    except Exception as exc:
        print(f"AI unavailable or invalid response; using built-in rules: {exc}",file=sys.stderr)
        return base
def stop_server():
    try: rcon("stop")
    except Exception as exc: print(f"RCON stop request: {exc}",file=sys.stderr)
    wait=int(env("STOP_TIMEOUT","60")); deadline=time.monotonic()+wait
    while time.monotonic()<deadline:
        if java_memory_mb() is None: return
        time.sleep(1)
    raise RuntimeError("Server process still appears to be running after stop timeout.")
def start_server():
    command=env("START_COMMAND")
    if not command: raise RuntimeError("START_COMMAND missing from .env")
    # Deliberately no shell: AI output is never executed and .env is tokenized safely.
    args=shlex.split(command)
    if not args: raise RuntimeError("START_COMMAND is empty")
    subprocess.Popen(args,cwd=paths()["base"],stdout=open(ROOT/"server-start.log","a",encoding="utf-8"),stderr=subprocess.STDOUT,start_new_session=True)
    time.sleep(int(env("START_WAIT","20")))
    rcon("list") # confirms RCON is reachable after startup
def restore(source: Path):
    base=paths()["base"]
    stop_server()
    for rel in ("server.properties","spigot.yml","config/paper-world-defaults.yml"):
        src=source/rel; dst=base/rel
        if src.exists(): dst.parent.mkdir(parents=True,exist_ok=True); shutil.copy2(src,dst)
    for world in [x.strip() for x in env("WORLD_DIRS","world,world_nether,world_the_end").split(",") if x.strip()]:
        src=source/world; dst=base/world
        if src.exists():
            if dst.exists(): shutil.rmtree(dst)
            shutil.copytree(src,dst)
    start_server()
def apply_one(s: dict[str,Any], baseline: dict[str,Any]):
    before=backup()
    record={"timestamp":dt.datetime.now().astimezone().isoformat(),"file":s["file"],"key":s["key"],"old":s["old"],"new":s["new"],"backup":str(before),"before":baseline,"status":"pending"}
    try:
        stop_server()
        set_value(s["file"],s["key"],s["new"])
        start_server()
        after=benchmark(baseline["warmup_seconds"],baseline["duration_seconds"])
        record["after"]=after
        if after["mspt"]>baseline["mspt"]*1.10:
            record["status"]="rolled_back_mspt_regression"
            restore(before); record["rollback"]="automatic: MSPT >10% worse"
            print("MSPT worsened by more than 10%; restored backup.")
        else:
            record["status"]="applied"
            print(f"Applied. MSPT {baseline['mspt']} -> {after['mspt']}")
    except Exception as exc:
        record["status"]="rolled_back_start_or_apply_failure"; record["error"]=str(exc)
        try: restore(before); record["rollback"]="automatic: apply/start failure"
        except Exception as rb: record["rollback_error"]=str(rb)
        print(f"Change failed and rollback attempted: {exc}",file=sys.stderr)
    finally: log_change(record)
def do_scan():
    print("Configuration scan")
    for file in paths():
        if file=="base": continue
        p=paths()[file]; print(f"  {file}: {'found' if p.exists() else 'MISSING'}")
    print(f"Java RSS: {java_memory_mb()} MB")
    try: print(json.dumps(metrics(),indent=2))
    except Exception as e: print(f"RCON metrics unavailable: {e}")
def do_report():
    records=[]
    log=ROOT/"changes.jsonl"
    if log.exists():
        for line in log.read_text(encoding="utf-8").splitlines():
            try: records.append(json.loads(line))
            except json.JSONDecodeError: pass
    rows=[]
    for r in records:
        after=r.get("after") or {}
        rows.append("<tr>"+ "".join(f"<td>{html.escape(str(v if v is not None else '—'))}</td>" for v in [r.get("timestamp"),r.get("file"),r.get("key"),r.get("old"),r.get("new"),r.get("status"),(r.get("before") or {}).get("mspt"),after.get("mspt")])+"</tr>")
    doc="""<!doctype html><html><head><meta charset="utf-8"><title>TickDoctor report</title><style>body{font:15px system-ui;max-width:1100px;margin:40px auto;padding:0 18px;color:#172033}table{border-collapse:collapse;width:100%}th,td{border:1px solid #ccd2dc;padding:9px;text-align:left}th{background:#eef2f7}</style></head><body><h1>TickDoctor report</h1><p>Configuration changes and post-change benchmark results. MSPT is lower-is-better.</p><table><thead><tr><th>Time</th><th>File</th><th>Key</th><th>Before</th><th>After</th><th>Status</th><th>Before MSPT</th><th>After MSPT</th></tr></thead><tbody>"""+ "".join(rows)+ "</tbody></table></body></html>"
    out=ROOT/"tickdoctor-report.html"; out.write_text(doc,encoding="utf-8"); print(f"Report: {out}")
def demo():
    print("=== TICKDOCTOR DEMO — SIMULATED (NO MINECRAFT SERVER) ===")
    before={"tps":19.8,"mspt":34.2,"ram_mb":1820,"warmup_seconds":2,"duration_seconds":5}
    print("Baseline:",json.dumps(before))
    fake={"file":"server.properties","key":"view-distance","old":12,"new":8,"reason":"Reduce chunk workload.","impact":"Less distant terrain is visible.","risk":"Low"}
    print("\nSuggestion")
    for k in ("file","key","old","new","reason","impact","risk"): print(f"  {k}: {fake[k]}")
    answer=input("\nType yes to simulate approval: ").strip().lower()
    if answer=="yes":
        after={"tps":20.0,"mspt":29.1,"ram_mb":1770,"warmup_seconds":2,"duration_seconds":5}
        record={"timestamp":dt.datetime.now().astimezone().isoformat(),"mode":"SIMULATED","file":fake["file"],"key":fake["key"],"old":12,"new":8,"status":"simulated_applied","before":before,"after":after}
        log_change(record); print("SIMULATED apply accepted; no files or server were changed.")
        print("Simulated after:",json.dumps(after))
    else: print("SIMULATED: declined; no changes made.")
    print("End of SIMULATED demo.")
def main():
    p=argparse.ArgumentParser(prog="tickdoctor",description="Benchmark and cautiously tune a Paper server.")
    sub=p.add_subparsers(dest="cmd",required=True)
    for name in ("scan","backup","bench","optimize","rollback","report","demo"): sub.add_parser(name)
    a=p.parse_args()
    try:
        if a.cmd=="scan": do_scan()
        elif a.cmd=="backup": backup()
        elif a.cmd=="bench": print(json.dumps(benchmark(),indent=2))
        elif a.cmd=="optimize":
            base=benchmark(); print("Baseline:",json.dumps(base))
            ideas=ai_suggestions(suggestions())
            if not ideas: print("No safe built-in suggestions for the current config."); return
            for s in ideas:
                print("\n"+json.dumps(s,indent=2))
                if input("Apply this single change? Type yes: ").strip().lower()=="yes":\n                    base=benchmark(); print("Before:",json.dumps(base)); apply_one(s,base)
                else: print("Skipped.")
        elif a.cmd=="rollback":
            source=latest_backup(); print(f"Restoring {source}; this stops the server first.")
            if input("Type yes to confirm rollback: ").strip().lower()=="yes": restore(source); log_change({"timestamp":dt.datetime.now().astimezone().isoformat(),"status":"manual_rollback","backup":str(source)})
            else: print("Rollback cancelled.")
        elif a.cmd=="report": do_report()
        elif a.cmd=="demo": demo()
    except KeyboardInterrupt: print("\nInterrupted.",file=sys.stderr); sys.exit(130)
    except Exception as exc: print(f"ERROR: {exc}",file=sys.stderr); sys.exit(1)
if __name__=="__main__": main()

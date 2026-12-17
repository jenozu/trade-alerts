import {useEffect,useState} from 'react';

type Result={snapshot_id:string;analysis_cutoff_utc:string;analysis_at_utc:string;contract:{contract_name:string|null;contract_id:string|null};readiness:{state:string;not_ready:string[]};ready_at_completion:boolean};
type Req={request_id:string;trigger:string;status:'pending'|'completed'|'failed';requested_utc:string;completed_utc:string|null;latency_ms:number|null;historical:boolean;current:boolean;actionable:boolean;not_current_reason:string|null;result:Result|null;failure:string|null;last_rejection:string|null};
type Summary={latest:Req|null;requests:Req[]};

const et=(v:string|null)=>v?new Date(v).toLocaleTimeString('en-US',{timeZone:'America/New_York',hour12:false})+' ET':'—';

export function PremarketPanel(){
  const [data,setData]=useState<Summary|null>(null);const [busy,setBusy]=useState(false);const [err,setErr]=useState('');
  useEffect(()=>{let alive=true;let t:number|undefined;const poll=async()=>{try{const r=await fetch('/api/premarket',{cache:'no-store'});if(!r.ok)throw Error();const d=await r.json();if(alive){setData(d);setErr('')}}catch{if(alive){setData(null);setErr('Refresh status unavailable')}}finally{if(alive)t=window.setTimeout(poll,1000)}};void poll();return()=>{alive=false;if(t!==undefined)window.clearTimeout(t)}},[]);
  const request=async()=>{setBusy(true);try{const r=await fetch('/api/premarket/refresh',{method:'POST',headers:{'content-type':'application/json'},body:'{}'});if(!r.ok)throw Error();}catch{setErr('Refresh request failed')}finally{setBusy(false)}};
  const pending=data?.requests.find(r=>r.status==='pending');
  const c=data?.latest;
  const label=(r:Req)=>r.actionable?'CURRENT · actionable':r.current?'CURRENT · not actionable ('+r.result!.readiness.state+')':'NOT CURRENT · '+(r.not_current_reason??'unknown')+' · not actionable';
  return <section className="panel premarket" aria-label="Premarket refresh"><h2>Premarket refresh <small>manual · read-only</small></h2>
    <button onClick={request} disabled={busy||!!pending}>{pending?'Refreshing…':'Refresh now'}</button>
    {err&&<p role="alert">{err}</p>}
    {pending&&<p>Waiting for analysis newer than {et(pending.requested_utc)}{pending.last_rejection?' · last check: '+pending.last_rejection:''}</p>}
    {c&&c.result?<div className={'premarket-current '+(c.current?'':'stale')} data-testid="premarket-latest"><strong>{label(c)}</strong>
      <small>Analysis cutoff {et(c.result.analysis_cutoff_utc)} · analysed {et(c.result.analysis_at_utc)} · Contract {c.result.contract.contract_name??'—'}</small>
      <small>Requested {et(c.requested_utc)} · Completed {et(c.completed_utc)} · {c.latency_ms} ms</small>
      {c.result.readiness.not_ready.length>0&&<small>Not ready: {c.result.readiness.not_ready.join(', ')}</small>}</div>:<p>No completed refresh yet.</p>}
    <ul className="premarket-history">{data?.requests.filter(r=>r.request_id!==c?.request_id&&r.status!=='pending').slice(0,5).map(r=><li key={r.request_id} className="historical">{r.status==='completed'?'HISTORICAL · not actionable · cutoff '+et(r.result!.analysis_cutoff_utc):'FAILED · '+r.failure} · requested {et(r.requested_utc)}</li>)}</ul>
  </section>;
}

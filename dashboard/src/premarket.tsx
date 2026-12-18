import {useEffect,useState} from 'react';
import {PremarketScenarioReport} from './b03/PremarketScenarioReport';

type Result={snapshot_id:string;analysis_cutoff_utc:string;analysis_at_utc:string;contract:{contract_name:string|null;contract_id:string|null};readiness:{state:string;not_ready:string[]};report_scope?:'partial_independent_context'|'full_analysis';strategy_analysis?:'pending'|'completed'};
type Req={scenario_report?:unknown;historical?:boolean;request_id:string;trigger:string;status:'pending'|'completed'|'failed';requested_utc:string;completed_utc:string|null;latency_ms:number|null;historical:boolean;actionable:false;result:Result|null;failure:string|null;last_rejection:string|null};
type Summary={latest:Req|null;requests:Req[]};

const et=(v:string|null)=>v?new Date(v).toLocaleTimeString('en-US',{timeZone:'America/New_York',hour12:false})+' ET':'—';

export function PremarketPanel(){
  const [data,setData]=useState<Summary|null>(null);const [selected,setSelected]=useState<string|null>(null);const [busy,setBusy]=useState(false);const [err,setErr]=useState('');
  useEffect(()=>{let alive=true;let t:number|undefined;const poll=async()=>{if(t!==undefined)window.clearTimeout(t);t=undefined;try{const r=await fetch('/api/premarket',{cache:'no-store'});if(!r.ok)throw Error();const d=await r.json();if(alive){setData(d);setErr('')}}catch{if(alive){setData(null);setErr('Refresh status unavailable')}}finally{if(alive&&t===undefined)t=window.setTimeout(poll,1000)}};
    // B02: background tabs throttle timers to ~1/min; re-poll as soon as the tab is visible again.
    const onVisible=()=>{if(document.visibilityState==='visible')void poll()};document.addEventListener('visibilitychange',onVisible);
    void poll();return()=>{alive=false;document.removeEventListener('visibilitychange',onVisible);if(t!==undefined)window.clearTimeout(t)}},[]);
  const request=async()=>{setBusy(true);try{const r=await fetch('/api/premarket/refresh',{method:'POST',headers:{'content-type':'application/json'},body:'{}'});if(!r.ok)throw Error();}catch{setErr('Refresh request failed')}finally{setBusy(false)}};
  const pending=data?.requests.find(r=>r.status==='pending');
  const c=data?.latest;
  // Select an immutable B01 record by request ID; never combine it with /api/state.
  const reportRecord=(selected?data?.requests.find(r=>r.request_id===selected&&r.status==='completed'):null)??c;
  return <section className="panel premarket" aria-label="Premarket refresh"><h2>Premarket refresh <small>manual · informational as-of report · never actionable</small></h2>
    <button onClick={request} disabled={busy||!!pending}>{pending?'Refreshing…':'Refresh now'}</button>
    {err&&<p role="alert">{err}</p>}
    {pending&&<p>Waiting for analysis newer than {et(pending.requested_utc)}{pending.last_rejection?' · last check: '+pending.last_rejection:''}</p>}
    {c&&c.result?<div className="premarket-current" data-testid="premarket-latest"><strong>{c.result.report_scope==='partial_independent_context'?'PARTIAL REPORT':'LATEST REPORT'} · as of {et(c.result.analysis_cutoff_utc)} · informational, not actionable</strong>
      {c.result.report_scope==='partial_independent_context'&&<small data-testid="premarket-partial">Independent signed SNR and observed context only · full strategy analysis pending · not a completed analysis</small>}
      <small>Readiness at completion: {c.result.readiness.state} · current market status is shown by the live analysis below</small>
      <small>Analysis cutoff {et(c.result.analysis_cutoff_utc)} · analysed {et(c.result.analysis_at_utc)} · Contract {c.result.contract.contract_name??'—'}</small>
      <small>Requested {et(c.requested_utc)} · Completed {et(c.completed_utc)} · {c.latency_ms} ms</small>
      {c.result.readiness.not_ready.length>0&&<small>Not ready: {c.result.readiness.not_ready.join(', ')}</small>}</div>:<p>No completed refresh yet.</p>}
    <div className="premarket-report-selection" aria-label="Frozen report selection">
      {c&&<button type="button" aria-pressed={!selected||selected===c.request_id} onClick={()=>setSelected(null)}>Latest completed report</button>}
      <ul className="premarket-history">{data?.requests.filter(r=>r.request_id!==c?.request_id&&r.status!=='pending').slice(0,5).map(r=><li key={r.request_id} className="historical">{r.status==='completed'?<button type="button" aria-pressed={selected===r.request_id} onClick={()=>setSelected(r.request_id)}>HISTORICAL · cutoff {et(r.result!.analysis_cutoff_utc)} · requested {et(r.requested_utc)}</button>:'FAILED · '+r.failure+' · requested '+et(r.requested_utc)}</li>)}</ul>
    </div>
    {reportRecord&&<PremarketScenarioReport record={reportRecord}/>}
    {!reportRecord&&<p role="status">Frozen report unavailable — use manual refresh.</p>}
  </section>;
}

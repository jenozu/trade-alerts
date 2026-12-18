import type { ReactNode } from 'react';
import './scenario-report.css';

// PR49 wire projection: consume the frozen refresh envelope, never a live Bundle.
type Obj = Record<string, unknown>;
const obj = (v: unknown): Obj => v && typeof v === 'object' && !Array.isArray(v) ? v as Obj : {};
const arr = (v: unknown): unknown[] => Array.isArray(v) ? v : [];
const str = (v: unknown, fallback = 'Unavailable — not supplied') => typeof v === 'string' && v.trim() ? v : fallback;
const num = (v: unknown): v is number => typeof v === 'number' && Number.isFinite(v);
const signed = (v: unknown) => num(v) ? (v > 0 ? '+' : '') + String(v) : '—';
const price = (v: unknown) => num(v) ? v.toLocaleString('en-US', {minimumFractionDigits: 2, maximumFractionDigits: 2}) : '—';
const time = (v: unknown) => typeof v === 'string' && Number.isFinite(Date.parse(v))
  ? new Intl.DateTimeFormat('en-US', {timeZone:'America/New_York', year:'numeric',month:'short',day:'numeric',hour:'2-digit',minute:'2-digit',second:'2-digit',hourCycle:'h23'}).format(new Date(v)) + ' ET'
  : 'Unavailable — timestamp not supplied';
const when = (v: unknown) => <span title={str(v)}>{time(v)}</span>;
const reason = (v: unknown, fallback?: string) => str(obj(v).reason, fallback);
const list = (v: unknown) => arr(v).filter((x): x is string => typeof x === 'string');
const frames = ['1m','5m','15m','30m','1h','4h'] as const;
const structureFrames = ['1d','4h','1h','30m','15m','5m','1m'] as const;
const levelSlots = [
  ['pdh','Previous day high'], ['pdl','Previous day low'],
  ['london_high','London high'], ['london_low','London low'],
  ['overnight_high','Overnight high'], ['overnight_low','Overnight low'],
  ['pmh','Premarket high'], ['pml','Premarket low'],
] as const;
const stepLabels: Record<string,string> = {
  meaningful_known_level:'Meaningful known level', sweep_or_reclaim:'Sweep / reclaim',
  opposite_displacement:'Opposite displacement', qualifying_mss:'Qualifying MSS',
  matching_retest_holds:'Matching retest holds', decisive_displacement_break:'Decisive displacement break',
  acceptance:'Acceptance', retest_holds:'Retest holds', distinct_subsequent_micro_bos:'Distinct subsequent micro BOS',
};
const section = (title: string, children: ReactNode, id?: string) =>
  <section className="b03-card" data-testid={id}><h3>{title}</h3>{children}</section>;
const missing = (message: string) => <p className="b03-muted">{message}</p>;
const validContract = (c: Obj) => c.symbol === 'MNQ' && ['contract_id','contract_name','rollover_id'].every(k => typeof c[k] === 'string' && !!String(c[k]).trim());
const equalFields = (a: Obj,b: Obj,keys:string[]) => keys.every(k => a[k] != null && a[k] === b[k]);

// UI trust boundary, not a replacement for producer validation. No plot or order props,
// callbacks, fetches, timers, live state, browser storage, or export paths.
export function reportPresentation(record: unknown) {
  const envelope = obj(record), report = obj(envelope.scenario_report), result = obj(envelope.result);
  const source = obj(report.source_ref), contract = obj(source.contract), resultContract = obj(result.contract);
  const partial = result.report_scope === 'partial_independent_context' && result.strategy_analysis === 'pending';
  const full = result.report_scope === 'full_analysis' && result.strategy_analysis === 'completed';
  const historical = envelope.historical === true || report.historical === true;
  const scope = partial ? 'Partial — independent context; full strategy pending' : full ? 'Full analysis at completion' : 'Analysis scope unavailable';
  let error: string | null = null;
  if (envelope.status !== 'completed') error = envelope.status === 'pending' ? 'Manual refresh pending — no completed report' : envelope.status === 'failed' ? str(envelope.failure,'Manual refresh failed') : 'No completed report';
  else if (envelope.actionable !== false || report.informational !== true || report.actionable !== false ||
    report.report_version !== 'b03-scenario-report-0.1.0') error = 'Informational report contract missing or unsupported';
  else if (typeof envelope.request_id !== 'string' || envelope.request_id !== report.request_id ||
    typeof envelope.historical !== 'boolean' || report.historical !== envelope.historical) error = 'Report envelope identity/history mismatch';
  else if (report.status !== 'completed_as_of') error = reason(report,'Report unavailable');
  else if (!partial && !full) error = 'Unknown or contradictory analysis scope';
  else if (!validContract(contract) || !validContract(resultContract) ||
    !equalFields(contract,resultContract,['symbol','contract_id','contract_name','rollover_id']) ||
    !equalFields(source,result,['snapshot_id','session_id','sequence','trading_date','analysis_cutoff_utc','analysis_at_utc']) ||
    !num(source.sequence) || typeof source.analysis_cutoff_utc !== 'string' || !Number.isFinite(Date.parse(source.analysis_cutoff_utc)) ||
    typeof source.analysis_at_utc !== 'string' || !Number.isFinite(Date.parse(source.analysis_at_utc)) ||
    !Object.keys(obj(report.sections)).length) error = 'Report source identity, cutoff or sections mismatch';
  return {envelope,report,result,source,contract,partial,historical,scope,error,sections:obj(report.sections)};
}

function SNR({data}:{data:Obj}) {
  const rows = obj(data.rows);
  return section('Signed SNR · completed readings', <>
    <p className="b03-muted">Bullish strictly above +1.25 · bearish strictly below −1.25 · inclusive neutral otherwise. Values retain sign and precision; no entry confirmation.</p>
    <div className="b03-scroll"><table><thead><tr><th>Frame</th><th>Value</th><th>Direction</th><th>Change / slope</th><th>Completed candle / known at</th></tr></thead><tbody>
      {frames.map(tf=>{const row=obj(rows[tf]);const available=row.status==='available'&&num(row.value)&&['bullish','bearish','neutral'].includes(String(row.direction));
        return <tr key={tf} data-testid={'b03-snr-'+tf}><th scope="row">{tf}</th>{available?<><td className="b03-number">{signed(row.value)}</td><td>{str(row.direction)}</td><td>{signed(row.change)} / {signed(row.slope)}</td><td>{when(row.candle_utc)}<small>Known: {when(row.known_at_utc)}</small></td></>:<td colSpan={4}>— · {str(row.status,'UNAVAILABLE')} · {reason(row,'No completed observed reading')}{typeof row.availability==='string'?' · '+row.availability:''}</td>}</tr>})}
    </tbody></table></div><small>{str(data.provisional_note,'Provisional readings not included in this report')}</small>
  </>,'b03-snr');
}
function Structure({data,momentum}:{data:Obj,momentum:Obj}) {
  const rows=obj(data.frames), aggregate=obj(data.legacy_htf_aggregate);
  return section('Higher-timeframe & intraday context', <>
    <div className="b03-context"><div><small>Legacy HTF aggregate</small><strong>{str(aggregate.value)}</strong><small>{str(aggregate.note,'Not a session bias')}</small></div><div><small>Lower-timeframe momentum</small><strong>{str(momentum.ltf_momentum)}</strong></div><div><small>Legacy alignment</small><strong>{str(momentum.legacy_alignment)}</strong><small>{str(momentum.note,'Alignment definition not supplied')}</small></div></div>
    <p className="b03-muted">Session bias: {reason(data.session_bias,'Unavailable — no approved session bias')}.</p>
    <div className="b03-scroll"><table><thead><tr><th>Frame</th><th>Published observation</th><th>Evidence / known at</th></tr></thead><tbody>{structureFrames.map(tf=>{const x=obj(rows[tf]);return <tr key={tf}><th scope="row">{tf==='1d'?'Daily':tf}</th>{x.status==='observed'?<><td>{str(x.description)}<small>{str(x.kind)} · {x.completed===true?'Completed':x.completed===false?'Provisional observation — not confirmation':'Finality unavailable'}</small></td><td>{str(x.evidence_id)}<small>{when(x.known_at_utc)} · observed {when(x.observed_at_utc)}</small></td></>:<td colSpan={2}>{reason(x,'No published structure observation')}</td>}</tr>})}</tbody></table></div>
  </>,'b03-structure');
}
function Levels({data}:{data:Obj}) {
  const slots=obj(data.slots);
  return section('Eight session levels · as-of manual reference', <>
    <p className="b03-muted">Previous RTH: {str(data.previous_rth_date)} · Coverage freshness at cutoff: {data.fresh===true?'Fresh at cutoff':data.fresh===false?'Not fresh at cutoff':'Unavailable'}.</p>
    <div className="b03-scroll"><table><thead><tr><th>Level</th><th>Price</th><th>Finality / reason</th><th>Coverage / window</th></tr></thead><tbody>{levelSlots.map(([key,label])=>{const x=obj(slots[key]), ready=obj(x.readiness);const shown=(x.status==='final'||x.status==='developing')&&num(x.price)&&typeof ready.start_utc==='string'&&typeof ready.end_utc==='string';
      return <tr key={key} data-testid={'b03-level-'+key}><th scope="row">{label}</th><td className="b03-number">{shown?price(x.price):'—'}</td><td>{shown?str(x.status):'UNAVAILABLE'}{shown?<small>{str(x.id)} · known {when(x.known_at_utc)}<br/>{str(x.source)}</small>:<small>{reason(x,reason(data,'Price or validated window not supplied'))}</small>}</td><td>{num(ready.observed_minutes)&&num(ready.expected_minutes)?ready.observed_minutes+' / '+ready.expected_minutes+' minutes':'Coverage unavailable'}{num(ready.missing_minutes)&&<small>Missing: {ready.missing_minutes}{ready.first_missing_utc?' · first '+time(ready.first_missing_utc):''}</small>}{ready.start_utc&&ready.end_utc?<small>{when(ready.start_utc)} → {when(ready.end_utc)}</small>:<small>Window unavailable</small>}{typeof ready.reason==='string'&&<small>{ready.reason}</small>}</td></tr>})}</tbody></table></div>
    <small>Read-only reference; never authorizes plotting or chart synchronization.</small>
  </>,'b03-levels');
}
function StructureItem({item}:{item:Obj}) {
  const z=obj(item.zone);
  return <div className="b03-item"><strong>{str(item.label)} · {str(item.kind)}</strong><span className="b03-number">{num(z.lower)&&num(z.upper)?(z.lower===z.upper?price(z.lower):price(z.lower)+' – '+price(z.upper)):'Zone unavailable'}</span><small>{str(item.timeframe)} · {str(item.status)} · known {when(item.known_at_utc)}</small><small>{str(item.id)} · {str(item.source)}</small>{typeof item.note==='string'&&<small>{item.note}</small>}</div>;
}
function Significant({data}:{data:Obj}) {
  const selected=obj(data.selected);
  return section('Validated significant structural levels', <>
    {(['support_resistance','liquidity'] as const).map(k=>{const x=obj(selected[k]);return <div key={k} className="b03-subsection"><h4>{k==='liquidity'?'Selected liquidity':'Selected support / resistance'}</h4>{x.status==='selected'&&Array.isArray(x.items)?x.items.length?x.items.map((v,i)=><StructureItem key={i} item={obj(v)}/>):missing('Evaluated selection — none'):missing(reason(x,'No authorized selection'))}</div>})}
    <p className="b03-muted">{reason(data.significance,'Significance policy unavailable')}</p>
    <h4>Unranked existing observations · not selected levels or targets</h4>{arr(data.unranked_observations).length?arr(data.unranked_observations).map((v,i)=><StructureItem key={i} item={obj(v)}/>):missing('No unranked observations supplied')}
  </>,'b03-significant');
}
function Scenarios({data,partial}:{data:Obj,partial:boolean}) {
  const slots=arr(data.scenarios).slice(0,2);
  return section('Conditional scenarios · not entry confirmation', <>
    {partial?missing('Full strategy analysis pending — scenario hypotheses unavailable in partial report'):slots.length===0?missing('No supported candidate observations supplied — no scenario inferred'): <div className="b03-pair">{slots.map((v,i)=>{const x=obj(v), invalid=obj(x.invalidation);return <article className="b03-candidate" key={i}><h4>{x.slot==='Conditional observation A'||x.slot==='Conditional observation B'?x.slot:'Conditional observation · source slot unavailable'} · {str(x.family,'Family unavailable')}</h4><p>{str(x.status,'UNAVAILABLE')} · {reason(x,'No supported hypothesis')}</p><small>Candidate ID: {str(x.candidate_id)}</small><h4>Confirmation requirements</h4>{arr(x.steps).length?<ol>{arr(x.steps).map((v,j)=>{const s=obj(v);return <li key={j}>{stepLabels[str(s.step,'')]??'Unknown requirement'} · {str(s.status,'UNAVAILABLE').replaceAll('_',' ')}<small>{list(s.evidence_ids).length?'Evidence: '+list(s.evidence_ids).join(', '):'No linked evidence supplied'}</small></li>})}</ol>:missing('Confirmation requirements unavailable')}
      <h4>Legacy transitions · not verified confirmations</h4>{arr(x.legacy_observations).length?arr(x.legacy_observations).map((v,j)=>{const l=obj(v);return <p key={j}>{str(l.description)}<small>{str(l.evidence_id)} · {when(l.available_at_utc)}</small></p>}):missing('No legacy transitions supplied')}
      <h4>Invalidation requirements</h4><p>{str(invalid.criteria,'Invalidation criteria unavailable')}</p>{list(invalid.legacy_text_unverified).length>0&&<p className="b03-muted">Unverified legacy description: {list(invalid.legacy_text_unverified).join('; ')}</p>}</article>})}</div>}
    <p className="b03-muted">{reason(data.ranking,'Ranking unavailable')} · {reason(data.entry_stop_targets,'Entry, stop and targets withheld')}</p>
  </>,'b03-scenarios');
}
export function PremarketScenarioReport({record}:{record:unknown}) {
  const p=reportPresentation(record), {source,contract,envelope,result,sections:s}=p;
  return <section className="b03-report" aria-label="Premarket scenario report">
    <div className="b03-title"><h2>Premarket scenario report</h2><strong>Informational as-of · never actionable</strong></div>
    <p className="b03-muted">Frozen report only. Never a current market status, signal, order instruction or plot authorization.</p>
    {p.error?<p role="status" data-testid="b03-unavailable">UNAVAILABLE · {p.error}</p>:<>
      <div className="b03-meta" data-testid="b03-header"><div><small>Exact contract</small><strong>{str(contract.contract_name)} · {str(contract.symbol)}</strong><small>{str(contract.contract_id)} · rollover {str(contract.rollover_id)}</small></div><div><small>Report status</small><strong>{p.historical?'HISTORICAL REPORT':'Completed as-of report'}</strong><small>{p.scope}</small></div><div><small>Analysis cutoff</small><strong>{when(source.analysis_cutoff_utc)}</strong><small>{str(source.analysis_cutoff_utc)} · trading date {str(source.trading_date)}</small></div></div>
      <details className="b03-provenance"><summary>Report provenance & readiness at completion</summary><p>Requested {when(envelope.requested_utc)} · completed {when(envelope.completed_utc)} · analysed {when(source.analysis_at_utc)} · {num(envelope.latency_ms)?envelope.latency_ms+' ms':'Latency unavailable'}</p><p>Request {str(envelope.request_id)} · snapshot {str(source.snapshot_id)} · session {str(source.session_id)} · sequence {num(source.sequence)?source.sequence:'Unavailable'}</p><p>Source {str(contract.data_source)} · origin {str(source.analysis_origin)} · dataset {str(source.dataset_id)}</p><p>Readiness: {str(obj(result.readiness).state)}{list(obj(result.readiness).not_ready).length?' · not ready: '+list(obj(result.readiness).not_ready).join(', '):''}</p></details>
      {list(p.report.warnings).map((w,i)=><p key={i} className="b03-warning">{w}</p>)}
      <div className="b03-pair"><Structure data={obj(s.higher_timeframe_context)} momentum={obj(s.momentum)}/><SNR data={obj(s.signed_snr)}/></div>
      <div className="b03-pair"><Levels data={obj(s.session_levels)}/><Significant data={obj(s.significant_structure)}/></div>
      <Scenarios data={s} partial={p.partial}/>
    </>}
  </section>;
}

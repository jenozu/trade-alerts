import React from 'react';
import {Bundle,Snapshot,Level,Zone,et,zone,readBundle} from './contracts';

export const pairs = {
 previous_day:['pdh','pdl'], london:['london_high','london_low'],
 overnight:['overnight_high','overnight_low'], premarket:['pmh','pml']
} as const;
type Pair=keyof typeof pairs;
const names:Record<Pair,string>={previous_day:'Previous day (RTH)',london:'London',overnight:'Overnight',premarket:'Premarket'};
const labels:Record<string,string>={pdh:'PDH',pdl:'PDL',london_high:'London high',london_low:'London low',overnight_high:'Overnight high',overnight_low:'Overnight low',pmh:'PMH',pml:'PML'};
type Report={status:'final'|'developing'|'unavailable';reason:string|null;start_utc:string;end_utc:string;expected_minutes:number;observed_minutes:number;missing_minutes:number;first_missing_utc:string|null;known_at_utc:string|null};
type Drawing={id:string;type:'horizontal_line'|'zone';label:string;zone:Zone;timeframe:string;scenario_id:null;source:string;status:'active'|'stale';available_at_utc:string};
type Entry={category:'levels'|'liquidity'|'support_resistance';level:Level;drawing:Drawing};
type MarketFeed=Snapshot['feed']&{last_received_utc:string|null;warnings:string[]};
export type ContextPublication={version:1;snapshot_id:string;session_id:string;instrument:Snapshot['instrument'];as_of_utc:string;trading_date:string;previous_rth_date:string;market_feed:MarketFeed;last_completed_utc:string|null;fresh:boolean;readiness:Record<Pair,Report>;entries:Entry[];structural_unavailable:Record<string,string>};
export type ContextBundle=Bundle&{contextual_levels?:ContextPublication};
const fail=()=>{throw Error('Invalid contextual publication')};
const utc=(x:unknown):number=>typeof x==='string'&&/T.*(?:Z|\+00:00)$/.test(x)?Date.parse(x):NaN;
// JavaScript dates have millisecond precision; Python UTC can include microseconds.
const ageMatches=(actual:number|null,expected:number|null)=>actual===null||expected===null?actual===expected:Number.isFinite(actual)&&Number.isFinite(expected)&&Math.abs(actual-expected)<0.001001;
const tick=(x:number)=>Number.isFinite(x)&&Number.isInteger(x*4);
const identity=(a:Snapshot['instrument'],b:Snapshot['instrument'])=>a.symbol===b.symbol&&a.contract_id===b.contract_id&&a.contract_name===b.contract_name&&a.rollover_id===b.rollover_id&&a.data_source===b.data_source&&a.metadata_verified===b.metadata_verified;
const sameZone=(a:Zone,b:Zone)=>a.lower===b.lower&&a.upper===b.upper;
const known=(v:unknown,cutoff:number)=>Number.isFinite(utc(v))&&utc(v)<=cutoff;
export function readContextBundle(b:ContextBundle,mode='fixture'):ContextBundle{
 readBundle(b,mode);
 const c=b.contextual_levels;if(c===undefined)return b;
 const s=b.snapshot as Snapshot&{session_id:string;session_et:{trading_date:string}};
 const cutoff=utc(s.as_of_utc);
 if(!c||c.version!==1||c.snapshot_id!==s.snapshot_id||c.session_id!==s.session_id||c.as_of_utc!==s.as_of_utc||!identity(c.instrument,s.instrument)||c.trading_date!==s.session_et.trading_date||c.last_completed_utc!==(s.last_completed_candle?.close_utc??null)||typeof c.fresh!=='boolean'||!Array.isArray(c.entries))fail();
 const f=c.market_feed,age=c.last_completed_utc===null?null:(cutoff-utc(c.last_completed_utc))/1000;
 if(!f||!ageMatches(f.completed_age_seconds,age)||(age!==null&&(!Number.isFinite(age)||age<0))||
  !['fresh','stale','degraded','unknown'].includes(f.freshness)||!['connected','disconnected','reconnecting','unknown'].includes(f.connection)||
  (f.last_received_utc===null?(f.age_seconds!==null||f.freshness==='fresh'):(!known(f.last_received_utc,cutoff)||!ageMatches(f.age_seconds,(cutoff-utc(f.last_received_utc))/1000)))||
  (f.max_completed_age_seconds!==null&&(!Number.isFinite(f.max_completed_age_seconds)||f.max_completed_age_seconds<0)))fail();
 if(c.fresh&&(!s.last_completed_candle?.completed||!known(s.last_completed_candle.received_at_utc,cutoff)||f.last_received_utc===null||utc(f.last_received_utc)<utc(s.last_completed_candle.received_at_utc)||f.connection!=='connected'||f.freshness!=='fresh'||age===null||f.max_completed_age_seconds===null||f.completed_age_seconds===null||f.completed_age_seconds>f.max_completed_age_seconds||(!c.instrument.metadata_verified&&c.instrument.data_source!=='synthetic')))fail();
 const ids=new Set<string>(),levelIds=new Set<string>();
 for(const e of c.entries){
  const l=e.level,d=e.drawing;
  if(!['levels','liquidity','support_resistance'].includes(e.category)||!l.id||levelIds.has(l.id)||!/^drawing:[0-9a-f]{24}$/.test(d.id)||ids.has(d.id)||d.scenario_id!==null||
    !['active','final','developing','untouched','approached','mitigated'].includes(l.status)||!tick(l.zone.lower)||!tick(l.zone.upper)||l.zone.lower>l.zone.upper||!sameZone(l.zone,d.zone)||
    d.type!==(l.zone.lower===l.zone.upper?'horizontal_line':'zone')||d.label!==l.label||d.source!==l.source||d.timeframe!==l.timeframe||d.available_at_utc!==l.available_at_utc||!known(l.available_at_utc,cutoff)||d.status!==(c.fresh?'active':'stale'))fail();
  if(e.category==='levels'&&(!Object.values(pairs).flat().some(x=>x===l.label)||l.id!=='session:'+l.label||l.timeframe!=='session'||l.kind!=='session_level'||d.type!=='horizontal_line'))fail();
  if(e.category==='liquidity'&&l.kind!=='liquidity'||e.category==='support_resistance'&&l.kind!=='support_resistance')fail();
  ids.add(d.id);levelIds.add(l.id);
 }
 for(const key of Object.keys(pairs) as Pair[]){
  const r=c.readiness?.[key],entries=c.entries.filter(e=>e.category==='levels'&&pairs[key].some(x=>x===e.level.label));
  if(!r||!['final','developing','unavailable'].includes(r.status)||!Number.isFinite(utc(r.start_utc))||!Number.isFinite(utc(r.end_utc))||utc(r.start_utc)>=utc(r.end_utc)||
    ![r.expected_minutes,r.observed_minutes,r.missing_minutes].every(n=>Number.isInteger(n)&&n>=0)||r.observed_minutes+r.missing_minutes!==r.expected_minutes)fail();
  if(r.status==='unavailable'){if(entries.length||r.known_at_utc!==null||typeof r.reason!=='string')fail();continue;}
  if(entries.length!==2||!known(r.known_at_utc,cutoff)||r.missing_minutes!==0||r.expected_minutes===0||r.reason!==null||
    (r.status==='final'?cutoff<utc(r.end_utc):cutoff>=utc(r.end_utc))||entries.some(e=>e.level.status!==r.status||e.level.available_at_utc!==r.known_at_utc))fail();
  const high=entries.find(e=>e.level.label===pairs[key][0]),low=entries.find(e=>e.level.label===pairs[key][1]);
  if(!high||!low||high.level.zone.lower<low.level.zone.lower)fail();
 }
 return b;
}

export function contextFresh(c:ContextPublication,b:ContextBundle,status:string,integrated:boolean){
 return c.fresh&&(!integrated||(['ready','warming_up_or_degraded','context_ready_analysis_pending'].includes(status)&&b.analysis_gate?.state!=='feed_unhealthy'))&&
  (!b.provider_feed||(b.provider_feed.connection==='connected'&&b.provider_feed.freshness==='fresh'));
}
export function contextOverlays(c:ContextPublication,fresh:boolean){
 return c.entries.map(({level:l,drawing:d,category})=>({id:d.id,label:labels[l.label]??l.label,zone:l.zone,
  layer:(category==='levels'?'Session levels':'Liquidity') as 'Session levels'|'Liquidity',
  status:fresh?l.status:'stale',detail:(fresh?'':'STALE · ')+l.status+' · '+et(l.available_at_utc)+' · '+l.source}));
}
export function ContextPanel({c,fresh}:{c:ContextPublication;fresh:boolean}){
 return <section className="panel contextual" aria-label="Independent contextual levels">
  <h2>Contextual levels <small>Independent of strategy readiness</small></h2>
  <p className="note">Market observation feed: {fresh?'fresh at publication':'stale / unconfirmed for this display'} · As of {et(c.as_of_utc)}. Context only, not entry signals.</p>
  <table><thead><tr><th>Session</th><th>High</th><th>Low</th><th>Readiness</th></tr></thead><tbody>
  {(Object.keys(pairs) as Pair[]).map(k=>{const r=c.readiness[k],find=(label:string)=>c.entries.find(e=>e.category==='levels'&&e.level.label===label);
   const hi=find(pairs[k][0]),lo=find(pairs[k][1]);
   const state=r.status==='unavailable'?'Unavailable':fresh?(r.status==='final'?'Completed':'Developing'):'Stale · '+(r.status==='final'?'completed':'developing');
   return <tr key={k} data-testid={'context-'+k}><th scope="row">{names[k]}<small>{et(r.start_utc)} – {et(r.end_utc)}</small></th>
   <td>{hi?zone(hi.level.zone):'—'}</td><td>{lo?zone(lo.level.zone):'—'}</td><td><strong>{state}</strong><small>{r.reason?.replaceAll('_',' ')??r.observed_minutes+' / '+r.expected_minutes+' minutes'}</small></td></tr>;
  })}</tbody></table>
 </section>;
}

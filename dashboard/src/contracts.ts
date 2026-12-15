// UI projection of schemas/live_first/v1.schema.json. Python validates before export.
export const frames = ['1m','5m','15m','30m','1h','4h'] as const;
export type TF = typeof frames[number];
export type State = 'WAIT'|'WATCH'|'READY'|'ENTRY VALID'|'INVALIDATED'|'NO ANALYSIS';
export type Zone = {lower:number;upper:number};
export type Instrument={symbol:'MNQ';contract_id:string;contract_name:string;rollover_id:string;data_source:string;metadata_verified:boolean};
export type Candle={instrument:Instrument;timeframe:TF;open_utc:string;close_utc:string;available_at_utc:string;received_at_utc:string;completed:boolean;open:number;high:number;low:number;close:number};
export type Level={id:string;kind:string;label:string;zone:Zone;timeframe:string;source:string;status:string;available_at_utc:string};
export type Reading={value:number|null;direction:string|null;slope:number|null;change:number|null;history:{candle_utc:string;available_at_utc:string;value:number}[];candle_utc:string|null;available_at_utc:string|null;completed:boolean|null;availability:string};
export type Scenario={id:string;direction:string;family:string;state:State;htf_context:string;ltf_momentum:string;entry_zone:Zone|null;stop_loss:number|null;targets:Level[];risk_distance_points:number|null;risk_warnings:string[];invalidation_conditions:string[];confirmations:{id:string;description:string;status:string;evidence_id:string|null}[]};
export type Evidence={id:string;kind:string;description:string;completed:boolean;available_at_utc:string};
export type Snapshot={contract_type:'mnq-live';schema_version:'1.0.0';snapshot_id:string;sequence:number;as_of_utc:string;analysis_at_utc:string;session_et:{timestamp:string;phase:string};instrument:Instrument;feed:{connection:string;freshness:string;age_seconds:number|null;completed_age_seconds:number|null;max_completed_age_seconds:number;reason:string|null};last_completed_candle:Candle|null;provisional_candle:Candle|null;timeframes:Record<TF,{snr:Reading}>;htf_context:string|null;ltf_momentum:string|null;alignment:string|null;levels:Level[]|null;liquidity:Level[]|null;fair_value_gaps:Level[]|null;preferred_scenario:Scenario|null;alternative_scenario:Scenario|null;setup_state:State;observations:Evidence[];warnings:string[];provenance:{analysis_origin:string;dataset_id:string};drawings:unknown[]};
export type Bundle={snapshot:Snapshot;candles:Record<TF,Candle[]>;provisional_snr?:Partial<Record<TF,Reading|null>>;snr_alignment?:string|null;processing_ms?:number;
 // Display-only runtime warmup status: published as /api/state "display" beside the bundle
 // (never recorded, not part of the snapshot contract) and merged here client-side.
 warmup?:Record<TF,{availability:string;completed_bars:number;required_bars:number}>;warmup_snr?:Record<TF,Reading>;
 analysis_gate?:{state:'ready'|'warming_up'|'feed_unhealthy';not_ready:TF[]};
 provider_feed?:{connection:string;freshness:string;age_seconds:number|null;completed_age_seconds:number|null;reason:string|null;warnings:string[]}};
export const signed=(v:number|null)=>v===null?'—':(v>0?'+':'')+v.toFixed(2);
export const direction=(v:number|null)=>v===null?'unavailable':v>1.25?'bullish':v< -1.25?'bearish':'neutral';
export const price=(v:number|null)=>v===null?'—':v.toLocaleString('en-US',{minimumFractionDigits:2,maximumFractionDigits:2});
export const zone=(z:Zone|null)=>z===null?'—':z.lower===z.upper?price(z.lower):price(z.lower)+' – '+price(z.upper);
export const et=(v:string|null)=>v?new Date(v).toLocaleString('en-US',{timeZone:'America/New_York',month:'short',day:'numeric',hour:'2-digit',minute:'2-digit',second:'2-digit',hour12:false})+' ET':'—';
export const healthy=(s:Snapshot)=>s.feed.connection==='connected'&&s.feed.freshness==='fresh'&&s.last_completed_candle?.completed===true&&s.feed.completed_age_seconds!==null&&s.feed.completed_age_seconds<=s.feed.max_completed_age_seconds;
export function readBundle(b:Bundle, mode='fixture'):Bundle {
 const s=b.snapshot;
 if(s.contract_type!=='mnq-live'||s.schema_version!=='1.0.0'||s.instrument.symbol!=='MNQ'||(mode==='fixture'?(s.instrument.data_source!=='synthetic'||s.provenance.analysis_origin!=='manual_example'):(s.provenance.analysis_origin!==(mode==='live'?'engine_recorded':'engine_reconstructed')||(mode==='synthetic'?s.instrument.data_source!=='synthetic':!s.instrument.data_source.startsWith('projectx_'))))) throw Error('Unsupported fixture contract');
 const cutoff=Date.parse(s.as_of_utc);
 if(!Number.isFinite(cutoff))throw Error('Invalid cutoff');
 for(const tf of frames){
  const bars=b.candles[tf]; const reading=s.timeframes[tf].snr;
  if(reading.value!==null&&(!Number.isFinite(reading.value)||reading.direction!==direction(reading.value)))throw Error('Inconsistent SNR');
  const w=b.warmup_snr?.[tf];
  if(w&&(w.value!==null&&(!Number.isFinite(w.value)||w.direction!==direction(w.value))||(w.available_at_utc!==null&&Date.parse(w.available_at_utc)>cutoff)))throw Error('Inconsistent warmup SNR');
  let prev=-Infinity;
  for(const c of bars){const t=Date.parse(c.open_utc);if(c.instrument.contract_id!==s.instrument.contract_id||c.instrument.rollover_id!==s.instrument.rollover_id||c.instrument.symbol!=='MNQ'||(mode==='fixture'||mode==='synthetic'?c.instrument.data_source!=='synthetic':!c.instrument.data_source.startsWith('projectx_'))||c.timeframe!==tf||!Number.isFinite(t)||t<=prev||Date.parse(c.available_at_utc)>cutoff||Date.parse(c.received_at_utc)>cutoff||(c.completed&&Date.parse(c.close_utc)>cutoff))throw Error('Invalid candle boundary');prev=t;}
 }
 return b;
}
export function exportLevels(s:Snapshot){return JSON.stringify({source:'SYNTHETIC ONLY — NOT FOR TRADING',schema_version:s.schema_version,snapshot_id:s.snapshot_id,as_of_utc:s.as_of_utc,instrument:s.instrument,setup_state:s.setup_state,drawings:s.drawings,preferred_scenario:s.preferred_scenario,alternative_scenario:s.alternative_scenario},null,2)}

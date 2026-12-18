import {createRoot} from 'react-dom/client';
import {PremarketScenarioReport} from '../src/b03/PremarketScenarioReport';
const root=createRoot(document.getElementById('root')!);
const name=new URLSearchParams(location.search).get('case')??'full';
fetch('./cases.generated.json').then(r=>{if(!r.ok)throw Error('Generate fixtures first');return r.json()}).then(cases=>{
  root.render(<PremarketScenarioReport record={cases[name]}/>);
}).catch(()=>root.render(<p role="alert">Synthetic fixtures unavailable. Run generate_cases.py first.</p>));

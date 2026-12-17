import {test,expect} from '@playwright/test';
import {direction} from '../src/contracts';
test('strict thresholds and missing values',()=>{expect(direction(1.25)).toBe('neutral');expect(direction(-1.25)).toBe('neutral');expect(direction(1.25001)).toBe('bullish');expect(direction(-1.25001)).toBe('bearish');expect(direction(null)).toBe('unavailable');});
test('healthy fixture, six timeframes, mode, chart controls, export and screenshots',async({page})=>{
 await page.goto('/');await expect(page.getByRole('heading',{name:'ENTRY VALID',exact:true})).toBeVisible();
 await expect(page.getByRole('img',{name:'Interactive MNQ candlestick chart'})).toBeVisible();
 for(const tf of ['5m','15m','30m','1h','4h','1m']){await page.getByRole('button',{name:tf,exact:true}).click();await expect(page.getByRole('heading',{name:'Price action MNQ / '+tf})).toBeVisible();}
 await page.getByRole('button',{name:'Zoom +',exact:true}).click();await page.getByRole('button',{name:'Reset view'}).click();
 await page.getByLabel('FVG',{exact:true}).uncheck();await page.getByLabel('FVG',{exact:true}).check();
 await page.screenshot({path:'screenshots/healthy.png',fullPage:true});
 await page.getByRole('button',{name:'Educational',exact:true}).click();await expect(page.getByText('SNR is not an entry trigger.',{exact:false})).toBeVisible();
 const dl=page.waitForEvent('download');await page.getByRole('button',{name:'Export synthetic levels'}).click();expect((await dl).suggestedFilename()).toBe('synthetic-mnq-levels.json');
 await page.getByRole('button',{name:'Market Replay',exact:false}).click();await expect(page.getByText('Planned module — not implemented in this assignment.')).toBeVisible();
});
for(const [id,state,blocked] of [['stale_snapshot','NO ANALYSIS',true],['disconnected_snapshot','NO ANALYSIS',true],['no_analysis','NO ANALYSIS',true],['failed_retest','INVALIDATED',true],['ready','READY',false],['provisional_snapshot','READY',false],['weakening_momentum','WATCH',false],['neutral_chop','WAIT',true]] as const){
 test(id,async({page})=>{await page.goto('/');await page.getByLabel('Fixture case').selectOption(id);await expect(page.getByRole('heading',{name:state,exact:true})).toBeVisible();const button=page.getByRole('button',{name:'Export synthetic levels'});if(blocked)await expect(button).toBeDisabled();else await expect(button).toBeEnabled();if(id==='provisional_snapshot')await expect(page.getByText('Provisional',{exact:true})).toBeVisible();if(id==='weakening_momentum')await expect(page.getByText('weakening momentum · completed')).toBeVisible();if(['stale_snapshot','ready','failed_retest'].includes(id))await page.screenshot({path:'screenshots/'+id+'.png',fullPage:true});});
}

test('retained publication during recalculation is context only',async({page})=>{
 const response=await page.request.get('/fixtures/bullish_continuation.json');
 expect(response.ok()).toBeTruthy();
 const bundle=await response.json();
 // This test mocks the runtime endpoint, not the fixture loader. Use the
 // runtime synthetic provenance in this mock only; retain production validation.
 bundle.snapshot.provenance={...bundle.snapshot.provenance,analysis_origin:'engine_reconstructed'};
 let status='ready';
 await page.route('**/api/state',route=>route.fulfill({json:{mode:'synthetic',status,bundle}}));
 await page.goto('/?runtime=1');
 await expect(page.getByRole('heading',{name:'ENTRY VALID',exact:true})).toBeVisible();
 status='updating';
 await expect(page.getByText('UPDATING · Engine is recalculating',{exact:false})).toBeVisible();
 await expect(page.getByRole('heading',{name:'NO ANALYSIS',exact:true})).toBeVisible();
 await expect(page.getByRole('img',{name:'Interactive MNQ candlestick chart'})).toBeVisible();
 await expect(page.locator('svg.chart').getByText('Entry zone',{exact:true})).toHaveCount(0);
 await expect(page.getByRole('heading',{name:'ENTRY VALID',exact:true})).toHaveCount(0);
 status='ready';
 await expect(page.getByRole('heading',{name:'ENTRY VALID',exact:true})).toBeVisible();
});

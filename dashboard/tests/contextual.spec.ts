import {test,expect} from '@playwright/test';

test('4h warmup: independently ready levels, developing/final and no action',async({page})=>{
 await page.goto('/');
 await page.getByLabel('Fixture case').selectOption('context_developing');
 await expect(page.getByRole('heading',{name:'NO ANALYSIS',exact:true})).toBeVisible();
 const panel=page.getByRole('region',{name:'Independent contextual levels'});
 await expect(panel).toBeVisible();
 await expect(panel.getByTestId('context-previous_day')).toContainText('Completed');
 await expect(panel.getByTestId('context-london')).toContainText('Completed');
 await expect(panel.getByTestId('context-overnight')).toContainText('Developing');
 await expect(panel.getByTestId('context-premarket')).toContainText('Developing');
 await expect(page.getByRole('button',{name:'SNR 4h'})).toContainText('WARMING UP');
 await expect(page.locator('.legend [data-drawing-id]')).toHaveCount(8);
 const ids=await page.locator('.legend [data-drawing-id]').evaluateAll(es=>es.map(e=>e.getAttribute('data-drawing-id')));
 expect(new Set(ids).size).toBe(8);
 await expect(page.getByText('No scenario supplied.',{exact:true})).toHaveCount(2);
 await expect(page.getByRole('button',{name:'Export synthetic levels'})).toBeDisabled();
 await expect(page.locator('svg.chart').getByText('Entry zone',{exact:true})).toHaveCount(0);
 await page.getByLabel('Fixture case').selectOption('context_final');
 await expect(panel.getByTestId('context-overnight')).toContainText('Completed');
 await expect(panel.getByTestId('context-premarket')).toContainText('Completed');
 expect(await page.locator('.legend [data-drawing-id]').evaluateAll(es=>es.map(e=>e.getAttribute('data-drawing-id')))).toEqual(ids);
 await page.screenshot({path:'screenshots/independent-context.png',fullPage:true});
 await page.getByLabel('Session levels',{exact:true}).uncheck();
 await expect(page.locator('.legend [data-drawing-id]')).toHaveCount(0);
 await expect(panel).toBeVisible();
});

test('missing windows independent and stale display explicitly marked',async({page})=>{
 await page.goto('/');
 await page.getByLabel('Fixture case').selectOption('context_missing');
 const panel=page.getByRole('region',{name:'Independent contextual levels'});
 await expect(panel.getByTestId('context-london')).toContainText('Unavailable');
 await expect(panel.getByTestId('context-overnight')).toContainText('Unavailable');
 await expect(panel.getByTestId('context-premarket')).toContainText('Developing');
 await expect(page.locator('.legend [data-drawing-id]')).toHaveCount(4);
 await page.getByLabel('Fixture case').selectOption('context_stale');
 await expect(panel).toContainText('stale / unconfirmed');
 await expect(panel.getByTestId('context-london')).toContainText('Stale · completed');
 await expect(page.locator('.legend').getByText('London high',{exact:false})).toContainText('Stale');
 await expect(page.getByRole('button',{name:'Export synthetic levels'})).toBeDisabled();
});

test('runtime envelope warmup, update lease and invalid identity',async({page})=>{
 const b=await (await page.request.get('/fixtures/context_final.json')).json();
 const {contextual_levels,analysis_gate,provider_feed,warmup,warmup_snr,...bundle}=b;
 bundle.snapshot.provenance.analysis_origin='engine_reconstructed';
 let status='warming_up_or_degraded',bad=false;
 await page.route('**/api/state',route=>route.fulfill({json:{mode:'synthetic',status,bundle,
  display:{contextual_levels:bad?{...contextual_levels,session_id:'wrong'}:contextual_levels,analysis_gate,provider_feed,warmup,warmup_snr}}}));
 await page.goto('/?runtime=1');
 const panel=page.getByRole('region',{name:'Independent contextual levels'});
 await expect(panel.getByTestId('context-london')).toContainText('Completed');
 await expect(page.getByText('No scenario supplied.',{exact:true})).toHaveCount(2);
 status='updating';
 await expect(panel.getByTestId('context-london')).toContainText('Stale · completed');
 status='warming_up_or_degraded';bad=true;
 await expect(page.getByText('Backend disconnected or invalid snapshot')).toBeVisible();
 await expect(panel).toHaveCount(0);
});

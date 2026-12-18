import {test,expect} from '@playwright/test';

// The HTTP response is a frozen B01 envelope, not a projected /api/state bundle.
test('combined runtime panel consumes frozen B01 HTTP reports and preserves history',async({page})=>{
  const fixture=await page.request.get('/b03-preview/cases.generated.json');
  expect(fixture.ok()).toBeTruthy();
  const cases=await fixture.json();
  const full=cases.full, old=cases.historical;
  expect(full.request_id).not.toBe(old.request_id);
  let currentState='updating';
  await page.route('**/api/state',route=>route.fulfill({json:{mode:'synthetic',status:currentState,bundle:null}}));
  await page.route('**/api/premarket',route=>route.fulfill({
    json:{schema_version:'1.2.0',scheduled:false,latest:full,requests:[full,old]}
  }));
  await page.goto('/?runtime=1');
  const report=page.getByRole('region',{name:'Premarket scenario report'});
  await expect(report).toContainText('Full analysis at completion');
  await expect(report.locator('[data-testid^="b03-snr-"]')).toHaveCount(6);
  await expect(report.locator('[data-testid^="b03-level-"]')).toHaveCount(8);
  await expect(report).toContainText('SNR alone never confirms entry');
  await expect(report.getByRole('button')).toHaveCount(0);
  await expect(report.getByRole('link')).toHaveCount(0);
  await expect(report.getByTestId('b03-header')).toContainText('SYNTH:MNQ:2026-12');
  currentState='ready';
  await page.getByRole('button',{name:/HISTORICAL · cutoff/}).click();
  await expect(report).toContainText('HISTORICAL REPORT');
  await expect(report).toContainText('Partial — independent context');
  await expect(report.getByTestId('b03-snr-4h')).toContainText('UNAVAILABLE');
  await expect(report.getByTestId('b03-scenarios')).toContainText('scenario hypotheses unavailable');
  await expect(report.getByTestId('b03-header')).toContainText('SYNTH:MNQ:2026-12');
  await page.getByRole('button',{name:'Latest completed report'}).click();
  await expect(report).toContainText('Full analysis at completion');
  await expect(report).not.toContainText('HISTORICAL REPORT');
});

test('manual refresh remains existing B01 POST; scenario report remains read only',async({page})=>{
  const fixture=await page.request.get('/b03-preview/cases.generated.json');
  const cases=await fixture.json();
  let posts=0;
  await page.route('**/api/state',route=>route.fulfill({json:{mode:'synthetic',status:'updating',bundle:null}}));
  await page.route('**/api/premarket',route=>route.fulfill({json:{latest:cases.partial,requests:[cases.partial]}}));
  await page.route('**/api/premarket/refresh',route=>{
    posts++;expect(route.request().method()).toBe('POST');
    expect(route.request().headers()['content-type']).toContain('application/json');
    return route.fulfill({status:202,json:{status:'pending'}});
  });
  await page.goto('/?runtime=1');
  const report=page.getByRole('region',{name:'Premarket scenario report'});
  await expect(report).toContainText('Partial — independent context');
  await expect(report.getByTestId('b03-scenarios')).toContainText('scenario hypotheses unavailable');
  await page.getByRole('button',{name:'Refresh now'}).click();
  await expect.poll(()=>posts).toBe(1);
  await expect(report.getByRole('button')).toHaveCount(0);
});

import {expect,test} from '@playwright/test';
const open=async(page:import('@playwright/test').Page,name:string)=>{
  await page.goto('/b03-preview/?case='+name);
  const panel=page.getByRole('region',{name:'Premarket scenario report',exact:true});
  await expect(panel).toBeVisible();
  await expect(panel).toContainText('Informational as-of · never actionable');
  await expect(panel.getByRole('button')).toHaveCount(0);
  await expect(panel.getByRole('link')).toHaveCount(0);
  return panel;
};
test('full: exact contract, six signed rows, eight level slots, contextual evidence',async({page})=>{
  const p=await open(page,'full');
  await expect(p.getByTestId('b03-header')).toContainText('SYNTH:MNQ:2026-12');
  await expect(p.getByTestId('b03-header')).toContainText('Full analysis at completion');
  await expect(p.getByTestId('b03-header')).toContainText('09:28:00 ET');
  await expect(p.locator('[data-testid^="b03-snr-"]')).toHaveCount(6);
  await expect(p.locator('[data-testid^="b03-level-"]')).toHaveCount(8);
  await expect(p.getByTestId('b03-snr-5m')).toContainText('+1.25');
  await expect(p.getByTestId('b03-snr-5m')).toContainText('Bullish');
  await expect(p.getByTestId('b03-snr-15m')).toContainText('Neutral');
  await expect(p.getByTestId('b03-snr-30m')).toContainText('Neutral');
  await expect(p.getByTestId('b03-snr-4h')).toContainText('-1.25');
  await expect(p.getByTestId('b03-structure')).toContainText('bearish CHoCH');
  await expect(p.getByTestId('b03-structure')).toContainText('No frame, including a CHoCH, sets bias');
  await expect(p.getByTestId('b03-level-pdh')).toContainText('20,100.00');
  await expect(p.getByTestId('b03-level-pmh')).toContainText('developing');
  await expect(p.getByTestId('b03-level-london_high')).toContainText('missing_completed_minutes');
  await expect(p.getByTestId('b03-significant')).toContainText('invalidated');
  await expect(p.getByTestId('b03-significant')).toContainText('Evaluated selection — none');
  const sc=p.getByTestId('b03-scenarios');
  await expect(sc).toContainText('continuation');await expect(sc).toContainText('reversal');
  await expect(sc).toContainText('Distinct subsequent micro BOS');await expect(sc).toContainText('Qualifying MSS');
  await expect(sc).toContainText('policy pending');await expect(sc).toContainText('invalidation criteria pending owner definition');
  await expect(sc).not.toContainText(/More likely|Less likely|ENTRY VALID|stop_loss|entry_zone/);
  await p.getByText('Report provenance & readiness at completion').click();
  await expect(p).toContainText('synthetic:example:2');
});
test('partial and historical keep context, no scenario hypothesis, frozen scope',async({page})=>{
  for(const name of ['partial','historical']){
    const p=await open(page,name);
    await expect(p.getByTestId('b03-header')).toContainText('Partial — independent context');
    await expect(p.getByTestId('b03-level-pdh')).toContainText('20,100.00');
    await expect(p.getByTestId('b03-snr-4h')).toContainText('UNAVAILABLE');
    await expect(p.getByTestId('b03-significant')).toContainText('no_authorized_selection');
    await expect(p.getByTestId('b03-scenarios')).toContainText('scenario hypotheses unavailable in partial report');
    await expect(p.getByTestId('b03-scenarios').locator('article')).toHaveCount(0);
    if(name==='historical')await expect(p.getByTestId('b03-header')).toContainText('HISTORICAL REPORT');
  }
});
test('independent withholding does not erase unrelated valid context',async({page})=>{
  let p=await open(page,'missing-window');
  await expect(p.getByTestId('b03-level-pdh')).toContainText('readiness_window_missing');
  await expect(p.getByTestId('b03-level-pdh')).not.toContainText('20,100.00');
  await expect(p.getByTestId('b03-level-pmh')).toContainText('developing');
  p=await open(page,'disagreement');
  await expect(p.getByTestId('b03-snr-5m')).toContainText('WITHHELD');
  await expect(p.getByTestId('b03-snr-5m')).not.toContainText('+1.25');
  await expect(p.getByTestId('b03-snr-1m')).toContainText('-2');
});
test('invalid envelopes and unavailable report fail closed',async({page})=>{
  for(const [name,reason] of [['missing-producer','producer_fields_missing'],['wrong-contract','wrong_contract'],['mismatch','identity'],['actionable','Informational report contract'],['pending','pending'],['failed','synthetic deadline elapsed']]){
    const p=await open(page,name);
    await expect(p.getByTestId('b03-unavailable')).toContainText(reason);
    await expect(p.getByTestId('b03-snr')).toHaveCount(0);
    await expect(p.getByTestId('b03-levels')).toHaveCount(0);
  }
});
test('narrow viewport avoids page overflow and no network beyond fixture and local modules',async({page})=>{
  const nonlocal:string[]=[];
  page.on('request',r=>{if(!r.url().startsWith('http://127.0.0.1:4183/'))nonlocal.push(r.url())});
  await page.setViewportSize({width:390,height:844});
  const p=await open(page,'full');
  await expect(p.getByTestId('b03-scenarios')).toBeVisible();
  expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
  expect(nonlocal).toEqual([]);
});

test('card geometry, unrounded classification and independent confirmation',async({page})=>{
  const p=await open(page,'full');
  const grid=p.getByTestId('b03-frame-grid');
  const cards=grid.locator('article');
  await expect(cards).toHaveCount(6);
  await expect(cards.locator('small:first-child')).toHaveText(['1M','5M','15M','30M','1H','4H']);
  await expect(cards.nth(1).locator('strong')).toHaveText('+1.25');
  await expect(cards.nth(1).locator('strong')).toHaveAttribute('title','1.2500001');
  await expect(cards.nth(1).locator('strong')).toHaveClass(/bullish/);
  await expect(cards.nth(2).locator('strong')).toHaveClass(/neutral/);
  await expect(cards.nth(3).locator('strong')).toHaveText('0.00');
  await expect(cards.nth(5).locator('strong')).toHaveClass(/bearish/);
  await expect(p.getByTestId('b03-snr')).toContainText('SNR alone never confirms entry');
  expect(await grid.evaluate(e=>getComputedStyle(e).gridTemplateColumns.split(' ').length)).toBe(6);
  await page.screenshot({path:'b03-preview/evidence/synthetic-desktop.png',fullPage:true});
  await page.setViewportSize({width:390,height:844});
  expect(await grid.evaluate(e=>getComputedStyle(e).gridTemplateColumns.split(' ').length)).toBe(3);
  await page.screenshot({path:'b03-preview/evidence/synthetic-mobile.png',fullPage:true});
});

test('presentation boundary and unavailable states, synthetic wire mutations only',async({page})=>{
  await page.route('**/cases.generated.json',async route=>{
    const response=await route.fetch();
    const cases=await response.json();
    const rows=cases.full.scenario_report.sections.signed_snr.rows;
    const values=[1.25,-1.25,1.2500001,-1.2500001,0,null];
    ['1m','5m','15m','30m','1h','4h'].forEach((tf,i)=>{rows[tf]={...rows['1m'],status:'available',value:values[i]};});
    await route.fulfill({response,json:cases});
  });
  const p=await open(page,'full');
  const cards=p.getByTestId('b03-frame-grid').locator('article');
  for(const [i,value,tone] of [[0,'+1.25','neutral'],[1,'-1.25','neutral'],[2,'+1.25','bullish'],[3,'-1.25','bearish'],[4,'0.00','neutral'],[5,'—','neutral']] as const){
    await expect(cards.nth(i).locator('strong')).toHaveText(value);
    await expect(cards.nth(i).locator('strong')).toHaveClass(new RegExp(tone));
  }
  await expect(p.getByTestId('b03-snr')).toContainText('SNR alone never confirms entry');
});
test('stale and provisional values cannot appear as completed readings',async({page})=>{
  for(const mode of ['stale','provisional','malformed','nonfinite']){
    await page.route('**/cases.generated.json',async route=>{
      const response=await route.fetch();const cases=await response.json();
      const report=cases.full.scenario_report;
      const row=report.sections.signed_snr.rows['1m'];
      if(mode==='stale')report.warnings=['feed_not_fresh_at_cutoff'];
      if(mode==='provisional')row.completed=false;
      if(mode==='malformed')row.value='Infinity';
      if(mode==='nonfinite'){row.value='NONFINITE_SENTINEL';await route.fulfill({response,body:JSON.stringify(cases).replace('"NONFINITE_SENTINEL"','1e999')});}
      else await route.fulfill({response,json:cases});
    });
    const p=await open(page,'full');const card=p.getByTestId('b03-snr-1m');
    await expect(card.locator('strong')).toHaveText('—');
    await expect(card).toContainText(mode==='stale'?'Stale':mode==='provisional'?'Provisional':'Unavailable');
    await page.unroute('**/cases.generated.json');
  }
});

import unittest
from monitor import Monitor,fixture
from snr_panel import panel
class Tests(unittest.TestCase):
 def test_scenarios(self):
  for f in ('reversal','continuation'):
   for d in (1,-1):
    for s in ('normal','invalidated','expiry','stale'):
     with self.subTest(f=f,d=d,s=s):
      m=Monitor(f,d)
      for b in fixture(f,s,d):m.consume(b);m.consume(b)
      x=m.snapshot()
      self.assertFalse(x['entry_activation'])
      if s=='normal':self.assertEqual(x['stage'],4)
      elif s=='invalidated':self.assertEqual(x['state'],'INVALIDATED')
      elif s=='expiry':self.assertEqual(x['state'],'EXPIRED')
      else:self.assertLess(x['stage'],4)
      self.assertEqual(len(x['events']),len({e['minute'] for e in x['events']}))
 def test_snr(self):
  x=panel(0)
  self.assertEqual(len(x['completed']),6)
  for r in x['completed'].values():self.assertEqual(r['availability'],'available')
if __name__=='__main__':unittest.main()

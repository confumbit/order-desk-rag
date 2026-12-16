"""Synthetic retrieval tests, without a database connection."""
from datetime import date, datetime, timezone
from types import SimpleNamespace
import unittest

from retrieval.search import SearchIndex, chunk_id


class FakeDB:
    def __init__(self, hits):
        self.hits = hits
        self.calls = []

    def execute(self, sql, args):
        self.calls.append(args)
        return self

    def fetchall(self):
        return [(x,) for x in self.hits]


class FakeMedicine:
    def resolve(self, query):
        return dict(recognized=query == 'sample 100', codes={'X'}, raw_names={'Sample 100'})

    def conflicts(self, query, raw_phrase):
        return raw_phrase == 'Sample 200'


class MedicineDB(FakeDB):
    def execute(self, sql, args):
        self.calls.append((sql, args))
        if 'medicine_mentions' in sql:
            self.result = [('m1','b',['3'],'Sample 100',None,None),
                           ('m2','a',['1'],'Sample 200','X','Sample')]
        else:
            self.result = [(x,) for x in self.hits]
        return self

    def fetchall(self):
        return self.result


class SearchTests(unittest.TestCase):
    def setUp(self):
        parts = [SimpleNamespace(episode=e, position=n, ids=(m,), text=t)
                 for e,n,m,t in [('a',0,'1','customer: synthetic aspirin'),
                                  ('a',1,'2','store: no stock'),
                                  ('b',0,'3','customer: synthetic bandage')]]
        stamps = {('a','1'): (False,datetime(2026,8,1,20,tzinfo=timezone.utc),0),
                  ('a','2'): (True,datetime(2026,8,2,1,tzinfo=timezone.utc),1),
                  ('b','3'): (False,datetime(2026,8,4,1,tzinfo=timezone.utc),0)}
        self.index = SearchIndex(parts,'v','model',stamps)
        self.a = chunk_id('v','a',0)
        self.a1 = chunk_id('v','a',1)
        self.b = chunk_id('v','b',0)
        self.vector = [1.] + [0.] * 767

    def test_scope_dates_and_dedup(self):
        db = FakeDB([self.a,self.a1])
        result = self.index.rank(db,'aspirin',self.vector,allowed={'a','b'},
                                 start=date(2026,8,2),end=date(2026,8,2))
        self.assertEqual(result['dense'], ['a'])
        self.assertEqual(result['hybrid'], ['a'])
        self.assertEqual(db.calls[0][0], ['a'])
        self.assertEqual(len(self.index.citations('a', allowed={'a'})['messages']), 2)
        self.assertIn('aspirin',self.index.texts['a'])

    def test_empty_and_stale(self):
        db = FakeDB([])
        self.assertEqual(self.index.rank(db,'x',self.vector,allowed=set())['dense'], [])
        self.assertFalse(db.calls)
        with self.assertRaises(ValueError):
            self.index.rank(db,'x',self.vector,allowed={'a'})
        with self.assertRaises(ValueError):
            self.index.rank(db,'x',[0.] * 768)

    def test_invalid_dates(self):
        with self.assertRaises(ValueError):
            self.index.rank(FakeDB([]),'x',self.vector,start=date(2026,8,5),end=date(2026,8,1))

    def test_scoped_sql_and_conflicts(self):
        self.index.medicine = FakeMedicine()
        db = MedicineDB([self.a,self.a1,self.b])
        matches = self.index.medicine_matches(db,'sample 100',allowed={'a','b'})
        self.assertEqual([r['mention_id'] for r in matches], ['m1'])
        self.assertEqual(db.calls[0][1], (['a','b'],['X'],['sample 100']))
        results = self.index.rank(db,'sample 100',self.vector,allowed={'a','b'})
        self.assertEqual(results['dense'], ['a','b'])
        self.assertEqual(results['dense_sql'], ['b','a'])
        self.assertEqual(results['hybrid_sql'][0], 'b')

    def test_code_lookup_requires_scope(self):
        self.index.medicine = FakeMedicine()
        db = MedicineDB([])
        with self.assertRaises(ValueError):
            self.index.medicine_matches(db,'',allowed=None,item_code='X')
        self.index.medicine_matches(db,'',allowed={'a'},item_code='X',
                                    start=date(2026,8,2),end=date(2026,8,2))
        self.assertEqual(db.calls[0][1], (['a'],['X'],[]))


if __name__ == '__main__':
    unittest.main()

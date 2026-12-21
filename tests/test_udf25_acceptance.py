import unittest
from dataclasses import replace
from app.udf25.acceptance import Gate, Evidence, Outcome, evaluate

class GateTests(unittest.TestCase):
    def setUp(self):
        self.rev='a'*64
        self.g=Gate('p','t',self.rev,('syntax','business'),('dep',))
        self.e=[Evidence('p','t',self.rev,c,Outcome.PASS,'b'*64) for c in self.g.required_cases]
        self.kw=dict(approved_revision=self.rev,human_accepted_revision=self.rev,closed_dependencies={'dep'})
    def check(self,g=None,e=None,**kw):
        return evaluate(self.g if g is None else g,self.e if e is None else e,**(self.kw|kw)).allowed
    def test_success(self): self.assertTrue(self.check())
    def test_missing(self): self.assertFalse(self.check(e=self.e[:1]))
    def test_failed(self): self.assertFalse(self.check(e=[replace(self.e[0],outcome=Outcome.FAIL),self.e[1]]))
    def test_not_run(self): self.assertFalse(self.check(e=[replace(self.e[0],outcome=Outcome.NOT_RUN),self.e[1]]))
    def test_stale_approval(self): self.assertFalse(self.check(approved_revision='c'*64))
    def test_no_human(self): self.assertFalse(self.check(human_accepted_revision=None))
    def test_dependency(self): self.assertFalse(self.check(closed_dependencies=set()))
    def test_self_dependency(self): self.assertFalse(self.check(g=replace(self.g,dependencies=('t',)),closed_dependencies={'t'}))
    def test_reappeared(self): self.assertFalse(self.check(issue_reappeared=True))
    def test_cross_project(self): self.assertFalse(self.check(e=[replace(self.e[0],project='other'),self.e[1]]))
    def test_cross_task(self): self.assertFalse(self.check(e=[replace(self.e[0],task='other'),self.e[1]]))
    def test_cross_revision(self): self.assertFalse(self.check(e=[replace(self.e[0],revision='c'*64),self.e[1]]))
    def test_duplicate(self): self.assertFalse(self.check(e=self.e+[self.e[0]]))
    def test_bad_hash(self): self.assertFalse(self.check(e=[replace(self.e[0],artifact_sha256='bad'),self.e[1]]))
    def test_empty_cases(self): self.assertFalse(self.check(g=replace(self.g,required_cases=())))
    def test_duplicate_cases(self): self.assertFalse(self.check(g=replace(self.g,required_cases=('syntax','syntax'))))
    def test_invalid_revision(self): self.assertFalse(self.check(g=replace(self.g,revision='bad')))

if __name__=='__main__': unittest.main()
